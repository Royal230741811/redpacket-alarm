package com.redpacket.alarm.data

/**
 * SharedPreferences 存储 key 常量集合（文件名 + 9 个 key）。
 */
internal object PKeys {

    /** SharedPreferences 文件名。 */
    const val FILE: String = "redpacket_alarm_prefs"

    /** 配置 JSON 对象（不含关键词）。 */
    const val CONFIG: String = "config_json"

    /** 关键词 JSON 数组。 */
    const val KEYWORDS: String = "keywords_json"

    /** 命中记录 JSON 数组（新 → 旧，≤ 50 条）。 */
    const val HITS: String = "hits_json"

    /** 今日命中计数的日期（yyyy-MM-dd）。 */
    const val TODAY_DATE: String = "today_date"

    /** 今日命中计数。 */
    const val TODAY_COUNT: String = "today_count"

    /** 最近一次收到被监听来源通知的时间（epoch millis）。 */
    const val LAST_NOTIFY_AT: String = "last_notify_at"

    /** 最近一次收到被监听来源通知的来源包名。 */
    const val LAST_NOTIFY_PKG: String = "last_notify_pkg"

    /** 首次启动说明引导是否已完成（一次性）。 */
    const val FIRST_LAUNCH_DONE: String = "first_launch_done"

    /** 首次进入直播语音卡片的一次性说明弹窗是否已确认（v1.1）。 */
    const val VOICE_GUIDE_DONE: String = "voice_guide_done"
}
