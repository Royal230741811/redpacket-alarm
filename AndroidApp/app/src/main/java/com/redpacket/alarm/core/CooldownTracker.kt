package com.redpacket.alarm.core

/**
 * 冷却 / 去重器。
 *
 * 两层保护：
 * 1. [evaluate]：按 "来源包名|命中关键词" 判冷却，**一次调用内完成「判定 + 记账」**；
 * 2. [isDuplicateContent]：按 "来源包名|内容摘要" 判重，防 OEM 重复回调。
 *
 * 纯 Kotlin，无 Android 依赖；时间由构造入参 [clock] 注入，便于单测。
 */
class CooldownTracker(private val clock: () -> Long = { System.currentTimeMillis() }) {

    private val lastFired: HashMap<String, Long> = HashMap()
    private val lastContent: HashMap<String, Long> = HashMap()

    /** 冷却 key：`来源包名|命中关键词`（不含 notification key / tag）。 */
    fun key(pkg: String, keyword: String): String = "$pkg|$keyword"

    /**
     * 判定是否已过冷却期；**若通过则立刻记下当前时间**。
     *
     * @return true = 不在冷却期（可以提醒）；false = 仍在冷却期（应丢弃）
     */
    @Synchronized
    fun evaluate(key: String, cooldownMs: Long): Boolean {
        val now = clock()
        val last = lastFired[key]
        if (last != null && cooldownMs > 0L && now - last < cooldownMs) {
            return false
        }
        lastFired[key] = now
        pruneIfNeeded(lastFired)
        return true
    }

    /**
     * 内容摘要去重：同一来源的相同文案在 [windowMs] 内只允许通过一次。
     *
     * @return true = 重复内容（应丢弃）；false = 首次出现（已记账）
     */
    @Synchronized
    fun isDuplicateContent(pkg: String, digest: String, windowMs: Long): Boolean {
        val now = clock()
        val k = "$pkg|$digest"
        val last = lastContent[k]
        if (last != null && windowMs > 0L && now - last < windowMs) {
            return true
        }
        lastContent[k] = now
        pruneIfNeeded(lastContent)
        return false
    }

    /** 清空全部计时（测试/退出用）。 */
    @Synchronized
    fun reset() {
        lastFired.clear()
        lastContent.clear()
    }

    /** 长跑进程里避免 Map 无界增长：超过阈值就整体清理一次。 */
    private fun pruneIfNeeded(map: HashMap<String, Long>) {
        if (map.size > MAX_ENTRIES) {
            map.clear()
        }
    }

    companion object {
        private const val MAX_ENTRIES: Int = 256
    }
}
