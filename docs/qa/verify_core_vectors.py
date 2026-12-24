#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify_core_vectors.py — QA 证据脚本（只读，不改工程源码）

用途：
    把 `app/src/main/java/com/redpacket/alarm/core/` 的 4 个纯逻辑类
    （KeywordEngine / QuietHours / CooldownTracker / AlarmPolicy + Models）
    按 **Kotlin 源码的实际行为** 1:1 复刻成 Python，再跑测试向量。
    断言基准来自 PRD(docs/01-PRD.md) 与架构(docs/02-ARCHITECTURE.md)，
    而不是照着源码臆测——这样"源码语义 vs 需求约定"的偏差才能被暴露。

关键复刻点（尽量贴合 JVM/Kotlin 语义，不用 Python 的近似行为）：
    · String.trim()      → 只裁掉 <= U+0020 的字符（Java 语义）
    · Regex("\\s+")      → 只匹配 [ \\t\\n\\x0B\\f\\r]（Java 默认无 UNICODE_CHARACTER_CLASS）
      （第 2 轮修复后源码正则改为 "[\\s\\u3000\\u00A0]+"，镜像已同步）
    · String.isBlank()   → Kotlin/JVM: Char.isWhitespace() = Character.isWhitespace() || Character.isSpaceChar()
                            即 Java 空白集 ∪ 所有 Zs/Zl/Zp 类目（含 U+3000 / U+00A0 / U+2003）
    · String.length      → UTF-16 码元个数（emoji 算 2）
    · lowercase(Locale.ROOT) → ASCII 小写（本向量集只涉及 ASCII / CJK）
    · 整数除法 / % 的取模语义与 Kotlin/JVM 一致（Python 的 % 对负数结果同号于除数，
      与 JVM 不同；此处按 Kotlin 代码的 ((x % n) + n) % n 写法单独实现）

运行： python docs/qa/verify_core_vectors.py
"""
from __future__ import annotations

import dataclasses
import re
import sys
import unicodedata
from typing import List, Optional

# =====================================================================
# 一、Kotlin 语义复刻层（严格按源码翻译）
# =====================================================================

MAX_KEYWORD_LENGTH = 20

# KeywordEngine.INVISIBLE_CHARS
INVISIBLE_CHARS = {
    "\u200B", "\u200C", "\u200D", "\u200E", "\u200F", "\u2060", "\uFEFF",
}

# Kotlin: Regex("[\\s\\u3000\\u00A0]+")（第 2 轮修复后的源码）
# Java 默认 \s == [ \t\n\x0B\f\r]，另加全角空格 U+3000 与不间断空格 U+00A0
WHITESPACE_REGEX = re.compile(r"[ \t\n\x0B\f\r\u3000\u00A0]+")


def _kt_is_whitespace(ch: str) -> bool:
    """Kotlin/JVM Char.isWhitespace() = Character.isWhitespace() || Character.isSpaceChar()。"""
    if ch in "\t\n\x0B\x0C\r\x1C\x1D\x1E\x1F":
        return True
    # Zs / Zl / Zp（覆盖 U+0020 U+00A0 U+1680 U+2000-200A U+202F U+205F U+3000 U+2028 U+2029）
    return unicodedata.category(ch) in ("Zs", "Zl", "Zp")


def _kt_is_blank(s: str) -> bool:
    """Kotlin CharSequence.isBlank()：空串或全部字符都是空白。"""
    return len(s) == 0 or all(_kt_is_whitespace(c) for c in s)


def _java_trim(s: str) -> str:
    """java.lang.String.trim(): 去掉首尾 code point <= U+0020 的字符。"""
    start, end = 0, len(s)
    while start < end and ord(s[start]) <= 0x20:
        start += 1
    while end > start and ord(s[end - 1]) <= 0x20:
        end -= 1
    return s[start:end]


def _kotlin_length(s: str) -> int:
    """Kotlin String.length == UTF-16 码元个数。"""
    return len(s.encode("utf-16-le")) // 2


@dataclasses.dataclass(frozen=True)
class Keyword:
    text: str = ""
    enabled: bool = True


@dataclasses.dataclass(frozen=True)
class MatchResult:
    hit: bool = False
    matched: List[str] = dataclasses.field(default_factory=list)
    primaryKeyword: str = ""


@dataclasses.dataclass(frozen=True)
class AppConfig:
    masterEnabled: bool = True
    soundEnabled: bool = True
    vibrateEnabled: bool = True
    headsUpEnabled: bool = True
    sourceLive: bool = True
    sourceTaobao: bool = True
    cooldownSeconds: int = 15
    quietEnabled: bool = False
    quietStart: int = 1380          # 23:00
    quietEnd: int = 480             # 08:00
    soundUri: Optional[str] = None
    keywords: List[Keyword] = dataclasses.field(default_factory=list)


@dataclasses.dataclass(frozen=True)
class ActionPlan:
    sound: bool = False
    vibrate: bool = False
    headsUp: bool = False
    reason: str = ""


# ---- KeywordEngine.kt ------------------------------------------------

def normalize(s: Optional[str]) -> str:
    """去零宽字符 → 折叠连续空白 → trim → 小写。"""
    if s is None:
        return ""
    sb = "".join(ch for ch in s if ch not in INVISIBLE_CHARS)
    collapsed = WHITESPACE_REGEX.sub(" ", sb)
    return _java_trim(collapsed).lower()


def default_keywords() -> List[Keyword]:
    return [
        Keyword("红包", True), Keyword("开抢", True), Keyword("抢红包", True),
        Keyword("预约", True), Keyword("红包雨", True), Keyword("口令红包", True),
        Keyword("倒计时", True), Keyword("到账", True), Keyword("开奖", True),
        Keyword("福袋", True),
    ]


def validate_add(lst: List[Keyword], input_: Optional[str]) -> Optional[str]:
    n = normalize(input_)
    if _kt_is_blank(n):          # 第 2 轮修复：isEmpty() → isBlank()
        return "BLANK"
    if _kotlin_length(n) > MAX_KEYWORD_LENGTH:
        return "TOO_LONG"
    if any(normalize(k.text) == n for k in lst):
        return "DUPLICATE"
    return None


def add_keyword(lst: List[Keyword], input_: Optional[str]) -> List[Keyword]:
    if validate_add(lst, input_) is not None:
        return lst
    return [Keyword(normalize(input_), True)] + list(lst)


def remove_keyword(lst: List[Keyword], text: Optional[str]) -> List[Keyword]:
    n = normalize(text)
    if n == "":
        return list(lst)
    return [k for k in lst if normalize(k.text) != n]


def toggle_keyword(lst: List[Keyword], text: Optional[str], enabled: bool) -> List[Keyword]:
    n = normalize(text)
    if n == "":
        return list(lst)
    return [dataclasses.replace(k, enabled=enabled) if normalize(k.text) == n else k for k in lst]


def match(keywords: List[Keyword], title: Optional[str], text: Optional[str]) -> MatchResult:
    t = normalize(title)
    b = normalize(text)
    matched: List[str] = []
    primary = ""
    primary_len = 0
    for kw in keywords:
        if not kw.enabled:
            continue
        nk = normalize(kw.text)
        if nk == "":
            continue
        hit = (t != "" and nk in t) or (b != "" and nk in b)
        if not hit:
            continue
        display = _java_trim(kw.text)
        if not any(normalize(x) == nk for x in matched):
            matched.append(display)
        ln = _kotlin_length(display)
        if ln > primary_len:
            primary_len = ln
            primary = display
    if not matched:
        return MatchResult(False, [], "")
    return MatchResult(True, matched, primary)


def match_text(keywords: List[Keyword], input_: Optional[str]) -> MatchResult:
    return match(keywords, None, input_)


# ---- QuietHours.kt ---------------------------------------------------

MINUTES_PER_DAY = 1440


def _normalize_minute(minute: int) -> int:
    m = _jvm_mod(minute, MINUTES_PER_DAY)
    return m + MINUTES_PER_DAY if m < 0 else m


def _truncdiv(a: int, b: int) -> int:
    """JVM 整数除法（向零取整）。"""
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


def _jvm_mod(a: int, b: int) -> int:
    return a - _truncdiv(a, b) * b


def minute_of_day(hour: int, minute: int) -> int:
    h = _jvm_mod(_jvm_mod(hour, 24) + 24, 24)
    m = _jvm_mod(_jvm_mod(minute, 60) + 60, 60)
    return h * 60 + m


def format_minute(minute: int) -> str:
    mm = _normalize_minute(minute)
    return "%02d:%02d" % (mm // 60, mm % 60)


def is_quiet(minute_of_day_: int, start_min: int, end_min: int, enabled: bool) -> bool:
    if not enabled:
        return False
    m = _normalize_minute(minute_of_day_)
    s = _normalize_minute(start_min)
    e = _normalize_minute(end_min)
    if s == e:
        return False
    if s < e:
        return s <= m < e
    return m >= s or m < e


# ---- CooldownTracker.kt ---------------------------------------------

MAX_ENTRIES = 256


class CooldownTracker:
    def __init__(self, clock=None):
        self._clock = clock or (lambda: 0)
        self.last_fired = {}
        self.last_content = {}

    @staticmethod
    def key(pkg: str, keyword: str) -> str:
        return "%s|%s" % (pkg, keyword)

    def evaluate(self, key: str, cooldown_ms: int) -> bool:
        now = self._clock()
        last = self.last_fired.get(key)
        if last is not None and cooldown_ms > 0 and (now - last) < cooldown_ms:
            return False
        self.last_fired[key] = now
        if len(self.last_fired) > MAX_ENTRIES:
            self.last_fired.clear()
        return True

    def is_duplicate_content(self, pkg: str, digest: str, window_ms: int) -> bool:
        now = self._clock()
        k = "%s|%s" % (pkg, digest)
        last = self.last_content.get(k)
        if last is not None and window_ms > 0 and (now - last) < window_ms:
            return True
        self.last_content[k] = now
        if len(self.last_content) > MAX_ENTRIES:
            self.last_content.clear()
        return False

    def reset(self) -> None:
        self.last_fired.clear()
        self.last_content.clear()


# ---- AlarmPolicy.kt --------------------------------------------------

REASON_OK = "ok"
REASON_MASTER_OFF = "master_off"
REASON_SOURCE_OFF = "source_off"
REASON_QUIET_HOURS = "quiet_hours"


def decide(config: AppConfig, source_enabled: bool, minute_of_day_: int) -> ActionPlan:
    if not config.masterEnabled:
        return ActionPlan(False, False, False, REASON_MASTER_OFF)
    if not source_enabled:
        return ActionPlan(False, False, False, REASON_SOURCE_OFF)
    quiet = is_quiet(minute_of_day_, config.quietStart, config.quietEnd, config.quietEnabled)
    if quiet:
        return ActionPlan(False, False, False, REASON_QUIET_HOURS)
    return ActionPlan(config.soundEnabled, config.vibrateEnabled, config.headsUpEnabled, REASON_OK)


# ---- Models.kt -------------------------------------------------------

class Sources:
    PKG_LIVE = "com.taobao.live"
    PKG_TAOBAO = "com.taobao.taobao"
    SELF = "com.redpacket.alarm"

    @staticmethod
    def display_name(pkg: str) -> str:
        return {
            Sources.PKG_LIVE: "点淘",
            Sources.PKG_TAOBAO: "淘宝",
            Sources.SELF: "红包提醒",
        }.get(pkg, pkg)

    @staticmethod
    def is_monitored(pkg: str) -> bool:
        return pkg in (Sources.PKG_LIVE, Sources.PKG_TAOBAO)


class ActionTokens:
    SOUND = "SOUND"
    VIBRATE = "VIBRATE"
    HEADS_UP = "HEADS_UP"


# =====================================================================
# 二、测试向量
# =====================================================================

RESULTS = []   # (group, case, expected, actual, ok, note)


def check(group, case, expected, actual, note=""):
    ok = expected == actual
    RESULTS.append((group, case, repr(expected), repr(actual), ok, note))
    return ok


def section_a():
    g = "A KeywordEngine"

    # --- A1 normalize ---
    check(g, "normalize 首尾半角空格", "red红包", normalize("  red红包  "))
    check(g, "normalize 大小写(RED红包→red红包)", "red红包", normalize("RED红包"))
    check(g, "normalize 零宽字符 U+200B", "红包", normalize("红\u200b包"))
    check(g, "normalize 零宽字符全系列",
          "abc", normalize("a\u200bb\u200cc\u200d\u200e\u200f\u2060\ufeff"))
    check(g, "normalize 连续空白折叠", "a b c", normalize("a   b\tc"))
    check(g, "normalize 首尾空白(含tab/nl)", "红包", normalize("\t\n 红包 \n\t"))
    check(g, "normalize null → 空串", "", normalize(None))
    check(g, "normalize 纯空白串 → 空串", "", normalize("   \t \n "))
    # ---- 第 2 轮回归：全角空格 U+3000 / 不间断空格 U+00A0（P2-1 修复后） ----
    check(g, "normalize 全角空格 U+3000 首尾被裁", "红包",
          normalize("\u3000红包\u3000"), "R2 修复项：正则已含 \\u3000 → 折成空格再 trim")
    check(g, "normalize 全角空格内部折叠为半角", "红包 雨",
          normalize("\u3000红包\u3000\u3000雨\u3000"), "同 CoreLogicTest 新增用例")
    check(g, "normalize NBSP U+00A0 折叠为半角", "a b",
          normalize("a\u00A0b"), "R2 修复项：正则已含 \\u00A0")
    check(g, "normalize NBSP 首尾被裁", "红包", normalize("\u00A0\u00A0红包\u00A0"))
    check(g, "normalize 全角/半角混合折叠", "a b c",
          normalize("a\u3000 \u00a0b\t\u3000c"))
    # 残留边界：其它 Unicode 空白（EM SPACE 等）不在正则里，不被折叠
    check(g, "normalize EM SPACE U+2003 仍不被折叠（残留边界，可接受）",
          "\u2003x", normalize("\u2003x"),
          "记录：U+2000–U+200A/U+202F/U+205F 不在正则内；但 isBlank() 能拦住纯此类输入")

    # --- A2 match ---
    kws_hb = [Keyword("红包", True)]
    check(g, "match 标题命中", MatchResult(True, ["红包"], "红包"),
          match(kws_hb, "有红包快来", "无关"))
    check(g, "match 正文命中", MatchResult(True, ["红包"], "红包"),
          match(kws_hb, "无关标题", "有红包快来"))
    check(g, "match 标题+正文跨字段命中(两个不同词)",
          MatchResult(True, ["红包", "开抢"], "红包"),
          match([Keyword("红包", True), Keyword("开抢", True)], "红包", "开抢"))
    check(g, "match 大小写不敏感(关键字 RED 命中 red)",
          True, match([Keyword("RED红包", True)], "red红包来了", "").hit)
    check(g, "match 正文大小写不敏感",
          True, match([Keyword("red", True)], "", "RED 来了").hit)

    kws_dup = [Keyword("红包", True), Keyword("红包", True), Keyword("口令红包", True)]
    r = match(kws_dup, "口令红包", "")
    check(g, "match 重复词去重(matched 不含重复)", ["红包", "口令红包"], r.matched,
          "顺序按列表顺序，primary 取最长")
    check(g, "match primaryKeyword 取最长", "口令红包", r.primaryKeyword)

    r2 = match([Keyword("红包", True), Keyword("开抢", True)], "红包开抢", "")
    check(g, "match 多个等长命中 → primary 取列表靠前", "红包", r2.primaryKeyword)
    check(g, "match 顺序与关键词列表顺序一致", ["红包", "开抢"], r2.matched)

    check(g, "match 无命中 hit=False", MatchResult(False, [], ""),
          match(default_keywords(), "今日推荐", "看看这个"))
    check(g, "match 空标题+空正文", MatchResult(False, [], ""), match(default_keywords(), "", ""))
    check(g, "match null 标题+null 正文", MatchResult(False, [], ""),
          match(default_keywords(), None, None))
    check(g, "match 只给标题 null", MatchResult(False, [], ""),
          match(default_keywords(), None, None))
    check(g, "match 停用词不参与", MatchResult(False, [], ""),
          match([Keyword("红包", False)], "红包来了", "红包"))
    check(g, "match 停用+启用混排（只返回启用命中的）",
          MatchResult(True, ["开抢"], "开抢"),
          match([Keyword("红包", False), Keyword("开抢", True)], "开抢啦 红包", ""))
    check(g, "match 关键词空串不参与（不会全命中）", MatchResult(False, [], ""),
          match([Keyword("", True), Keyword("   ", True)], "随便什么", "随便"))
    check(g, "match 关键词带首尾空格仍能命中", True,
          match([Keyword(" 红包 ", True)], "有红包", "").hit)
    check(g, "match 关键词大小写 + 正文大小写混合", True,
          match([Keyword("HONGBAO", True)], "", "hongbao 已到账").hit)
    check(g, "match display 保留关键词原始大小写(trim 后)",
          ["HongBao"], match([Keyword("HongBao", True)], "hongbao 到了", "").matched)
    check(g, "match 标题含全角空格仍命中", True,
          match([Keyword("红包", True)], "\u3000限时红包\u3000", "").hit, "R2 回归")
    check(g, "match 正文含 NBSP 仍命中", True,
          match([Keyword("红包", True)], "", "限时\u00A0红包").hit, "R2 回归")
    check(g, "match 规范化后相同关键词在 matched 内去重",
          ["红包"], match([Keyword("红包", True), Keyword(" 红包 ", True)], "红包", "").matched)

    r3 = match(default_keywords(), "口令红包来了", "倒计时 3 秒")
    check(g, "match 默认词库：primary=口令红包", "口令红包", r3.primaryKeyword)
    check(g, "match 默认词库：matched 含 红包/口令红包/倒计时",
          ["红包", "口令红包", "倒计时"], r3.matched)

    # --- A3 validateAdd ---
    lst = [Keyword("红包", True)]
    check(g, "validateAdd 空白串 → BLANK", "BLANK", validate_add(lst, "   "))
    check(g, "validateAdd null → BLANK", "BLANK", validate_add(lst, None))
    check(g, "validateAdd 空串 → BLANK", "BLANK", validate_add(lst, ""))
    check(g, "validateAdd 21 字符 → TOO_LONG", "TOO_LONG", validate_add(lst, "一" * 21))
    check(g, "validateAdd 20 字符 → 允许", None, validate_add(lst, "一" * 20))
    check(g, "validateAdd 重复（大小写不同）→ DUPLICATE", "DUPLICATE",
          validate_add([Keyword("ABC", True)], "abc"))
    check(g, "validateAdd 重复（首尾空格不同）→ DUPLICATE", "DUPLICATE",
          validate_add(lst, " 红包 "))
    check(g, "validateAdd 合法新词 → None", None, validate_add(lst, "秒杀"))

    # ---- 第 2 轮回归：isBlank() 生效后，纯 Unicode 空白一律 BLANK ----
    check(g, "validateAdd 仅全角空格 → BLANK", "BLANK", validate_add(lst, "\u3000"),
          "R2 修复项：原为 None（可存入非法词）")
    check(g, "validateAdd 仅 NBSP → BLANK", "BLANK", validate_add(lst, "\u00A0"))
    check(g, "validateAdd 仅 EM SPACE(U+2003) → BLANK（isBlank 认 Zs）", "BLANK",
          validate_add(lst, "\u2003"), "较修复前更强：isBlank 覆盖全部 Zs/Zl/Zp")
    check(g, "validateAdd 两个全角空格 → BLANK", "BLANK", validate_add([], "\u3000\u3000"),
          "同 CoreLogicTest 新增用例")
    check(g, "validateAdd 带全角空格的重复词 → DUPLICATE", "DUPLICATE",
          validate_add(lst, "\u3000红包\u3000"),
          "R2 修复项：原会被绕过重复校验（normalize 成 \u3000红包\u3000）")
    check(g, "validateAdd 含换行+零宽字符 → BLANK", "BLANK",
          validate_add(lst, "\u200b\n\t "))

    # --- A4 add/remove/toggle ---
    before = default_keywords()
    after = add_keyword(before, "  秒杀  ")
    check(g, "addKeyword 新词插到列表头部", "秒杀", after[0].text,
          "PRD 4.2「添加后追加到列表顶部并启用」✓")
    check(g, "addKeyword 新词默认启用", True, after[0].enabled)
    check(g, "addKeyword 带全角空格被归一为纯词", "秒杀",
          add_keyword(before, "\u3000秒杀\u3000")[0].text, "R2 回归")
    check(g, "addKeyword 保存的是 normalize 后的文本", "abc", add_keyword(before, " ABC ")[0].text,
          "用户输入 ABC 会被存成 abc（UI 回显为小写）")
    check(g, "addKeyword 长度 +1", len(before) + 1, len(after))
    check(g, "addKeyword 非法输入原样返回", len(after), len(add_keyword(after, "  ")))
    check(g, "removeKeyword 按规范化文本匹配", before[1:], remove_keyword(before, " 红包 "))
    check(g, "removeKeyword 未知词不变", len(before), len(remove_keyword(before, "不存在的词")))
    check(g, "removeKeyword 空/空串不变", len(before), len(remove_keyword(before, "   ")))
    check(g, "removeKeyword 重复项全部移除", 1,
          len(remove_keyword([Keyword("红包", True), Keyword("红包", False), Keyword("开抢", True)], "红包")))
    off = toggle_keyword(before, "开抢", False)
    check(g, "toggleKeyword 停用", False, [k for k in off if k.text == "开抢"][0].enabled)
    check(g, "toggleKeyword 未知词不变（长度不变）", len(before), len(toggle_keyword(before, "xx", False)))
    check(g, "toggleKeyword 大小写/空格归一匹配", False,
          [k for k in toggle_keyword([Keyword("ABC", True)], " abc ", False)][0].enabled)


def section_b():
    g = "B QuietHours"
    s, e = minute_of_day(23, 0), minute_of_day(8, 0)
    check(g, "minuteOfDay(23,0)=1380", 1380, s)
    check(g, "minuteOfDay(8,0)=480", 480, e)
    for h, m, exp in [(22, 59, False), (23, 0, True), (23, 30, True), (0, 0, True),
                      (3, 15, True), (7, 59, True), (8, 0, False), (8, 1, False), (12, 0, False)]:
        check(g, "cross-midnight 23:00-08:00 @%02d:%02d" % (h, m), exp,
              is_quiet(minute_of_day(h, m), s, e, True))
    check(g, "cross-midnight 未启用 → 不静默", False, is_quiet(23 * 60, s, e, False))
    check(g, "cross-midnight minuteOfDay=0（00:00 边界）", True, is_quiet(0, s, e, True))
    check(g, "cross-midnight minuteOfDay=1439（23:59）", True, is_quiet(1439, s, e, True))

    s2, e2 = minute_of_day(12, 0), minute_of_day(13, 0)
    check(g, "同日 12:00-13:00 @11:59", False, is_quiet(12 * 60 - 1, s2, e2, True))
    check(g, "同日 12:00-13:00 @12:00（含开始）", True, is_quiet(12 * 60, s2, e2, True))
    check(g, "同日 12:00-13:00 @12:59", True, is_quiet(12 * 60 + 59, s2, e2, True))
    check(g, "同日 12:00-13:00 @13:00（不含结束）", False, is_quiet(13 * 60, s2, e2, True))
    check(g, "同日 12:00-13:00 未启用", False, is_quiet(12 * 60 + 30, s2, e2, False))

    check(g, "start==end → 不静默（按源码/架构约定）", False, is_quiet(13 * 60 + 30, s2, s2, True))
    check(g, "start==end 且 enabled=false", False, is_quiet(13 * 60 + 30, s2, s2, False))

    check(g, "minuteOfDay 越界(1440) 归一为 00:00", True, is_quiet(1440, s, e, True))
    check(g, "minuteOfDay 负数(-1) 归一为 23:59", True, is_quiet(-1, s, e, True))
    # start=1500 归一为 01:00(60)，end=08:00(480)，[60,480)
    check(g, "start 越界(1500→01:00) @00:30 不在区间", False, is_quiet(30, 1500, 480, True))
    check(g, "start 越界(1500→01:00) @01:30 在区间", True, is_quiet(90, 1500, 480, True))

    check(g, "minuteOfDay(25,70) 归一", minute_of_day(25, 70), minute_of_day(1, 10))
    check(g, "minuteOfDay 负数入参", minute_of_day(-1, 0), 23 * 60)

    check(g, "formatMinute(1380)", "23:00", format_minute(1380))
    check(g, "formatMinute(480)", "08:00", format_minute(480))
    check(g, "formatMinute(0)", "00:00", format_minute(0))
    check(g, "formatMinute(5)", "00:05", format_minute(5))
    check(g, "formatMinute(1439)", "23:59", format_minute(1439))
    check(g, "formatMinute(1440) 越界归一", "00:00", format_minute(1440))
    check(g, "formatMinute(-1) 越界归一", "23:59", format_minute(-1))


def section_c():
    g = "C CooldownTracker"
    now = [1000]

    def clock():
        return now[0]

    t = CooldownTracker(clock)
    k = t.key("com.taobao.live", "红包")
    check(g, "key 组成 = pkg|keyword", "com.taobao.live|红包", k)
    check(g, "evaluate 首次 true", True, t.evaluate(k, 15000))
    now[0] = 1000 + 5000
    check(g, "evaluate 窗口内 false", False, t.evaluate(k, 15000))
    now[0] = 1000 + 14999
    check(g, "evaluate 差 14999ms（差 1ms 到窗口）false", False, t.evaluate(k, 15000))
    now[0] = 1000 + 15000
    check(g, "evaluate 恰好等于冷却窗口 → true（源码用 `<`，边界放行）", True,
          t.evaluate(k, 15000), "文档未明确 >= 还是 >，此处记录源码语义")
    check(g, "evaluate 同一 key 第二次按上次时间重算（17000 起算）", False, t.evaluate(k, 15000))

    t2 = CooldownTracker(lambda: 5000)
    check(g, "不同 pkg 同 keyword 互不影响(1)", True, t2.evaluate(t2.key("com.taobao.live", "红包"), 15000))
    check(g, "不同 pkg 同 keyword 互不影响(2)", True, t2.evaluate(t2.key("com.taobao.taobao", "红包"), 15000))
    check(g, "同 pkg 不同 keyword 互不影响", True, t2.evaluate(t2.key("com.taobao.live", "开抢"), 15000))
    check(g, "同 pkg 同 keyword 再调用 → false", False, t2.evaluate(t2.key("com.taobao.live", "红包"), 15000))
    check(g, "cooldownMs <= 0 → 永不放行抑制（永远 true）", True,
          t2.evaluate(t2.key("com.taobao.live", "红包"), 0))

    t3 = CooldownTracker(lambda: 0)
    check(g, "isDuplicateContent 首次 false（非重复）", False,
          t3.is_duplicate_content("com.taobao.live", "标题|正文", 15000))
    check(g, "isDuplicateContent 同来源同摘要窗口内 true", True,
          t3.is_duplicate_content("com.taobao.live", "标题|正文", 15000))
    check(g, "isDuplicateContent 不同来源同摘要 false", False,
          t3.is_duplicate_content("com.taobao.taobao", "标题|正文", 15000))
    check(g, "isDuplicateContent 同来源不同摘要 false", False,
          t3.is_duplicate_content("com.taobao.live", "标题|正文2", 15000))
    t4 = CooldownTracker(lambda: 0)
    t4.is_duplicate_content("com.taobao.live", "d", 15000)
    t4._clock = lambda: 15000
    check(g, "isDuplicateContent 恰好等于窗口 → false（边界放行）", False,
          t4.is_duplicate_content("com.taobao.live", "d", 15000))
    t4._clock = lambda: 30000
    check(g, "isDuplicateContent 窗口过期后 false", False,
          t4.is_duplicate_content("com.taobao.live", "d", 15000))

    t5 = CooldownTracker(lambda: 0)
    kk = t5.key("com.taobao.live", "红包")
    t5.evaluate(kk, 15000)
    t5.is_duplicate_content("com.taobao.live", "d", 15000)
    t5.reset()
    check(g, "reset 后 evaluate 重新放行", True, t5.evaluate(kk, 15000))
    check(g, "reset 后 isDuplicateContent 重新为 false", False,
          t5.is_duplicate_content("com.taobao.live", "d", 15000))

    # 收录时钟注入是否可测
    check(g, "构造注入时钟可测（cooldown 判定跟随注入时间）", True,
          CooldownTracker(lambda: 42).evaluate("k", 1000))

    # 时钟回拨（NTP 校正）行为
    t6 = CooldownTracker(lambda: 10000)
    t6.evaluate("k", 15000)
    t6._clock = lambda: 9000      # 回拨 1s
    check(g, "时钟回拨时仍判 false（now-last 为负，视为冷却中）", False,
          t6.evaluate("k", 15000), "风险提示：回拨后需等时钟追上，非阻断问题")

    # MAX_ENTRIES 剪枝
    t7 = CooldownTracker(lambda: 0)
    for i in range(256):
        t7.evaluate("k%d" % i, 15000)
    check(g, "256 条目未触发剪枝", 256, len(t7.last_fired))
    t7.evaluate("k256", 15000)
    check(g, "257 条目触发整体 clear（连刚写入的也一起清）", 0, len(t7.last_fired),
          "风险提示：clear 后冷却态全丢，极端场景会多响一次；非阻断")


def section_d():
    g = "D AlarmPolicy"
    p = decide(AppConfig(masterEnabled=False), True, 600)
    check(g, "master 关闭 → 全 false", ActionPlan(False, False, False, REASON_MASTER_OFF), p)
    check(g, "master 关闭原因", "master_off", p.reason)

    p = decide(AppConfig(), False, 600)
    check(g, "来源关闭 → 全 false", ActionPlan(False, False, False, REASON_SOURCE_OFF), p)

    p = decide(AppConfig(masterEnabled=False), False, 600)
    check(g, "master 优先级高于来源（同时关 → master_off）", "master_off", p.reason)

    cfg = AppConfig(quietEnabled=True, quietStart=1380, quietEnd=480)
    p = decide(cfg, True, 1381)
    check(g, "静默命中 → 全 false + quiet_hours",
          ActionPlan(False, False, False, REASON_QUIET_HOURS), p)
    p = decide(cfg, True, 480)
    check(g, "静默结束时刻 08:00 → 正常 ok", "ok", p.reason)
    p = decide(AppConfig(quietEnabled=True, quietStart=1380, quietEnd=480, masterEnabled=False), True, 1381)
    check(g, "master 优先于静默（master_off 先返回）", "master_off", p.reason)
    p = decide(AppConfig(quietEnabled=True, quietStart=1380, quietEnd=480), False, 1381)
    check(g, "来源优先于静默（source_off 先返回）", "source_off", p.reason)
    p = decide(AppConfig(quietEnabled=False, quietStart=1380, quietEnd=480), True, 1381)
    check(g, "静默开关关闭 → 不抑制", "ok", p.reason)

    p = decide(AppConfig(soundEnabled=True, vibrateEnabled=False, headsUpEnabled=True), True, 600)
    check(g, "混合组合 声开/震关/悬浮开", ActionPlan(True, False, True, "ok"), p)
    p = decide(AppConfig(soundEnabled=False, vibrateEnabled=True, headsUpEnabled=False), True, 600)
    check(g, "混合组合 声关/震开/悬浮关", ActionPlan(False, True, False, "ok"), p)
    p = decide(AppConfig(soundEnabled=False, vibrateEnabled=False, headsUpEnabled=False), True, 600)
    check(g, "三关全关 → ok 但三个 false", ActionPlan(False, False, False, "ok"), p,
          "此时 AlarmNotifier.notifyHit 会直接跳过，只落记录")
    p = decide(AppConfig(), True, 600)
    check(g, "默认配置（非静默）→ 三个全 true", ActionPlan(True, True, True, "ok"), p)

    # 跨午夜边界再验一次（经 decide）
    cfg2 = AppConfig(quietEnabled=True, quietStart=0, quietEnd=0)
    check(g, "quietStart==quietEnd → 视为不静默", "ok", decide(cfg2, True, 0).reason)


def section_e():
    g = "E Models"
    check(g, "Sources.PKG_LIVE", "com.taobao.live", Sources.PKG_LIVE)
    check(g, "Sources.PKG_TAOBAO", "com.taobao.taobao", Sources.PKG_TAOBAO)
    check(g, "Sources.SELF", "com.redpacket.alarm", Sources.SELF)
    check(g, "displayName(点淘)", "点淘", Sources.display_name("com.taobao.live"))
    check(g, "displayName(淘宝)", "淘宝", Sources.display_name("com.taobao.taobao"))
    check(g, "displayName(self)", "红包提醒", Sources.display_name("com.redpacket.alarm"))
    check(g, "displayName(未知包名回退原包名)", "com.x.y", Sources.display_name("com.x.y"))
    check(g, "isMonitored(live)", True, Sources.is_monitored("com.taobao.live"))
    check(g, "isMonitored(taobao)", True, Sources.is_monitored("com.taobao.taobao"))
    check(g, "isMonitored(self)=False", False, Sources.is_monitored("com.redpacket.alarm"))
    check(g, "isMonitored(其他)=False", False, Sources.is_monitored("com.tencent.mm"))
    check(g, "isMonitored(空串)=False", False, Sources.is_monitored(""))
    check(g, "ActionTokens.SOUND", "SOUND", ActionTokens.SOUND)
    check(g, "ActionTokens.VIBRATE", "VIBRATE", ActionTokens.VIBRATE)
    check(g, "ActionTokens.HEADS_UP", "HEADS_UP", ActionTokens.HEADS_UP)
    d = AppConfig()
    check(g, "AppConfig 默认冷却 15s", 15, d.cooldownSeconds)
    check(g, "AppConfig 默认静默 23:00-08:00", (1380, 480), (d.quietStart, d.quietEnd))
    check(g, "AppConfig 默认静默关闭", False, d.quietEnabled)
    check(g, "AppConfig 默认三动作全开", (True, True, True),
          (d.soundEnabled, d.vibrateEnabled, d.headsUpEnabled))
    check(g, "AppConfig 默认两来源全开", (True, True), (d.sourceLive, d.sourceTaobao))


# =====================================================================
# 三、输出
# =====================================================================

def main():
    section_a()
    section_b()
    section_c()
    section_d()
    section_e()

    groups = []
    for row in RESULTS:
        if row[0] not in groups:
            groups.append(row[0])

    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r[4])
    failed = total - passed

    width = max(len(r[1]) for r in RESULTS)
    for gname in groups:
        rows = [r for r in RESULTS if r[0] == gname]
        gp = sum(1 for r in rows if r[4])
        print("\n=== %s ===  (%d/%d)" % (gname, gp, len(rows)))
        for _, case, exp, act, ok, note in rows:
            flag = "PASS" if ok else "FAIL"
            line = "  [%s] %-*s | 期望 %s | 实际 %s" % (flag, width, case, exp, act)
            print(line)
            if note:
                print("        ↳ %s" % note)

    print("\n" + "=" * 72)
    print("合计：%d 项，PASS %d，FAIL %d" % (total, passed, failed))
    print("=" * 72)
    if failed:
        print("\nFAIL 明细：")
        for r in RESULTS:
            if not r[4]:
                print("  - [%s] %s | 期望 %s | 实际 %s" % (r[0], r[1], r[2], r[3]))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
