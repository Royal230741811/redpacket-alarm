package com.redpacket.alarm.core

import java.util.Locale

/**
 * 静默时段判定（分钟偏移口径，纯 Kotlin 无 Android 依赖）。
 *
 * 规则：
 * · 未启用 或 start == end → 不静默
 * · start < end → [start, end)
 * · start > end → [start, 1440) ∪ [0, end)（跨午夜，如 23:00–08:00）
 */
object QuietHours {

    /** 一天的总分钟数。 */
    const val MINUTES_PER_DAY: Int = 1440

    /** 时分 → 当天分钟偏移。 */
    fun minuteOfDay(hour: Int, minute: Int): Int {
        val h = ((hour % 24) + 24) % 24
        val m = ((minute % 60) + 60) % 60
        return h * 60 + m
    }

    /** 分钟偏移 → "HH:mm"。 */
    fun formatMinute(minute: Int): String {
        val mm = normalizeMinute(minute)
        return String.format(Locale.ROOT, "%02d:%02d", mm / 60, mm % 60)
    }

    /**
     * 是否处于静默时段。
     *
     * @param minuteOfDay 当前时刻（分钟偏移）
     * @param startMin 静默开始（分钟偏移）
     * @param endMin 静默结束（分钟偏移）
     * @param enabled 静默开关
     */
    fun isQuiet(minuteOfDay: Int, startMin: Int, endMin: Int, enabled: Boolean): Boolean {
        if (!enabled) return false
        val m = normalizeMinute(minuteOfDay)
        val s = normalizeMinute(startMin)
        val e = normalizeMinute(endMin)
        if (s == e) return false
        return if (s < e) {
            m >= s && m < e
        } else {
            m >= s || m < e
        }
    }

    /** 把任意整型分钟偏移折回 [0, 1440)。 */
    private fun normalizeMinute(minute: Int): Int {
        val m = minute % MINUTES_PER_DAY
        return if (m < 0) m + MINUTES_PER_DAY else m
    }
}
