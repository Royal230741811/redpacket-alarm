package com.redpacket.alarm.alarm

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import com.redpacket.alarm.R
import com.redpacket.alarm.core.ActionPlan
import com.redpacket.alarm.core.AppConfig
import com.redpacket.alarm.core.HitRecord
import com.redpacket.alarm.core.Sources
import com.redpacket.alarm.ui.MainActivity
import com.redpacket.alarm.util.L
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/**
 * 提醒执行器：通知渠道 / 通知 / 声音 / 震动。
 *
 * 关键点：
 * · 通知渠道只负责「视觉 + 优先级」：IMPORTANCE_HIGH、sound=null、enableVibration(false)；
 *   声音由 [SoundPlayer] 播放，震动由本类的 vibrate() 主动执行 → 三个开关可独立即时生效。
 * · 所有提醒动作提交到内部单线程 Executor，不阻塞通知回调线程，避免 ANR。
 * · 同一来源复用同一条通知（tag = 包名、id 固定），形成替换而不是刷屏。
 */
class AlarmNotifier(context: Context) {

    private val app: Context = context.applicationContext ?: context

    private val executor: ExecutorService = Executors.newSingleThreadExecutor()

    /** 创建通知渠道（幂等）。 */
    fun ensureChannel() {
        try {
            val nm = app.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return
            if (nm.getNotificationChannel(CHANNEL_ID) != null) return
            val channel = NotificationChannel(
                CHANNEL_ID,
                app.getString(R.string.notif_channel_name),
                NotificationManager.IMPORTANCE_HIGH
            )
            channel.description = app.getString(R.string.notif_channel_desc)
            // 渠道属性创建后不可修改，因此这里固定为"只负责视觉"，声音/震动由代码主动执行
            channel.setSound(null, null)
            channel.enableVibration(false)
            channel.enableLights(true)
            channel.setShowBadge(true)
            nm.createNotificationChannel(channel)
        } catch (t: Throwable) {
            L.e(TAG, "ensureChannel failed", t)
        }
    }

    /**
     * 执行一次命中提醒。
     *
     * @param record 命中记录
     * @param plan 动作裁决（sound / vibrate / headsUp）
     * @param cfg 当前配置（取 soundUri）
     */
    fun notifyHit(record: HitRecord, plan: ActionPlan, cfg: AppConfig) {
        if (!plan.sound && !plan.vibrate && !plan.headsUp) {
            L.d(TAG, "notifyHit skipped, no action (reason=${plan.reason})")
            return
        }
        try {
            executor.execute {
                try {
                    ensureChannel()
                    if (plan.sound) {
                        SoundPlayer.play(app, cfg.soundUri)
                    }
                    if (plan.vibrate) {
                        vibrate()
                    }
                    if (plan.headsUp) {
                        postNotification(record)
                    }
                } catch (t: Throwable) {
                    L.e(TAG, "notifyHit task failed", t)
                }
            }
        } catch (t: Throwable) {
            L.e(TAG, "notifyHit submit failed", t)
        }
    }

    // ---------------- 内部实现 ----------------

    /** 主动震动：Android 12+ 用 VibratorManager，以下用 Vibrator。 */
    private fun vibrate() {
        try {
            val vibrator: Vibrator? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                app.getSystemService(VibratorManager::class.java)?.defaultVibrator
            } else {
                app.getSystemService(Vibrator::class.java)
            }
            if (vibrator == null || !vibrator.hasVibrator()) {
                L.d(TAG, "no vibrator available")
                return
            }
            val pattern = longArrayOf(0L, 300L, 150L, 300L)
            vibrator.vibrate(VibrationEffect.createWaveform(pattern, -1))
        } catch (t: Throwable) {
            L.e(TAG, "vibrate failed", t)
        }
    }

    /** 发一条高优先级提醒通知（同来源复用 tag + id）。 */
    private fun postNotification(record: HitRecord) {
        try {
            val nmc = NotificationManagerCompat.from(app)
            // Android 13+ 未授予通知权限时，notify 会被系统静默丢弃 → 直接跳过（声音/震动已在前面执行）
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !nmc.areNotificationsEnabled()) {
                L.d(TAG, "notification skipped: POST_NOTIFICATIONS not granted")
                return
            }

            val titleRes = when (record.sourcePackage) {
                Sources.PKG_TAOBAO -> R.string.notif_title_taobao
                Sources.PKG_VOICE -> R.string.notif_title_voice
                else -> R.string.notif_title_live
            }
            val titleText = app.getString(titleRes)
            val body = when {
                // 语音命中：固定文案「主播语音提到「<命中词>」」，不含识别原文
                record.sourcePackage == Sources.PKG_VOICE ->
                    app.getString(R.string.notif_voice_body_fmt, record.keyword)
                record.title.isNotBlank() ->
                    app.getString(R.string.notif_body_fmt, record.keyword, record.title)
                else ->
                    app.getString(R.string.notif_body_no_title_fmt, record.keyword)
            }

            val builder = NotificationCompat.Builder(app, CHANNEL_ID)
                .setSmallIcon(R.drawable.ic_stat_alarm)
                .setContentTitle(titleText)
                .setContentText(body)
                .setStyle(NotificationCompat.BigTextStyle().bigText(body))
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setCategory(NotificationCompat.CATEGORY_ALARM)
                .setAutoCancel(true)
                .setOnlyAlertOnce(false)
                .setShowWhen(true)
                .setWhen(if (record.time > 0L) record.time else System.currentTimeMillis())

            val pendingIntent = buildIntent(record)
            if (pendingIntent != null) {
                builder.setContentIntent(pendingIntent)
            }

            nmc.notify(record.sourcePackage, NOTIFY_ID, builder.build())
            L.d(TAG, "notify posted pkg=${record.sourcePackage} kw=${record.keyword}")
        } catch (t: Throwable) {
            L.e(TAG, "postNotification failed", t)
        }
    }

    /**
     * 构造点击跳转的 PendingIntent：
     * 1) 按来源包名 getLaunchIntentForPackage 打开点淘 / 手机淘宝；
     * 2) 失败则回退到本 App 启动 Intent；
     * 3) 仍失败返回 null（调用方跳过 setContentIntent）。
     *
     * 直接用 PendingIntent.getActivity 指向目标 Activity，符合 Android 12+ 的通知 trampoline 限制。
     */
    private fun buildIntent(record: HitRecord): PendingIntent? {
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE

        // ① 目标 App（语音命中优先打开点淘；其余按来源包名）
        val targetPkg = if (record.sourcePackage == Sources.PKG_VOICE) {
            Sources.PKG_LIVE
        } else {
            record.sourcePackage
        }
        try {
            val launch = app.packageManager.getLaunchIntentForPackage(targetPkg)
            if (launch != null) {
                launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                val pi = PendingIntent.getActivity(app, REQUEST_CODE, launch, flags)
                if (pi != null) return pi
            }
        } catch (t: Throwable) {
            L.e(TAG, "target launch intent failed pkg=$targetPkg", t)
        }

        // ② 回退：本 App 首页
        try {
            val self = Intent(app, MainActivity::class.java)
            self.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            val pi = PendingIntent.getActivity(app, REQUEST_CODE, self, flags)
            if (pi != null) return pi
        } catch (t: Throwable) {
            L.e(TAG, "self launch intent failed", t)
        }

        // ③ 最后兜底：空 Intent
        return try {
            PendingIntent.getActivity(app, REQUEST_CODE, Intent(), flags)
        } catch (t: Throwable) {
            L.e(TAG, "fallback intent failed", t)
            null
        }
    }

    companion object {
        /** 通知渠道 id。 */
        const val CHANNEL_ID: String = "redpacket_alarm"

        /** 提醒通知 id（同来源共用，配合 tag 形成替换更新）。 */
        const val NOTIFY_ID: Int = 1001

        private const val TAG: String = "Notifier"
        private const val REQUEST_CODE: Int = 2001
    }
}
