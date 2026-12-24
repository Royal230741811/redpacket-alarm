package com.redpacket.alarm.data

import android.content.Context
import android.content.SharedPreferences
import com.redpacket.alarm.core.AppConfig
import com.redpacket.alarm.core.Keyword
import com.redpacket.alarm.core.KeywordEngine
import com.redpacket.alarm.core.VoiceSources
import com.redpacket.alarm.util.L
import org.json.JSONArray
import org.json.JSONObject

/**
 * 配置仓库（单例）：读写 `redpacket_alarm_prefs` 里的 `config_json` 与 `keywords_json`。
 *
 * 设计要点：
 * · 读走 [load]，带 @Volatile 缓存；写走 [save] / [saveKeywords]，写后刷新缓存；
 * · 任何 JSON 解析失败都降级为默认值，不抛异常；
 * · 服务每条通知都调 [load]，所以页面改配置后立即生效，无缓存失效问题。
 */
class ConfigRepository private constructor(context: Context) {

    private val prefs: SharedPreferences =
        context.getSharedPreferences(PKeys.FILE, Context.MODE_PRIVATE)

    @Volatile
    private var cache: AppConfig? = null

    /** 读取当前配置（首次读盘，之后走缓存）。 */
    fun load(): AppConfig {
        val cached = cache
        if (cached != null) return cached
        val loaded = readFromPrefs()
        cache = loaded
        return loaded
    }

    /** 整份保存配置（含关键词）。 */
    @Synchronized
    fun save(cfg: AppConfig) {
        writeAll(normalizeConfig(cfg))
    }

    /** 只保存关键词列表（其余字段沿用当前配置）。 */
    @Synchronized
    fun saveKeywords(list: List<Keyword>) {
        val current = load()
        writeAll(current.copy(keywords = list))
    }

    /** 记录"最近一次收到被监听来源的通知"，供首页展示。 */
    @Synchronized
    fun touchLastNotification(pkg: String) {
        try {
            prefs.edit()
                .putLong(PKeys.LAST_NOTIFY_AT, System.currentTimeMillis())
                .putString(PKeys.LAST_NOTIFY_PKG, pkg)
                .apply()
        } catch (t: Throwable) {
            L.e(TAG, "touchLastNotification failed", t)
        }
    }

    /** 最近一次收到被监听来源通知的时间（epoch millis），没有则 0。 */
    fun lastNotificationAt(): Long {
        return try {
            prefs.getLong(PKeys.LAST_NOTIFY_AT, 0L)
        } catch (t: Throwable) {
            L.e(TAG, "lastNotificationAt failed", t)
            0L
        }
    }

    /** 最近一次收到被监听来源通知的来源包名，没有则空串。 */
    fun lastNotificationPkg(): String {
        return try {
            prefs.getString(PKeys.LAST_NOTIFY_PKG, "") ?: ""
        } catch (t: Throwable) {
            L.e(TAG, "lastNotificationPkg failed", t)
            ""
        }
    }

    /** 清掉内存缓存（下次 [load] 重新读盘）。 */
    @Synchronized
    fun invalidate() {
        cache = null
    }

    /** 首次启动的说明引导是否已完成（只弹一次）。 */
    fun isFirstLaunchDone(): Boolean {
        return try {
            prefs.getBoolean(PKeys.FIRST_LAUNCH_DONE, false)
        } catch (t: Throwable) {
            L.e(TAG, "isFirstLaunchDone failed", t)
            false
        }
    }

    /** 标记首次启动的说明引导已完成。 */
    @Synchronized
    fun markFirstLaunchDone() {
        try {
            prefs.edit().putBoolean(PKeys.FIRST_LAUNCH_DONE, true).apply()
        } catch (t: Throwable) {
            L.e(TAG, "markFirstLaunchDone failed", t)
        }
    }

    /** 首次进入直播语音卡片的一次性说明是否已确认（默认 false）。 */
    fun isVoiceGuideDone(): Boolean {
        return try {
            prefs.getBoolean(PKeys.VOICE_GUIDE_DONE, false)
        } catch (t: Throwable) {
            L.e(TAG, "isVoiceGuideDone failed", t)
            false
        }
    }

    /** 标记直播语音首次说明已确认。 */
    @Synchronized
    fun markVoiceGuideDone() {
        try {
            prefs.edit().putBoolean(PKeys.VOICE_GUIDE_DONE, true).apply()
        } catch (t: Throwable) {
            L.e(TAG, "markVoiceGuideDone failed", t)
        }
    }

    // ---------------- 内部实现 ----------------

    private fun readFromPrefs(): AppConfig {
        val base = readConfigJson()
        return base.copy(keywords = readKeywords())
    }

    private fun readConfigJson(): AppConfig {
        var cfg = AppConfig(keywords = emptyList())
        val raw = try {
            prefs.getString(PKeys.CONFIG, null)
        } catch (t: Throwable) {
            L.e(TAG, "read config key failed", t)
            null
        }
        if (raw.isNullOrBlank()) return normalizeConfig(cfg)
        try {
            val o = JSONObject(raw)
            cfg = cfg.copy(
                masterEnabled = o.optBoolean(KEY_MASTER, true),
                soundEnabled = o.optBoolean(KEY_SOUND, true),
                vibrateEnabled = o.optBoolean(KEY_VIBRATE, true),
                headsUpEnabled = o.optBoolean(KEY_HEADS_UP, true),
                sourceLive = o.optBoolean(KEY_SRC_LIVE, true),
                sourceTaobao = o.optBoolean(KEY_SRC_TAOBAO, true),
                cooldownSeconds = o.optInt(KEY_COOLDOWN, AppConfig().cooldownSeconds),
                quietEnabled = o.optBoolean(KEY_QUIET_ENABLED, false),
                quietStart = o.optInt(KEY_QUIET_START, AppConfig().quietStart),
                quietEnd = o.optInt(KEY_QUIET_END, AppConfig().quietEnd),
                soundUri = readSoundUri(o),
                voiceSource = VoiceSources.normalize(
                    o.optString(KEY_VOICE_SOURCE, VoiceSources.INTERNAL)
                )
            )
        } catch (t: Throwable) {
            L.e(TAG, "readConfigJson parse failed", t)
        }
        return normalizeConfig(cfg)
    }

    private fun readSoundUri(o: JSONObject): String? {
        return try {
            if (!o.has(KEY_SOUND_URI) || o.isNull(KEY_SOUND_URI)) return null
            val s = o.optString(KEY_SOUND_URI, "")
            if (s.isBlank()) null else s
        } catch (t: Throwable) {
            L.e(TAG, "readSoundUri failed", t)
            null
        }
    }

    private fun readKeywords(): List<Keyword> {
        val raw = try {
            prefs.getString(PKeys.KEYWORDS, null)
        } catch (t: Throwable) {
            L.e(TAG, "read keywords key failed", t)
            null
        }
        // key 不存在（首次启动）→ 用默认 10 个词；存在但为空数组 → 尊重用户删空
        if (raw == null) return KeywordEngine.defaultKeywords()
        if (raw.isBlank()) return KeywordEngine.defaultKeywords()
        return try {
            val arr = JSONArray(raw)
            val out = ArrayList<Keyword>(arr.length())
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val text = o.optString(KEY_KW_TEXT, "")
                if (text.isBlank()) continue
                out.add(Keyword(text.trim(), o.optBoolean(KEY_KW_ENABLED, true)))
            }
            out
        } catch (t: Throwable) {
            L.e(TAG, "readKeywords parse failed", t)
            KeywordEngine.defaultKeywords()
        }
    }

    private fun writeAll(cfg: AppConfig) {
        try {
            val editor = prefs.edit()
            editor.putString(PKeys.CONFIG, configToJson(cfg).toString())
            editor.putString(PKeys.KEYWORDS, keywordsToJson(cfg.keywords).toString())
            editor.apply()
            cache = cfg
        } catch (t: Throwable) {
            L.e(TAG, "writeAll failed", t)
        }
    }

    private fun configToJson(cfg: AppConfig): JSONObject {
        val o = JSONObject()
        try {
            o.put("version", SCHEMA_VERSION)
            o.put(KEY_MASTER, cfg.masterEnabled)
            o.put(KEY_SOUND, cfg.soundEnabled)
            o.put(KEY_VIBRATE, cfg.vibrateEnabled)
            o.put(KEY_HEADS_UP, cfg.headsUpEnabled)
            o.put(KEY_SRC_LIVE, cfg.sourceLive)
            o.put(KEY_SRC_TAOBAO, cfg.sourceTaobao)
            o.put(KEY_COOLDOWN, cfg.cooldownSeconds)
            o.put(KEY_QUIET_ENABLED, cfg.quietEnabled)
            o.put(KEY_QUIET_START, cfg.quietStart)
            o.put(KEY_QUIET_END, cfg.quietEnd)
            val uri = cfg.soundUri
            if (uri == null || uri.isBlank()) {
                o.put(KEY_SOUND_URI, JSONObject.NULL)
            } else {
                o.put(KEY_SOUND_URI, uri)
            }
            o.put(KEY_VOICE_SOURCE, VoiceSources.normalize(cfg.voiceSource))
        } catch (t: Throwable) {
            L.e(TAG, "configToJson failed", t)
        }
        return o
    }

    private fun keywordsToJson(list: List<Keyword>): JSONArray {
        val arr = JSONArray()
        for (kw in list) {
            try {
                val o = JSONObject()
                o.put(KEY_KW_TEXT, kw.text)
                o.put(KEY_KW_ENABLED, kw.enabled)
                arr.put(o)
            } catch (t: Throwable) {
                L.e(TAG, "keywordsToJson item failed", t)
            }
        }
        return arr
    }

    /** 收敛非法取值（冷却秒数 / 静默时刻 / 语音来源），保证下游不用再校验。 */
    private fun normalizeConfig(cfg: AppConfig): AppConfig {
        return cfg.copy(
            cooldownSeconds = cfg.cooldownSeconds.coerceIn(MIN_COOLDOWN, MAX_COOLDOWN),
            quietStart = cfg.quietStart.coerceIn(0, 1439),
            quietEnd = cfg.quietEnd.coerceIn(0, 1439),
            voiceSource = VoiceSources.normalize(cfg.voiceSource)
        )
    }

    companion object {
        /** 冷却秒数下限。 */
        const val MIN_COOLDOWN: Int = 5

        /** 冷却秒数上限。 */
        const val MAX_COOLDOWN: Int = 120

        private const val TAG: String = "Repo"
        private const val SCHEMA_VERSION: Int = 1

        private const val KEY_MASTER: String = "masterEnabled"
        private const val KEY_SOUND: String = "sound"
        private const val KEY_VIBRATE: String = "vibrate"
        private const val KEY_HEADS_UP: String = "headsUp"
        private const val KEY_SRC_LIVE: String = "srcLive"
        private const val KEY_SRC_TAOBAO: String = "srcTaobao"
        private const val KEY_COOLDOWN: String = "cooldownSec"
        private const val KEY_QUIET_ENABLED: String = "quietEnabled"
        private const val KEY_QUIET_START: String = "quietStart"
        private const val KEY_QUIET_END: String = "quietEnd"
        private const val KEY_SOUND_URI: String = "soundUri"
        private const val KEY_VOICE_SOURCE: String = "voiceSource"

        private const val KEY_KW_TEXT: String = "text"
        private const val KEY_KW_ENABLED: String = "enabled"

        @Volatile
        private var instance: ConfigRepository? = null

        /** 取单例。 */
        fun get(ctx: Context): ConfigRepository {
            val app = ctx.applicationContext ?: ctx
            instance?.let { return it }
            return synchronized(this) {
                instance ?: ConfigRepository(app).also { instance = it }
            }
        }
    }
}
