package com.redpacket.alarm.core

/**
 * 提醒动作裁决器：把「配置 + 来源开关 + 当前时刻」折算成一次具体的提醒动作。
 *
 * 裁决顺序：master_off → source_off → quiet_hours → ok。
 * 前三种情况一律返回空动作（sound/vibrate/headsUp 全 false）。
 */
object AlarmPolicy {

    /** 正常，按三个开关各自取值。 */
    const val REASON_OK: String = "ok"

    /** 总开关关闭。 */
    const val REASON_MASTER_OFF: String = "master_off"

    /** 该来源被关闭（防御性兜底；正常链路在服务入口已拦截）。 */
    const val REASON_SOURCE_OFF: String = "source_off"

    /** 处于静默时段：只记录，不提醒。 */
    const val REASON_QUIET_HOURS: String = "quiet_hours"

    /**
     * @param config 当前配置
     * @param sourceEnabled 该来源是否开启（防御性兜底）
     * @param minuteOfDay 当前时刻（分钟偏移）
     */
    fun decide(config: AppConfig, sourceEnabled: Boolean, minuteOfDay: Int): ActionPlan {
        if (!config.masterEnabled) {
            return ActionPlan(false, false, false, REASON_MASTER_OFF)
        }
        if (!sourceEnabled) {
            return ActionPlan(false, false, false, REASON_SOURCE_OFF)
        }
        val quiet = QuietHours.isQuiet(
            minuteOfDay = minuteOfDay,
            startMin = config.quietStart,
            endMin = config.quietEnd,
            enabled = config.quietEnabled
        )
        if (quiet) {
            return ActionPlan(false, false, false, REASON_QUIET_HOURS)
        }
        return ActionPlan(
            sound = config.soundEnabled,
            vibrate = config.vibrateEnabled,
            headsUp = config.headsUpEnabled,
            reason = REASON_OK
        )
    }
}
