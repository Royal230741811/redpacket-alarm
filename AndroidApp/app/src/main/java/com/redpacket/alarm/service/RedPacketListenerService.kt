package com.redpacket.alarm.service

import android.app.Notification
import android.os.Bundle
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import com.redpacket.alarm.alarm.AlarmNotifier
import com.redpacket.alarm.core.ActionPlan
import com.redpacket.alarm.core.ActionTokens
import com.redpacket.alarm.core.AlarmPolicy
import com.redpacket.alarm.core.CooldownTracker
import com.redpacket.alarm.core.HitRecord
import com.redpacket.alarm.core.KeywordEngine
import com.redpacket.alarm.core.Sources
import com.redpacket.alarm.data.ConfigRepository
import com.redpacket.alarm.data.HitLogRepository
import com.redpacket.alarm.util.L
import java.util.Calendar
import java.util.UUID

/**
 * 通知监听服务。
 *
 * 只做四件事：过滤来源 → 提取文本 → 匹配关键词 / 冷却去重 → 落库 + 提醒。
 * 不读屏、不截图、不点击、不联网；任何异常都在 [onNotificationPosted] 里被吞掉，绝不崩溃。
 */
class RedPacketListenerService : NotificationListenerService() {

    private val repo: ConfigRepository by lazy { ConfigRepository.get(this) }
    private val hitRepo: HitLogRepository by lazy { HitLogRepository.get(this) }
    private val notifier: AlarmNotifier by lazy { AlarmNotifier(this) }

    override fun onListenerConnected() {
        super.onListenerConnected()
        try {
            connected = true
            notifier.ensureChannel()
            L.d(TAG, "onListenerConnected")
        } catch (t: Throwable) {
            L.e(TAG, "onListenerConnected failed", t)
        }
    }

    override fun onListenerDisconnected() {
        super.onListenerDisconnected()
        try {
            connected = false
            L.d(TAG, "onListenerDisconnected")
        } catch (t: Throwable) {
            L.e(TAG, "onListenerDisconnected failed", t)
        }
    }

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        try {
            if (sbn == null) return
            handle(sbn)
        } catch (t: Throwable) {
            L.e(TAG, "onNotificationPosted failed", t)
        }
    }

    // ---------------- 主链路 ----------------

    private fun handle(sbn: StatusBarNotification) {
        val pkg = sbn.packageName ?: return
        // ① 过滤自己发出的提醒通知
        if (pkg == Sources.SELF) return
        // ② 来源白名单
        if (!Sources.isMonitored(pkg)) return

        val n = sbn.notification ?: return
        // ③ 常驻 / 前台服务通知、群组摘要都不看
        if (n.flags and Notification.FLAG_ONGOING_EVENT != 0) return
        if (n.flags and Notification.FLAG_GROUP_SUMMARY != 0) return

        val cfg = repo.load()

        // ④ 来源开关关闭：入口直接 return（不刷新"最近收到通知"、不匹配、不写记录、不提醒）
        val sourceEnabled = when (pkg) {
            Sources.PKG_LIVE -> cfg.sourceLive
            Sources.PKG_TAOBAO -> cfg.sourceTaobao
            else -> false
        }
        if (!sourceEnabled) return

        // ⑤ 首页"最近收到通知"（总开关关闭也照常更新）
        repo.touchLastNotification(pkg)

        // ⑥ 总开关关闭：不匹配、不写记录、不提醒
        if (!cfg.masterEnabled) return

        // ⑦ 提取文本 + 关键词匹配
        val pair = extractText(n)
        val title = pair.first
        val text = pair.second
        val result = KeywordEngine.match(cfg.keywords, title, text)
        if (!result.hit) return

        // ⑧ 冷却 + 内容去重
        val cooldownMs = cfg.cooldownSeconds.toLong() * 1000L
        val digest = "$title|$text"
        if (cooldown.isDuplicateContent(pkg, digest, cooldownMs)) {
            L.d(TAG, "drop duplicate content pkg=$pkg")
            return
        }
        val cKey = cooldown.key(pkg, result.primaryKeyword)
        if (!cooldown.evaluate(cKey, cooldownMs)) {
            L.d(TAG, "drop by cooldown key=$cKey")
            return
        }

        // ⑨ 动作裁决 + 落库 + 提醒
        val plan = AlarmPolicy.decide(cfg, sourceEnabled, minuteOfDay())
        val record = HitRecord(
            id = UUID.randomUUID().toString(),
            time = System.currentTimeMillis(),
            sourcePackage = pkg,
            title = title,
            text = text,
            keyword = result.primaryKeyword,
            actions = actionsOf(plan)
        )
        hitRepo.append(record)
        hitRepo.incrementTodayCount()
        L.d(TAG, "hit pkg=$pkg kw=${result.primaryKeyword} reason=${plan.reason}")
        notifier.notifyHit(record, plan, cfg)
    }

    /** ActionPlan → 记录里的动作 token 列表。 */
    private fun actionsOf(plan: ActionPlan): List<String> {
        val list = ArrayList<String>(3)
        if (plan.sound) list.add(ActionTokens.SOUND)
        if (plan.vibrate) list.add(ActionTokens.VIBRATE)
        if (plan.headsUp) list.add(ActionTokens.HEADS_UP)
        return list
    }

    /** 当前时刻的分钟偏移。 */
    private fun minuteOfDay(): Int {
        val cal = Calendar.getInstance()
        return cal.get(Calendar.HOUR_OF_DAY) * 60 + cal.get(Calendar.MINUTE)
    }

    // ---------------- 文本提取 ----------------

    /**
     * 从通知里提取（标题, 正文）。
     * 正文依次尝试 EXTRA_TEXT → EXTRA_BIG_TEXT → EXTRA_SUB_TEXT → EXTRA_TEXT_LINES，取首个非空。
     */
    private fun extractText(n: Notification): Pair<String, String> {
        var title = ""
        var text = ""
        try {
            val extras: Bundle? = n.extras
            if (extras != null) {
                title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString()?.trim() ?: ""
                text = firstNonBlank(
                    extras.getCharSequence(Notification.EXTRA_TEXT)?.toString(),
                    extras.getCharSequence(Notification.EXTRA_BIG_TEXT)?.toString(),
                    extras.getCharSequence(Notification.EXTRA_SUB_TEXT)?.toString(),
                    textLines(extras)
                )
            }
        } catch (t: Throwable) {
            L.e(TAG, "extractText failed", t)
        }
        return Pair(title, text)
    }

    /** EXTRA_TEXT_LINES 可能是数组也可能是列表，两种都试一遍。 */
    private fun textLines(extras: Bundle): String? {
        try {
            val arr = extras.getCharSequenceArray(Notification.EXTRA_TEXT_LINES)
            if (arr != null) {
                val sb = StringBuilder()
                for (cs in arr) {
                    val s = cs?.toString()
                    if (!s.isNullOrBlank()) {
                        if (sb.isNotEmpty()) sb.append(' ')
                        sb.append(s.trim())
                    }
                }
                if (sb.isNotEmpty()) return sb.toString()
            }
        } catch (t: Throwable) {
            L.e(TAG, "textLines array failed", t)
        }
        try {
            val list = extras.getCharSequenceArrayList(Notification.EXTRA_TEXT_LINES)
            if (list != null) {
                val sb = StringBuilder()
                for (i in 0 until list.size) {
                    val s = list[i]?.toString()
                    if (!s.isNullOrBlank()) {
                        if (sb.isNotEmpty()) sb.append(' ')
                        sb.append(s.trim())
                    }
                }
                if (sb.isNotEmpty()) return sb.toString()
            }
        } catch (t: Throwable) {
            L.e(TAG, "textLines list failed", t)
        }
        return null
    }

    private fun firstNonBlank(vararg values: String?): String {
        for (v in values) {
            if (!v.isNullOrBlank()) return v.trim()
        }
        return ""
    }

    companion object {
        private const val TAG: String = "Listener"

        /** 服务是否已连接（同进程共享，供首页状态卡读取）。 */
        @Volatile
        var connected: Boolean = false

        /** 冷却 / 去重器（进程级共享）。 */
        val cooldown: CooldownTracker = CooldownTracker()
    }
}
