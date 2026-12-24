package com.redpacket.alarm.util

import android.util.Log

/**
 * 极简日志封装：统一 `RedPacketAlarm-` 前缀 + 类 tag，内部 try/catch，
 * 任何情况下都不会因为日志本身抛异常（所有调用方都在 catch 里用它兜底）。
 */
object L {

    private const val PREFIX: String = "RedPacketAlarm-"
    private const val MAX_LEN: Int = 1000

    /** debug 日志。 */
    fun d(tag: String, msg: String) {
        try {
            Log.d(PREFIX + tag, msg.take(MAX_LEN))
        } catch (ignored: Throwable) {
            // 日志本身不允许影响主流程
        }
    }

    /** info 日志。 */
    fun i(tag: String, msg: String) {
        try {
            Log.i(PREFIX + tag, msg.take(MAX_LEN))
        } catch (ignored: Throwable) {
            // 忽略
        }
    }

    /** error 日志，可带异常。 */
    fun e(tag: String, msg: String, t: Throwable?) {
        try {
            if (t == null) {
                Log.e(PREFIX + tag, msg.take(MAX_LEN))
            } else {
                Log.e(PREFIX + tag, msg.take(MAX_LEN), t)
            }
        } catch (ignored: Throwable) {
            // 忽略
        }
    }
}
