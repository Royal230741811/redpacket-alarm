package com.redpacket.alarm.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * core/ 纯逻辑单测（JUnit4）。不依赖 Android，可 `./gradlew testDebugUnitTest` 直接跑。
 */
class CoreLogicTest {

    // ---------------- KeywordEngine ----------------

    @Test
    fun normalize_trimsLowercasesAndDropsInvisibleChars() {
        assertEquals("abc 红包", KeywordEngine.normalize("  ABC\u200B   红包  "))
        assertEquals("", KeywordEngine.normalize(null))
        assertEquals("", KeywordEngine.normalize("   "))
    }

    @Test
    fun normalize_collapsesFullWidthSpaceAndNbsp() {
        assertEquals("红包 雨", KeywordEngine.normalize("\u3000红包\u3000\u3000雨\u3000"))
        assertEquals("a b", KeywordEngine.normalize("a\u00A0b"))
        assertEquals(AddError.BLANK, KeywordEngine.validateAdd(emptyList(), "\u3000\u3000"))
    }

    @Test
    fun match_ignoresCaseAndSurroundingSpaces() {
        val kws = listOf(Keyword("红包", true))
        val m = KeywordEngine.match(kws, "  【直播】  ", "  限时 红包  雨 来了 ")
        assertTrue(m.hit)
        assertEquals(listOf("红包"), m.matched)
        assertEquals("红包", m.primaryKeyword)
    }

    @Test
    fun match_skipsDisabledKeywords() {
        val kws = listOf(Keyword("红包", false), Keyword("开抢", true))
        val m = KeywordEngine.match(kws, "开抢啦", "")
        assertTrue(m.hit)
        assertEquals(listOf("开抢"), m.matched)
    }

    @Test
    fun match_primaryIsLongestMatchedKeyword() {
        val kws = KeywordEngine.defaultKeywords()
        val m = KeywordEngine.match(kws, "口令红包来了", "倒计时 3 秒")
        assertTrue(m.hit)
        assertEquals("口令红包", m.primaryKeyword)
        assertTrue(m.matched.contains("红包"))
        assertTrue(m.matched.contains("口令红包"))
        assertTrue(m.matched.contains("倒计时"))
    }

    @Test
    fun match_noHitWhenNothingMatches() {
        val m = KeywordEngine.match(KeywordEngine.defaultKeywords(), "今日推荐", "看看这个")
        assertFalse(m.hit)
        assertTrue(m.matched.isEmpty())
        assertEquals("", m.primaryKeyword)
    }

    @Test
    fun matchText_worksAsKeywordTester() {
        val m = KeywordEngine.matchText(KeywordEngine.defaultKeywords(), "口令红包 已到账")
        assertTrue(m.hit)
        assertEquals("口令红包", m.primaryKeyword)
    }

    @Test
    fun validateAdd_blankTooLongDuplicate() {
        val list = listOf(Keyword("红包", true))
        assertEquals(AddError.BLANK, KeywordEngine.validateAdd(list, "   "))
        assertEquals(AddError.BLANK, KeywordEngine.validateAdd(list, null))
        assertEquals(AddError.DUPLICATE, KeywordEngine.validateAdd(list, " 红包 "))
        assertEquals(AddError.DUPLICATE, KeywordEngine.validateAdd(listOf(Keyword("ABC", true)), "abc"))
        assertEquals(AddError.TOO_LONG, KeywordEngine.validateAdd(list, "一".repeat(21)))
        assertNull(KeywordEngine.validateAdd(list, "一".repeat(20)))
    }

    @Test
    fun addKeyword_prependsAndIsEnabled() {
        val before = KeywordEngine.defaultKeywords()
        val after = KeywordEngine.addKeyword(before, "  秒杀  ")
        assertEquals(before.size + 1, after.size)
        assertEquals("秒杀", after[0].text)
        assertTrue(after[0].enabled)
        // 非法输入原样返回
        assertEquals(after.size, KeywordEngine.addKeyword(after, "   ").size)
    }

    @Test
    fun removeAndToggleKeyword() {
        val list = KeywordEngine.defaultKeywords()
        val removed = KeywordEngine.removeKeyword(list, " 红包 ")
        assertEquals(list.size - 1, removed.size)
        assertFalse(removed.any { it.text == "红包" })

        val off = KeywordEngine.toggleKeyword(list, "开抢", false)
        assertNotNull(off.firstOrNull { it.text == "开抢" && !it.enabled })
        val on = KeywordEngine.toggleKeyword(off, "开抢", true)
        assertNotNull(on.firstOrNull { it.text == "开抢" && it.enabled })
    }

    // ---------------- CooldownTracker ----------------

    @Test
    fun cooldown_evaluateBlocksWithinWindowThenAllows() {
        var now = 1_000L
        val tracker = CooldownTracker { now }
        val key = tracker.key("com.taobao.live", "红包")

        assertTrue(tracker.evaluate(key, 15_000L))
        now += 5_000L
        assertFalse(tracker.evaluate(key, 15_000L))
        now += 11_000L
        assertTrue(tracker.evaluate(key, 15_000L))
    }

    @Test
    fun cooldown_differentKeyIsIndependent() {
        val tracker = CooldownTracker { 5_000L }
        assertTrue(tracker.evaluate(tracker.key("com.taobao.live", "红包"), 15_000L))
        assertTrue(tracker.evaluate(tracker.key("com.taobao.taobao", "红包"), 15_000L))
    }

    @Test
    fun cooldown_duplicateContentDetected() {
        var now = 0L
        val tracker = CooldownTracker { now }
        assertFalse(tracker.isDuplicateContent("com.taobao.live", "标题|正文", 15_000L))
        now += 2_000L
        assertTrue(tracker.isDuplicateContent("com.taobao.live", "标题|正文", 15_000L))
        now += 20_000L
        assertFalse(tracker.isDuplicateContent("com.taobao.live", "标题|正文", 15_000L))
    }

    @Test
    fun cooldown_resetClearsState() {
        val tracker = CooldownTracker { 0L }
        val key = tracker.key("com.taobao.live", "红包")
        assertTrue(tracker.evaluate(key, 15_000L))
        tracker.reset()
        assertTrue(tracker.evaluate(key, 15_000L))
    }

    // ---------------- QuietHours ----------------

    @Test
    fun quiet_crossMidnight() {
        val start = QuietHours.minuteOfDay(23, 0) // 1380
        val end = QuietHours.minuteOfDay(8, 0)    // 480
        assertEquals(1380, start)
        assertEquals(480, end)

        assertTrue(QuietHours.isQuiet(QuietHours.minuteOfDay(23, 0), start, end, true))
        assertTrue(QuietHours.isQuiet(QuietHours.minuteOfDay(23, 59), start, end, true))
        assertTrue(QuietHours.isQuiet(QuietHours.minuteOfDay(0, 0), start, end, true))
        assertTrue(QuietHours.isQuiet(QuietHours.minuteOfDay(7, 59), start, end, true))
        assertFalse(QuietHours.isQuiet(QuietHours.minuteOfDay(8, 0), start, end, true))
        assertFalse(QuietHours.isQuiet(QuietHours.minuteOfDay(22, 59), start, end, true))
        assertFalse(QuietHours.isQuiet(QuietHours.minuteOfDay(22, 59), start, end, false))
    }

    @Test
    fun quiet_sameDayAndDegenerateRange() {
        val start = QuietHours.minuteOfDay(13, 0)
        val end = QuietHours.minuteOfDay(14, 0)
        assertTrue(QuietHours.isQuiet(QuietHours.minuteOfDay(13, 30), start, end, true))
        assertFalse(QuietHours.isQuiet(QuietHours.minuteOfDay(14, 0), start, end, true))
        // start == end 视为未设置，不静默
        assertFalse(QuietHours.isQuiet(QuietHours.minuteOfDay(13, 30), start, start, true))
    }

    @Test
    fun quiet_formatMinute() {
        assertEquals("23:00", QuietHours.formatMinute(1380))
        assertEquals("08:00", QuietHours.formatMinute(480))
        assertEquals("00:05", QuietHours.formatMinute(5))
    }

    // ---------------- AlarmPolicy ----------------

    @Test
    fun policy_masterOff() {
        val cfg = AppConfig(masterEnabled = false)
        val plan = AlarmPolicy.decide(cfg, true, 600)
        assertFalse(plan.sound)
        assertFalse(plan.vibrate)
        assertFalse(plan.headsUp)
        assertEquals(AlarmPolicy.REASON_MASTER_OFF, plan.reason)
    }

    @Test
    fun policy_sourceOff() {
        val plan = AlarmPolicy.decide(AppConfig(), false, 600)
        assertEquals(AlarmPolicy.REASON_SOURCE_OFF, plan.reason)
        assertFalse(plan.sound || plan.vibrate || plan.headsUp)
    }

    @Test
    fun policy_quietHoursSuppressesEverything() {
        val cfg = AppConfig(quietEnabled = true, quietStart = 1380, quietEnd = 480)
        val plan = AlarmPolicy.decide(cfg, true, 1381)
        assertEquals(AlarmPolicy.REASON_QUIET_HOURS, plan.reason)
        assertFalse(plan.sound)
        assertFalse(plan.vibrate)
        assertFalse(plan.headsUp)
    }

    @Test
    fun policy_okFollowsThreeSwitchesIndependently() {
        val cfg = AppConfig(
            soundEnabled = true,
            vibrateEnabled = false,
            headsUpEnabled = true,
            quietEnabled = false
        )
        val plan = AlarmPolicy.decide(cfg, true, 600)
        assertEquals(AlarmPolicy.REASON_OK, plan.reason)
        assertTrue(plan.sound)
        assertFalse(plan.vibrate)
        assertTrue(plan.headsUp)
    }

    // ---------------- Sources ----------------

    @Test
    fun sources_whitelist() {
        assertTrue(Sources.isMonitored(Sources.PKG_LIVE))
        assertTrue(Sources.isMonitored(Sources.PKG_TAOBAO))
        assertFalse(Sources.isMonitored(Sources.SELF))
        assertFalse(Sources.isMonitored("com.tencent.mm"))
        assertEquals("点淘", Sources.displayName(Sources.PKG_LIVE))
        assertEquals("淘宝", Sources.displayName(Sources.PKG_TAOBAO))
    }

    // ---------------- v1.1 增量：VoiceTranscriptMatcher ----------------

    @Test
    fun voiceCompact_dropsAllWhitespaceAndInvisibleChars() {
        assertEquals("抢红包", VoiceTranscriptMatcher.compact("抢 红 包"))
        assertEquals("抢红包", VoiceTranscriptMatcher.compact("\u3000抢\u3000红\u3000包\u3000"))
        assertEquals("抢红包", VoiceTranscriptMatcher.compact("抢\u00A0红包"))
        assertEquals("抢红包", VoiceTranscriptMatcher.compact("抢\u200B红包"))
        assertEquals("abc", VoiceTranscriptMatcher.compact("A B C"))
        assertEquals("", VoiceTranscriptMatcher.compact(null))
        assertEquals("", VoiceTranscriptMatcher.compact("   "))
    }

    @Test
    fun voiceMatch_vector1_spacedTranscriptHitsSingleKeyword() {
        val m = VoiceTranscriptMatcher.match("抢 红 包", listOf(Keyword("抢红包", true)))
        assertTrue(m.hit)
        assertEquals(listOf("抢红包"), m.matched)
        assertEquals("抢红包", m.primaryKeyword)
    }

    @Test
    fun voiceMatch_vector2_defaultKeywordsKeepListOrderAndLongestPrimary() {
        val m = VoiceTranscriptMatcher.match("红 包 雨 来 了", KeywordEngine.defaultKeywords())
        assertTrue(m.hit)
        assertEquals(listOf("红包", "红包雨"), m.matched)
        assertEquals("红包雨", m.primaryKeyword)
    }

    @Test
    fun voiceMatch_vector3_longestKeywordWins() {
        val m = VoiceTranscriptMatcher.match("口 令 红 包 已 到 账", KeywordEngine.defaultKeywords())
        assertTrue(m.hit)
        assertTrue(m.matched.contains("口令红包"))
        assertEquals("口令红包", m.primaryKeyword)
    }

    @Test
    fun voiceMatch_vector4to6_fullWidthNbspAndZeroWidthAreIgnored() {
        val kws = listOf(Keyword("抢红包", true))
        val m1 = VoiceTranscriptMatcher.match("\u3000抢\u3000红\u3000包\u3000", kws)
        val m2 = VoiceTranscriptMatcher.match("抢\u00A0红包", kws)
        val m3 = VoiceTranscriptMatcher.match("抢\u200B红包", kws)
        assertTrue(m1.hit)
        assertTrue(m2.hit)
        assertTrue(m3.hit)
        assertEquals("抢红包", m1.primaryKeyword)
        assertEquals("抢红包", m2.primaryKeyword)
        assertEquals("抢红包", m3.primaryKeyword)
    }

    @Test
    fun voiceMatch_vector7_lowercasesAsciiAndIgnoresSpaces() {
        val m = VoiceTranscriptMatcher.match("A B C", listOf(Keyword("abc", true)))
        assertTrue(m.hit)
        assertEquals(listOf("abc"), m.matched)
        assertEquals("abc", m.primaryKeyword)
    }

    @Test
    fun voiceMatch_vector8_skipsDisabledKeywords() {
        val kws = listOf(Keyword("红包", false), Keyword("开抢", true))
        val m = VoiceTranscriptMatcher.match("红 包 开 抢 啦", kws)
        assertTrue(m.hit)
        assertEquals(listOf("开抢"), m.matched)
        assertEquals("开抢", m.primaryKeyword)
    }

    @Test
    fun voiceMatch_vector9_blankOrNullTranscriptNeverHits() {
        val kws = KeywordEngine.defaultKeywords()
        assertEquals(MatchResult(false, emptyList(), ""), VoiceTranscriptMatcher.match("", kws))
        assertEquals(MatchResult(false, emptyList(), ""), VoiceTranscriptMatcher.match(null, kws))
        assertEquals(MatchResult(false, emptyList(), ""), VoiceTranscriptMatcher.match("   ", kws))
    }

    @Test
    fun voiceMatch_vector10_emptyKeywordsNeverHits() {
        val m = VoiceTranscriptMatcher.match("抢 红 包", emptyList())
        assertFalse(m.hit)
        assertTrue(m.matched.isEmpty())
        assertEquals("", m.primaryKeyword)
    }

    @Test
    fun voiceMatch_vector11_blankKeywordIsSkipped() {
        val kws = listOf(Keyword("  ", true), Keyword("", true))
        val m = VoiceTranscriptMatcher.match("随便说点什么", kws)
        assertFalse(m.hit)
        assertTrue(m.matched.isEmpty())
        assertEquals("", m.primaryKeyword)
    }

    @Test
    fun voiceMatch_vector12_equalLengthPrimaryTakesEarlierKeyword() {
        val kws = listOf(Keyword("红包", true), Keyword("开抢", true))
        val m = VoiceTranscriptMatcher.match("红 包 开 抢", kws)
        assertTrue(m.hit)
        assertEquals(listOf("红包", "开抢"), m.matched)
        assertEquals("红包", m.primaryKeyword)
    }

    @Test
    fun voiceMatch_vector13_longerKeywordWinsOverShorterOne() {
        val kws = listOf(Keyword("红包", true), Keyword("红包雨", true))
        val m = VoiceTranscriptMatcher.match("红包雨", kws)
        assertTrue(m.hit)
        assertEquals("红包雨", m.primaryKeyword)
    }

    @Test
    fun voiceMatch_dedupesByCompactedFormAndDisplaysTrimmedText() {
        val kws = listOf(Keyword("红包", true), Keyword("红 包", true), Keyword("  开抢  ", true))
        val m = VoiceTranscriptMatcher.match("红 包 开 抢", kws)
        assertTrue(m.hit)
        assertEquals(listOf("红包", "开抢"), m.matched)
    }

    @Test
    fun voiceMatch_duplicateCompactedFormNeverWinsPrimary() {
        // 同一压缩形只认列表里首次出现的词，primary 不得取到不在 matched 里的带空格变体
        val m = VoiceTranscriptMatcher.match("红包", listOf(Keyword("红包", true), Keyword("红 包", true)))
        assertTrue(m.hit)
        assertEquals(listOf("红包"), m.matched)
        assertEquals("红包", m.primaryKeyword)
    }

    // ---------------- v1.1 增量：VoiceSources ----------------

    @Test
    fun voiceSources_vector14_normalizeOnlyAcceptsMic() {
        assertEquals("mic", VoiceSources.MIC)
        assertEquals("internal", VoiceSources.INTERNAL)
        assertEquals(VoiceSources.MIC, VoiceSources.normalize("mic"))
        assertEquals(VoiceSources.INTERNAL, VoiceSources.normalize(null))
        assertEquals(VoiceSources.INTERNAL, VoiceSources.normalize("internal"))
        assertEquals(VoiceSources.INTERNAL, VoiceSources.normalize("INTERNAL"))
        assertEquals(VoiceSources.INTERNAL, VoiceSources.normalize("MIC"))
        assertEquals(VoiceSources.INTERNAL, VoiceSources.normalize("xx"))
    }

    @Test
    fun sources_voiceIsNotMonitoredByNotificationListener() {
        assertEquals("voice", Sources.PKG_VOICE)
        assertFalse(Sources.isMonitored(Sources.PKG_VOICE))
        assertEquals("直播语音", Sources.displayName(Sources.PKG_VOICE))
    }
}
