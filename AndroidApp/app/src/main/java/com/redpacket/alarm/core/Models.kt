package com.redpacket.alarm.core

/**
 * 领域模型与常量。
 *
 * 本文件属于 core/ 纯逻辑层：**禁止 import 任何 android.* **，只依赖 JDK。
 */

/** 关键词：文本 + 是否启用。 */
data class Keyword(
    val text: String = "",
    val enabled: Boolean = true
)

/**
 * 一次命中记录。
 *
 * @param id 记录唯一 id（UUID）
 * @param time 命中时间（epoch millis）
 * @param sourcePackage 来源包名（点淘 / 手机淘宝）
 * @param title 原通知标题
 * @param text 原通知正文
 * @param keyword 触发本次命中的关键词（primaryKeyword）
 * @param actions 触发的提醒动作 token 列表，取值见 [ActionTokens]
 */
data class HitRecord(
    val id: String = "",
    val time: Long = 0L,
    val sourcePackage: String = "",
    val title: String = "",
    val text: String = "",
    val keyword: String = "",
    val actions: List<String> = emptyList()
)

/** 关键词匹配结果：是否命中、全部命中的关键词、最具体（最长）的命中词。 */
data class MatchResult(
    val hit: Boolean = false,
    val matched: List<String> = emptyList(),
    val primaryKeyword: String = ""
)

/**
 * 提醒动作裁决结果。
 *
 * @param reason 裁决原因，取值见 [com.redpacket.alarm.core.AlarmPolicy] 中的 REASON_*
 */
data class ActionPlan(
    val sound: Boolean = false,
    val vibrate: Boolean = false,
    val headsUp: Boolean = false,
    val reason: String = ""
)

/** 应用配置（持久化在 config_json / keywords_json 中）。 */
data class AppConfig(
    val masterEnabled: Boolean = true,
    val soundEnabled: Boolean = true,
    val vibrateEnabled: Boolean = true,
    val headsUpEnabled: Boolean = true,
    val sourceLive: Boolean = true,
    val sourceTaobao: Boolean = true,
    val cooldownSeconds: Int = 15,
    val quietEnabled: Boolean = false,
    val quietStart: Int = 1380,
    val quietEnd: Int = 480,
    val soundUri: String? = null,
    /** 直播语音提醒的音频来源（只持久化「上一次选择」，运行态由服务/按钮控制）。 */
    val voiceSource: String = VoiceSources.INTERNAL,
    val keywords: List<Keyword> = emptyList()
)

/** 提醒动作 token，写入 [HitRecord.actions]，UI 侧再翻译成中文文案。 */
object ActionTokens {
    const val SOUND: String = "SOUND"
    const val VIBRATE: String = "VIBRATE"
    const val HEADS_UP: String = "HEADS_UP"
}

/** 监听来源包名常量。 */
object Sources {
    const val PKG_LIVE: String = "com.taobao.live"
    const val PKG_TAOBAO: String = "com.taobao.taobao"
    const val SELF: String = "com.redpacket.alarm"

    /** 直播语音命中的来源标记（不是包名；仅用于命中记录的 sourcePackage 字段）。 */
    const val PKG_VOICE: String = "voice"

    /** 包名 → 用户可见名称。 */
    fun displayName(pkg: String): String = when (pkg) {
        PKG_LIVE -> "点淘"
        PKG_TAOBAO -> "淘宝"
        PKG_VOICE -> "直播语音"
        SELF -> "红包提醒"
        else -> pkg
    }

    /**
     * 是否属于允许监听的两个来源之一。
     * 注意：`voice` **不在**其中 —— 防止通知监听链路误接语音命中记录。
     */
    fun isMonitored(pkg: String): Boolean = pkg == PKG_LIVE || pkg == PKG_TAOBAO
}

/** 直播语音提醒的音频来源取值与规范化。 */
object VoiceSources {
    /** 内部音频（MediaProjection + AudioPlaybackCapture，Android 10+，默认）。 */
    const val INTERNAL: String = "internal"

    /** 麦克风（AudioRecord 拾取外放声，Android 8+）。 */
    const val MIC: String = "mic"

    /** 收敛为合法取值：只接受 `mic`，其余（null / 未知 / 大小写不符）一律落回 `internal`。幂等。 */
    fun normalize(s: String?): String = if (s == MIC) MIC else INTERNAL
}
