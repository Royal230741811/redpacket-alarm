#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify_core_test_parity.py — 第 H 项（加分）：核对 `app/src/test/.../CoreLogicTest.kt`
里的每条断言是否与 `core/` 源码语义一致。

本机没有 JDK / Gradle，跑不了 `./gradlew testDebugUnitTest`；这里用
`verify_core_vectors.py` 里 1:1 复刻的语义，把 CoreLogicTest 的 22 个 @Test
方法逐条断言重放一遍：如果断言与源码实际行为冲突，用户将来在 Android Studio
里跑单测就会红——必须在交付前报出来。

运行： python docs/qa/verify_core_test_parity.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from verify_core_vectors import (  # noqa: E402
    ActionPlan, AppConfig, Keyword, MatchResult, Sources,
    REASON_MASTER_OFF, REASON_OK, REASON_QUIET_HOURS, REASON_SOURCE_OFF,
    CooldownTracker, add_keyword, default_keywords, format_minute, is_quiet,
    match, match_text, minute_of_day, normalize, remove_keyword, toggle_keyword,
    validate_add, decide,
)

ROWS = []


def eq(method, label, expected, actual):
    ROWS.append((method, label, repr(expected), repr(actual), expected == actual))


def run():
    # 1) normalize_trimsLowercasesAndDropsInvisibleChars
    m = "normalize_..."
    eq(m, 'normalize("  ABC\\u200B   红包  ")', "abc 红包", normalize("  ABC\u200b   红包  "))
    eq(m, "normalize(null)", "", normalize(None))
    eq(m, 'normalize("   ")', "", normalize("   "))

    # 1b) normalize_collapsesFullWidthSpaceAndNbsp（第 2 轮新增，@Test 21→22）
    m = "normalize_collapsesFullWidth..."
    eq(m, 'normalize("\u3000红包\u3000\u3000雨\u3000")', "红包 雨",
       normalize("\u3000红包\u3000\u3000雨\u3000"))
    eq(m, 'normalize("a\u00A0b")', "a b", normalize("a\u00a0b"))
    eq(m, 'validateAdd(emptyList(),"\u3000\u3000")', "BLANK",
       validate_add([], "\u3000\u3000"))

    # 2) match_ignoresCaseAndSurroundingSpaces
    m = "match_ignoresCase..."
    r = match([Keyword("红包", True)], "  【直播】  ", "  限时 红包  雨 来了 ")
    eq(m, "hit", True, r.hit)
    eq(m, "matched", ["红包"], r.matched)
    eq(m, "primaryKeyword", "红包", r.primaryKeyword)

    # 3) match_skipsDisabledKeywords
    m = "match_skipsDisabled..."
    r = match([Keyword("红包", False), Keyword("开抢", True)], "开抢啦", "")
    eq(m, "hit", True, r.hit)
    eq(m, "matched", ["开抢"], r.matched)

    # 4) match_primaryIsLongestMatchedKeyword
    m = "match_primaryIsLongest..."
    r = match(default_keywords(), "口令红包来了", "倒计时 3 秒")
    eq(m, "hit", True, r.hit)
    eq(m, "primaryKeyword", "口令红包", r.primaryKeyword)
    eq(m, "contains 红包", True, "红包" in r.matched)
    eq(m, "contains 口令红包", True, "口令红包" in r.matched)
    eq(m, "contains 倒计时", True, "倒计时" in r.matched)

    # 5) match_noHitWhenNothingMatches
    m = "match_noHit..."
    r = match(default_keywords(), "今日推荐", "看看这个")
    eq(m, "hit", False, r.hit)
    eq(m, "matched.isEmpty", True, len(r.matched) == 0)
    eq(m, "primaryKeyword", "", r.primaryKeyword)

    # 6) matchText_worksAsKeywordTester
    m = "matchText..."
    r = match_text(default_keywords(), "口令红包 已到账")
    eq(m, "hit", True, r.hit)
    eq(m, "primaryKeyword", "口令红包", r.primaryKeyword)

    # 7) validateAdd_blankTooLongDuplicate
    m = "validateAdd..."
    lst = [Keyword("红包", True)]
    eq(m, 'validateAdd(list,"   ")', "BLANK", validate_add(lst, "   "))
    eq(m, "validateAdd(list,null)", "BLANK", validate_add(lst, None))
    eq(m, 'validateAdd(list," 红包 ")', "DUPLICATE", validate_add(lst, " 红包 "))
    eq(m, 'validateAdd([ABC],"abc")', "DUPLICATE", validate_add([Keyword("ABC", True)], "abc"))
    eq(m, 'validateAdd(list,"一"*21)', "TOO_LONG", validate_add(lst, "一" * 21))
    eq(m, 'validateAdd(list,"一"*20)', None, validate_add(lst, "一" * 20))

    # 8) addKeyword_prependsAndIsEnabled
    m = "addKeyword_prepends..."
    before = default_keywords()
    after = add_keyword(before, "  秒杀  ")
    eq(m, "size+1", len(before) + 1, len(after))
    eq(m, "after[0].text", "秒杀", after[0].text)
    eq(m, "after[0].enabled", True, after[0].enabled)
    eq(m, "非法输入原样返回", len(after), len(add_keyword(after, "   ")))

    # 9) removeAndToggleKeyword
    m = "removeAndToggle..."
    lst = default_keywords()
    removed = remove_keyword(lst, " 红包 ")
    eq(m, "size-1", len(lst) - 1, len(removed))
    eq(m, 'none text=="红包"', False, any(k.text == "红包" for k in removed))
    off = toggle_keyword(lst, "开抢", False)
    eq(m, "开抢 stopped", True, any(k.text == "开抢" and not k.enabled for k in off))
    on = toggle_keyword(off, "开抢", True)
    eq(m, "开抢 enabled again", True, any(k.text == "开抢" and k.enabled for k in on))

    # 10) cooldown_evaluateBlocksWithinWindowThenAllows
    m = "cooldown_blocksThenAllows"
    now = [1000]

    def clock():
        return now[0]

    t = CooldownTracker(clock)
    key = t.key("com.taobao.live", "红包")
    eq(m, "首次 true", True, t.evaluate(key, 15000))
    now[0] += 5000
    eq(m, "+5s false", False, t.evaluate(key, 15000))
    now[0] += 11000
    eq(m, "+11s(累计16s) true", True, t.evaluate(key, 15000))

    # 11) cooldown_differentKeyIsIndependent
    m = "cooldown_differentKey"
    t = CooldownTracker(lambda: 5000)
    eq(m, "live key true", True, t.evaluate(t.key("com.taobao.live", "红包"), 15000))
    eq(m, "taobao key true", True, t.evaluate(t.key("com.taobao.taobao", "红包"), 15000))

    # 12) cooldown_duplicateContentDetected
    m = "cooldown_duplicateContent"
    now = [0]
    t = CooldownTracker(clock)
    eq(m, "首次 false", False, t.is_duplicate_content("com.taobao.live", "标题|正文", 15000))
    now[0] += 2000
    eq(m, "+2s true", True, t.is_duplicate_content("com.taobao.live", "标题|正文", 15000))
    now[0] += 20000
    eq(m, "+20s false", False, t.is_duplicate_content("com.taobao.live", "标题|正文", 15000))

    # 13) cooldown_resetClearsState
    m = "cooldown_reset"
    t = CooldownTracker(lambda: 0)
    key = t.key("com.taobao.live", "红包")
    eq(m, "首次 true", True, t.evaluate(key, 15000))
    t.reset()
    eq(m, "reset 后 true", True, t.evaluate(key, 15000))

    # 14) quiet_crossMidnight
    m = "quiet_crossMidnight"
    s = minute_of_day(23, 0)
    e = minute_of_day(8, 0)
    eq(m, "start==1380", 1380, s)
    eq(m, "end==480", 480, e)
    eq(m, "23:00 quiet", True, is_quiet(minute_of_day(23, 0), s, e, True))
    eq(m, "23:59 quiet", True, is_quiet(minute_of_day(23, 59), s, e, True))
    eq(m, "00:00 quiet", True, is_quiet(minute_of_day(0, 0), s, e, True))
    eq(m, "07:59 quiet", True, is_quiet(minute_of_day(7, 59), s, e, True))
    eq(m, "08:00 not quiet", False, is_quiet(minute_of_day(8, 0), s, e, True))
    eq(m, "22:59 not quiet", False, is_quiet(minute_of_day(22, 59), s, e, True))
    eq(m, "22:59 disabled not quiet", False, is_quiet(minute_of_day(22, 59), s, e, False))

    # 15) quiet_sameDayAndDegenerateRange
    m = "quiet_sameDay"
    s = minute_of_day(13, 0)
    e = minute_of_day(14, 0)
    eq(m, "13:30 quiet", True, is_quiet(minute_of_day(13, 30), s, e, True))
    eq(m, "14:00 not quiet", False, is_quiet(minute_of_day(14, 0), s, e, True))
    eq(m, "start==end not quiet", False, is_quiet(minute_of_day(13, 30), s, s, True))

    # 16) quiet_formatMinute
    m = "quiet_formatMinute"
    eq(m, "1380", "23:00", format_minute(1380))
    eq(m, "480", "08:00", format_minute(480))
    eq(m, "5", "00:05", format_minute(5))

    # 17) policy_masterOff
    m = "policy_masterOff"
    p = decide(AppConfig(masterEnabled=False), True, 600)
    eq(m, "sound", False, p.sound)
    eq(m, "vibrate", False, p.vibrate)
    eq(m, "headsUp", False, p.headsUp)
    eq(m, "reason", REASON_MASTER_OFF, p.reason)

    # 18) policy_sourceOff
    m = "policy_sourceOff"
    p = decide(AppConfig(), False, 600)
    eq(m, "reason", REASON_SOURCE_OFF, p.reason)
    eq(m, "all false", False, p.sound or p.vibrate or p.headsUp)

    # 19) policy_quietHoursSuppressesEverything
    m = "policy_quietHours"
    p = decide(AppConfig(quietEnabled=True, quietStart=1380, quietEnd=480), True, 1381)
    eq(m, "reason", REASON_QUIET_HOURS, p.reason)
    eq(m, "sound", False, p.sound)
    eq(m, "vibrate", False, p.vibrate)
    eq(m, "headsUp", False, p.headsUp)

    # 20) policy_okFollowsThreeSwitchesIndependently
    m = "policy_ok"
    p = decide(AppConfig(soundEnabled=True, vibrateEnabled=False, headsUpEnabled=True,
                         quietEnabled=False), True, 600)
    eq(m, "reason", REASON_OK, p.reason)
    eq(m, "sound", True, p.sound)
    eq(m, "vibrate", False, p.vibrate)
    eq(m, "headsUp", True, p.headsUp)

    # 21) sources_whitelist
    m = "sources_whitelist"
    eq(m, "isMonitored(live)", True, Sources.is_monitored(Sources.PKG_LIVE))
    eq(m, "isMonitored(taobao)", True, Sources.is_monitored(Sources.PKG_TAOBAO))
    eq(m, "isMonitored(self)", False, Sources.is_monitored(Sources.SELF))
    eq(m, "isMonitored(wechat)", False, Sources.is_monitored("com.tencent.mm"))
    eq(m, "displayName(live)", "点淘", Sources.display_name(Sources.PKG_LIVE))
    eq(m, "displayName(taobao)", "淘宝", Sources.display_name(Sources.PKG_TAOBAO))


def main():
    run()
    total = len(ROWS)
    bad = [r for r in ROWS if not r[4]]
    for method, label, exp, act, ok in ROWS:
        if not ok:
            print("[FAIL] %-28s %-32s 期望 %s 实际 %s" % (method, label, exp, act))
    print("=" * 72)
    print("CoreLogicTest 断言重放：%d 条断言，一致 %d 条，冲突 %d 条" % (total, total - len(bad), len(bad)))
    print("结论：%s" % ("CoreLogicTest 的断言与 core/ 源码语义一致，将来在 Android Studio 里跑不会红"
                        if not bad else "存在断言与实现冲突，需修测试或改实现"))
    print("=" * 72)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
