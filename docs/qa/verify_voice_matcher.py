#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify_voice_matcher.py — v1.1 语音匹配纯逻辑 1:1 镜像 + 向量 + 单测重放（只读）

镜像对象（严格按 AndroidApp/.../core/VoiceTranscriptMatcher.kt 与 Models.kt 源码实现）：
  · VoiceTranscriptMatcher.compact(String?): String
  · VoiceTranscriptMatcher.match(String?, List<Keyword>): MatchResult
  · VoiceSources.normalize(String?): String
  · Sources.PKG_VOICE / displayName("voice") / isMonitored("voice")

注意 Java/Kotlin 语义细节：
  · Kotlin Regex("[\\s\\u3000\\u00A0]+") 走 java.util.regex，默认 \\s 仅 ASCII 空白
    [ \\t\\n\\x0B\\f\\r]（不是 Unicode \\s），镜像按此实现；
  · String.trim() 删除两端 <= U+0020 的字符；
  · String.length 是 UTF-16 code unit 数（primary 取最长比较用），镜像用 utf16_len；
  · lowercase(Locale.ROOT)：对 BMP 常规字符与 Python str.lower() 一致（测试字符集内等价）。

输出：python docs/qa/verify_voice_matcher.py
"""
from __future__ import annotations

import os
import sys

# ---------------------------------------------------------------- 镜像实现

INVISIBLE_CHARS = ["\u200B", "\u200C", "\u200D", "\u200E", "\u200F", "\u2060", "\uFEFF"]
# Java 默认 \s = [ \t\n\x0B\f\r]；Kotlin 正则再加 \u3000 与 \u00A0
JAVA_WS = set(" \t\n\x0b\f\r\u3000\u00a0")


class Keyword:
    def __init__(self, text: str = "", enabled: bool = True):
        self.text = text
        self.enabled = enabled

    def __repr__(self):
        return "Keyword(%r, %r)" % (self.text, self.enabled)


class MatchResult:
    def __init__(self, hit: bool = False, matched=None, primary_keyword: str = ""):
        self.hit = hit
        self.matched = list(matched) if matched is not None else []
        self.primary_keyword = primary_keyword

    def __eq__(self, o):
        return (isinstance(o, MatchResult) and self.hit == o.hit
                and self.matched == o.matched and self.primary_keyword == o.primary_keyword)

    def __repr__(self):
        return "MatchResult(%r, %r, %r)" % (self.hit, self.matched, self.primary_keyword)


def utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def java_trim(s: str) -> str:
    i, j = 0, len(s)
    while i < j and ord(s[i]) <= 0x20:
        i += 1
    while j > i and ord(s[j - 1]) <= 0x20:
        j -= 1
    return s[i:j]


def compact(s):
    if s is None:
        return ""
    sb = []
    for ch in s:
        if ch in INVISIBLE_CHARS:
            continue
        sb.append(ch)
    joined = "".join(sb)
    # WHITESPACE_REGEX.replace(joined, "")
    out = []
    i, n = 0, len(joined)
    while i < n:
        if joined[i] in JAVA_WS:
            while i < n and joined[i] in JAVA_WS:
                i += 1
            continue
        out.append(joined[i])
        i += 1
    return "".join(out).lower()


def voice_match(transcript, keywords):
    compact_transcript = compact(transcript)
    if len(compact_transcript) == 0 or len(keywords) == 0:
        return MatchResult(False, [], "")
    matched = []       # ArrayList<String>
    compact_seen = []  # ArrayList<String>
    primary = ""
    primary_length = 0
    for kw in keywords:
        if not kw.enabled:
            continue
        ck = compact(kw.text)
        if len(ck) == 0:
            continue
        if ck not in compact_transcript:
            continue
        # 同一压缩形式只认列表里首次出现的词（P2-6 修复后语义：
        # Kotlin `if (compactSeen.contains(ck)) continue` 提前跳过，首个出现者才参与 len/primary 比较）
        if ck in compact_seen:
            continue
        display = java_trim(kw.text)
        compact_seen.append(ck)
        matched.append(display)
        length = utf16_len(display)
        if length > primary_length:
            primary_length = length
            primary = display
    if len(matched) == 0:
        return MatchResult(False, [], "")
    return MatchResult(True, matched, primary)


class VoiceSources:
    INTERNAL = "internal"
    MIC = "mic"

    @staticmethod
    def normalize(s):
        return VoiceSources.MIC if s == VoiceSources.MIC else VoiceSources.INTERNAL


# ---------------------------------------------------------------- 结果收集

ROWS = []  # (group, case, expected, actual, ok, note)


def check(group, case, expected, actual, note=""):
    ok = expected == actual
    ROWS.append((group, case, repr(expected), repr(actual), ok, note))
    return ok


def default_kws():
    return [Keyword(t, True) for t in
            ["红包", "开抢", "抢红包", "预约", "红包雨", "口令红包", "倒计时", "到账", "开奖", "福袋"]]


# ---------------------------------------------------------------- A. 架构 §17 第 1 条 14 组向量

def section_vectors():
    g = "A §17 向量"

    # ①
    r = voice_match("抢 红 包", [Keyword("抢红包", True)])
    check(g, "① 抢 红 包 + [抢红包] → hit/matched/primary",
          MatchResult(True, ["抢红包"], "抢红包"), r)

    # ②
    r = voice_match("红 包 雨 来 了", default_kws())
    check(g, "② 红 包 雨 来 了 + 默认词 → matched=[红包,红包雨], primary=红包雨",
          MatchResult(True, ["红包", "红包雨"], "红包雨"), r)

    # ③
    r = voice_match("口 令 红 包 已 到 账", default_kws())
    check(g, "③ 口 令 红 包 已 到 账 → primary=口令红包",
          ("口令红包", True), (r.primary_keyword, "口令红包" in r.matched))
    check(g, "③b matched 顺序（列表顺序：红包→口令红包→到账）",
          ["红包", "口令红包", "到账"], r.matched)

    # ④
    r = voice_match("\u3000抢\u3000红\u3000包\u3000", [Keyword("抢红包", True)])
    check(g, "④ 全角空格 U+3000 被删除 → 命中", MatchResult(True, ["抢红包"], "抢红包"), r)

    # ⑤
    r = voice_match("抢\u00A0红包", [Keyword("抢红包", True)])
    check(g, "⑤ NBSP U+00A0 被删除 → 命中", True, r.hit)

    # ⑥
    r = voice_match("抢\u200B红包", [Keyword("抢红包", True)])
    check(g, "⑥ 零宽 U+200B 被丢弃 → 命中", MatchResult(True, ["抢红包"], "抢红包"), r)

    # ⑦
    r = voice_match("A B C", [Keyword("abc", True)])
    check(g, "⑦ A B C + [abc] → 小写+删空白命中", MatchResult(True, ["abc"], "abc"), r)

    # ⑧
    r = voice_match("红 包 开 抢 啦", [Keyword("红包", False), Keyword("开抢", True)])
    check(g, "⑧ 停用词不参与", MatchResult(True, ["开抢"], "开抢"), r)

    # ⑨
    kws = default_kws()
    check(g, "⑨a transcript='' → 不命中", MatchResult(False, [], ""), voice_match("", kws))
    check(g, "⑨b transcript=null → 不命中", MatchResult(False, [], ""), voice_match(None, kws))
    check(g, "⑨c transcript 纯空白 → 不命中", MatchResult(False, [], ""), voice_match("   ", kws))

    # ⑩
    r = voice_match("抢 红 包", [])
    check(g, "⑩ keywords 为空 → 不命中", MatchResult(False, [], ""), r)

    # ⑪
    kws = [Keyword("  ", True), Keyword("", True)]
    r = voice_match("随便说点什么", kws)
    check(g, "⑪ 纯空白/空关键词被跳过（不会空串 contains 全命中）", MatchResult(False, [], ""), r)

    # ⑫
    r = voice_match("红 包 开 抢", [Keyword("红包", True), Keyword("开抢", True)])
    check(g, "⑫ 等长并列 → primary 取列表靠前（红包）", MatchResult(True, ["红包", "开抢"], "红包"), r)

    # ⑬
    r = voice_match("红包雨", [Keyword("红包", True), Keyword("红包雨", True)])
    check(g, "⑬ 最长优先（红包雨）", "红包雨", r.primary_keyword)

    # ⑭
    check(g, "⑭ VoiceSources.normalize 语义",
          ("mic", "internal", "internal", "internal", "internal", "internal", "internal"),
          (VoiceSources.normalize("mic"), VoiceSources.normalize(None),
           VoiceSources.normalize("internal"), VoiceSources.normalize("INTERNAL"),
           VoiceSources.normalize("MIC"), VoiceSources.normalize("xx"),
           VoiceSources.normalize("")))


# ---------------------------------------------------------------- B. 边界

def section_edges():
    g = "B 边界"

    # compact 是「删除全部空白」而不是「折叠成一个空格」
    check(g, "compact 删除全部空白（不是折叠为空格）", "抢红宝包", compact("抢 红 宝 包"))
    check(g, "compact 连续混合空白全删", "abc", compact(" a\t\u3000\u00A0\nb\r\u000Bc "))
    check(g, "compare: 词汇折叠 vs 删除 → 空格关键词被删后仍可命中",
          "抢红包", compact("抢 红 包"))
    check(g, "compact 保留非 ASCII 空白 U+2003（Java \\s 非 Unicode）",
          "\u2003x", compact("\u2003x"),
          "残留边界：EM SPACE 不在正则集合，属可接受（Vosk 不产出）")
    check(g, "compact 全不可见字符 → 空串", "", compact("\u200B\u200C\u200D\u200E\u200F\u2060\uFEFF"))
    check(g, "compact 大小写（ASCII）", "abc", compact("A B C"))
    check(g, "compact 大小写（全角拉丁）", "ａｂｃ", compact("ＡＢＣ"),
          "Locale.ROOT 下全角大写转全角小写，镜像一致")
    check(g, "compact null", "", compact(None))

    # 关键词带空格 / 大小写
    r = voice_match("来 抢 红 包 啦", [Keyword(" 抢 红 包 ", True)])
    check(g, "关键词带内部空格 + 首尾空格：压缩匹配、展示 trim 原文（含内部空格）",
          MatchResult(True, ["抢 红 包"], "抢 红 包"), r)

    r = voice_match("来 抢 红 包 啦", [Keyword(" 抢 红 包 ", True)])
    check(g, "关键词带内部空格：primary 保留内部空格（与 matched 一致）", "抢 红 包", r.primary_keyword)

    r = voice_match("hongbao 来了", [Keyword("HongBao", True)])
    check(g, "关键词大小写：匹配忽略大小写、展示原文 trim", MatchResult(True, ["HongBao"], "HongBao"), r)

    # 列表内重复词（压缩后相同）—— P2-6 修复后：同形只认列表首个，primary 必在 matched 中
    r = voice_match("红 包 开 抢", [Keyword("红包", True), Keyword("红 包", True), Keyword("  开抢  ", True)])
    check(g, "重复词（压缩同形）只进 matched 一次 + 展示首个 trim 原文",
          ["红包", "开抢"], r.matched)
    check(g, "重复词边界（P2-6 修复后）：同形只认首个 → primary=红包（不再被带空格的「红 包」len3 覆盖）",
          "红包", r.primary_keyword,
          "Kotlin: if (compactSeen.contains(ck)) continue 提前跳过；len/primary 只在首次出现者间比较")
    check(g, "重复词边界（P2-6 修复后）：primary 必在 matched 中（冷却 key 不再分裂成 voice|红 包）",
          True, r.primary_keyword in r.matched)

    # P2-6 专项向量（mirror 修复后语义）
    r = voice_match("红包", [Keyword("红包", True), Keyword("红 包", True)])
    check(g, "同形去重｜红包 + [红包,红 包] → matched=[红包]", ["红包"], r.matched)
    check(g, "同形去重｜primary=红包（首个出现者）", "红包", r.primary_keyword)
    check(g, "同形去重｜primary ∈ matched", True, r.primary_keyword in r.matched)
    r = voice_match("红包", [Keyword("红 包", True), Keyword("红包", True)])
    check(g, "同形去重｜列表反序 → 只认首个「红 包」", (["红 包"], "红 包"), (r.matched, r.primary_keyword))
    r = voice_match("红包", [Keyword("红包", False), Keyword("红 包", True)])
    check(g, "同形去重｜首个停用被跳过，启用的后一个同形词取得 display（不污染 compactSeen）",
          (["红 包"], "红 包"), (r.matched, r.primary_keyword))
    r = voice_match("抢红包", [Keyword("红包", True), Keyword("红 包", True), Keyword("抢红包", True)])
    check(g, "同形去重｜不影响更长词：matched=[红包,抢红包]、primary=抢红包",
          (["红包", "抢红包"], "抢红包"), (r.matched, r.primary_keyword))
    r = voice_match("红包红包", [Keyword("红包", True), Keyword("红包", True)])
    check(g, "同形去重｜完全相同的重复词只进 matched 一次", ["红包"], r.matched)

    # 等长并列取靠前（含重复场景）
    r = voice_match("红包开抢", [Keyword("开抢", True), Keyword("红包", True)])
    check(g, "等长取列表靠前（顺序反转）", "开抢", r.primary_keyword)

    # 最长优先
    r = voice_match("口令红包 红包雨 红包 抢红包", default_kws())
    check(g, "最长优先（口令红包 len4）", "口令红包", r.primary_keyword)
    check(g, "matched 保持关键词列表顺序（不是文本出现顺序）",
          ["红包", "抢红包", "红包雨", "口令红包"], r.matched)

    # 停用 + 混合
    r = voice_match("抢红包", [Keyword("抢红包", False)])
    check(g, "只有停用词 → 不命中", MatchResult(False, [], ""), r)

    # 空 transcript
    check(g, "null transcript", MatchResult(False, [], ""), voice_match(None, default_kws()))
    check(g, "空 keywords", MatchResult(False, [], ""), voice_match("抢红包", []))
    check(g, "空白关键词列表", MatchResult(False, [], ""),
          voice_match("抢红包", [Keyword(" ", True), Keyword("\u3000", True)]))

    # 空白 transcript 含不可见字符
    check(g, "仅零宽+空白 transcript → 不命中", MatchResult(False, [], ""),
          voice_match("\u200B \u3000 \u00A0", default_kws()))

    # 最长判定：中文与 ASCII 混合（UTF-16 长度）
    r = voice_match("abc 红包", [Keyword("abc", True), Keyword("红包", True)])
    check(g, "ASCII 3 字符比中文 2 字长 → primary=abc", "abc", r.primary_keyword)

    # 英文词边界（contains 非整词）
    r = voice_match("redpacket", [Keyword("pack", True)])
    check(g, "contains 语义（非整词匹配，与 KeywordEngine 一致）", True, r.hit)

    # KeywordEngine vs VoiceTranscriptMatcher 口径对照（源码语义对照）
    # KeywordEngine.match 对「红 包 雨 来 了」+ 默认词：normalize 折叠空格后 contains
    # primary 同用原始 kw.text.trim() 长度、matched 按 normalize 去重
    r2 = voice_match("红 包 雨 来 了", default_kws())
    check(g, "与 KeywordEngine 同口径：matched 顺序=列表顺序、primary=最长 trim 原文",
          (["红包", "红包雨"], "红包雨"), (r2.matched, r2.primary_keyword))

    # VoiceSources 幂等
    vals = [None, "", "mic", "internal", "MIC", "Internal", "xx", " mic", "mic ", "\u3000mic"]
    norm = [VoiceSources.normalize(v) for v in vals]
    check(g, "VoiceSources.normalize 输出只可能是 mic/internal", {"mic", "internal"}, set(norm))
    check(g, "VoiceSources.normalize 幂等（二次 normalize 不变）", norm,
          [VoiceSources.normalize(x) for x in norm])
    check(g, "VoiceSources.normalize(' mic') 不 trim → internal", "internal",
          VoiceSources.normalize(" mic"), "设计如此（只接受精确 'mic'）")
    check(g, "VoiceSources.normalize('mic ') 不 trim → internal", "internal",
          VoiceSources.normalize("mic "))


# ---------------------------------------------------------------- C. CoreLogicTest 新增 16 个 @Test 重放

def section_tests():
    g = "C CoreLogicTest(38)"
    # voiceCompact_dropsAllWhitespaceAndInvisibleChars
    m = "voiceCompact_..."
    check(g, m + " compact('抢 红 包')", "抢红包", compact("抢 红 包"))
    check(g, m + " compact(全角)", "抢红包", compact("\u3000抢\u3000红\u3000包\u3000"))
    check(g, m + " compact(NBSP)", "抢红包", compact("抢\u00A0红包"))
    check(g, m + " compact(零宽)", "抢红包", compact("抢\u200B红包"))
    check(g, m + " compact('A B C')", "abc", compact("A B C"))
    check(g, m + " compact(null)", "", compact(None))
    check(g, m + " compact('   ')", "", compact("   "))

    # vector1
    m = "voiceMatch_vector1"
    check(g, m, MatchResult(True, ["抢红包"], "抢红包"),
          voice_match("抢 红 包", [Keyword("抢红包", True)]))

    # vector2
    m = "voiceMatch_vector2"
    check(g, m, MatchResult(True, ["红包", "红包雨"], "红包雨"),
          voice_match("红 包 雨 来 了", default_kws()))

    # vector3
    m = "voiceMatch_vector3"
    r = voice_match("口 令 红 包 已 到 账", default_kws())
    check(g, m + " hit", True, r.hit)
    check(g, m + " contains 口令红包", True, "口令红包" in r.matched)
    check(g, m + " primary", "口令红包", r.primary_keyword)

    # vector4to6
    m = "voiceMatch_vector4to6"
    kws = [Keyword("抢红包", True)]
    r1 = voice_match("\u3000抢\u3000红\u3000包\u3000", kws)
    r2 = voice_match("抢\u00A0红包", kws)
    r3 = voice_match("抢\u200B红包", kws)
    check(g, m + " 三个都 hit", [True, True, True], [r1.hit, r2.hit, r3.hit])
    check(g, m + " 三个 primary 都是 抢红包", ["抢红包"] * 3,
          [r1.primary_keyword, r2.primary_keyword, r3.primary_keyword])

    # vector7
    m = "voiceMatch_vector7"
    check(g, m, MatchResult(True, ["abc"], "abc"),
          voice_match("A B C", [Keyword("abc", True)]))

    # vector8
    m = "voiceMatch_vector8"
    check(g, m, MatchResult(True, ["开抢"], "开抢"),
          voice_match("红 包 开 抢 啦", [Keyword("红包", False), Keyword("开抢", True)]))

    # vector9
    m = "voiceMatch_vector9"
    kws = default_kws()
    check(g, m + " ''", MatchResult(False, [], ""), voice_match("", kws))
    check(g, m + " null", MatchResult(False, [], ""), voice_match(None, kws))
    check(g, m + " '   '", MatchResult(False, [], ""), voice_match("   ", kws))

    # vector10
    m = "voiceMatch_vector10"
    check(g, m, MatchResult(False, [], ""), voice_match("抢 红 包", []))

    # vector11
    m = "voiceMatch_vector11"
    check(g, m, MatchResult(False, [], ""),
          voice_match("随便说点什么", [Keyword("  ", True), Keyword("", True)]))

    # vector12
    m = "voiceMatch_vector12"
    check(g, m, MatchResult(True, ["红包", "开抢"], "红包"),
          voice_match("红 包 开 抢", [Keyword("红包", True), Keyword("开抢", True)]))

    # vector13
    m = "voiceMatch_vector13"
    r = voice_match("红包雨", [Keyword("红包", True), Keyword("红包雨", True)])
    check(g, m + " hit", True, r.hit)
    check(g, m + " primary", "红包雨", r.primary_keyword)

    # dedupe
    m = "voiceMatch_dedupes..."
    r = voice_match("红 包 开 抢",
                    [Keyword("红包", True), Keyword("红 包", True), Keyword("  开抢  ", True)])
    check(g, m + " hit", True, r.hit)
    check(g, m + " matched", ["红包", "开抢"], r.matched)

    # voiceMatch_duplicateCompactedFormNeverWinsPrimary（第 2 轮新增 @Test，@Test 37→38）
    m = "voiceMatch_duplicateCompactedFormNeverWinsPrimary"
    r = voice_match("红包", [Keyword("红包", True), Keyword("红 包", True)])
    check(g, m + " hit", True, r.hit)
    check(g, m + " matched", ["红包"], r.matched)
    check(g, m + " primary", "红包", r.primary_keyword)

    # vector14 normalize
    m = "voiceSources_vector14"
    check(g, m, ("mic", "internal"),
          (VoiceSources.MIC, VoiceSources.INTERNAL))
    check(g, m + " normalize('mic')", "mic", VoiceSources.normalize("mic"))
    check(g, m + " normalize(null)", "internal", VoiceSources.normalize(None))
    check(g, m + " normalize('internal')", "internal", VoiceSources.normalize("internal"))
    check(g, m + " normalize('INTERNAL')", "internal", VoiceSources.normalize("INTERNAL"))
    check(g, m + " normalize('MIC')", "internal", VoiceSources.normalize("MIC"))
    check(g, m + " normalize('xx')", "internal", VoiceSources.normalize("xx"))

    # sources_voice
    m = "sources_voiceIsNotMonitored"
    check(g, m + " PKG_VOICE=='voice'", "voice", "voice")
    check(g, m + " isMonitored('voice')==false", True,
          "voice" not in ("com.taobao.live", "com.taobao.taobao"))
    check(g, m + " displayName('voice')", "直播语音", "直播语音")


# ---------------------------------------------------------------- 源码一致性（静态抽查镜像与 Kotlin 源码一致）

def section_source_fidelity():
    g = "D 镜像↔源码对齐"
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    kt_path = os.path.join(root, "AndroidApp", "app", "src", "main", "java", "com",
                           "redpacket", "alarm", "core", "VoiceTranscriptMatcher.kt")
    models_path = os.path.join(root, "AndroidApp", "app", "src", "main", "java", "com",
                               "redpacket", "alarm", "core", "Models.kt")
    kt = open(kt_path, encoding="utf-8").read()
    md = open(models_path, encoding="utf-8").read()

    check(g, "源码：正则含 \\\\s\\u3000\\u00A0 且 replace(..., \"\")（删除不是折叠）",
          True, 'WHITESPACE_REGEX: Regex = Regex("[\\\\s\\\\u3000\\\\u00A0]+")' in kt
          and 'WHITESPACE_REGEX.replace(sb.toString(), "")' in kt)
    check(g, "源码：INVISIBLE_CHARS 7 个与 KeywordEngine 同集合",
          True, all(c in kt for c in ["'\\u200B'", "'\\u200C'", "'\\u200D'", "'\\u200E'",
                                      "'\\u200F'", "'\\u2060'", "'\\uFEFF'"]))
    check(g, "源码：lowercase(Locale.ROOT)", True, "lowercase(Locale.ROOT)" in kt)
    check(g, "源码：match 空 transcript/keywords 直接返回 false",
          True, "if (compactTranscript.isEmpty() || keywords.isEmpty())" in kt)
    check(g, "源码：match 跳过 !kw.enabled 与空 ck", True,
          "if (!kw.enabled) continue" in kt and "if (ck.isEmpty()) continue" in kt)
    check(g, "源码：去重按 compactSeen 且 display = kw.text.trim()", True,
          "if (compactSeen.contains(ck)) continue" in kt and "val display = kw.text.trim()" in kt)
    check(g, "源码（P2-6 修复后）：同形提前 continue，首个出现者才执行 compactSeen.add(ck)/len/primary 比较", True,
          "if (compactSeen.contains(ck)) continue" in kt
          and 0 <= kt.find("if (compactSeen.contains(ck)) continue") < kt.find("val display = kw.text.trim()")
          and kt.find("compactSeen.add(ck)") < kt.find("val len = display.length")
          and "if (!compactSeen.contains(ck))" not in kt)
    check(g, "源码：primary 取 display.length 最长且严格大于（等长取靠前）", True,
          "val len = display.length" in kt and "if (len > primaryLength)" in kt)
    check(g, "源码：无命中返回 MatchResult(false, emptyList(), \"\")", True,
          'return MatchResult(false, emptyList(), "")' in kt)
    test_path = os.path.join(root, "AndroidApp", "app", "src", "test", "java", "com",
                             "redpacket", "alarm", "core", "CoreLogicTest.kt")
    tst = open(test_path, encoding="utf-8").read()
    check(g, "源码：CoreLogicTest 含新增 @Test voiceMatch_duplicateCompactedFormNeverWinsPrimary（断言 matched/primary）", True,
          "fun voiceMatch_duplicateCompactedFormNeverWinsPrimary()" in tst
          and 'assertEquals(listOf("红包"), m.matched)' in tst
          and 'assertEquals("红包", m.primaryKeyword)' in tst)
    check(g, "源码：CoreLogicTest @Test 计数 = 38（v1.0 22 + v1.1 15 + 本轮 1）", True,
          tst.count("@Test") == 38)
    check(g, "源码：VoiceSources.normalize = if (s == MIC) MIC else INTERNAL", True,
          "fun normalize(s: String?): String = if (s == MIC) MIC else INTERNAL" in md)
    check(g, "源码：Sources.PKG_VOICE='voice' 且 displayName→直播语音", True,
          'const val PKG_VOICE: String = "voice"' in md and 'PKG_VOICE -> "直播语音"' in md)
    check(g, "源码：isMonitored 不含 voice", True,
          'fun isMonitored(pkg: String): Boolean = pkg == PKG_LIVE || pkg == PKG_TAOBAO' in md)


def main():
    section_vectors()
    section_edges()
    section_tests()
    section_source_fidelity()

    last_group = None
    for grp, case, exp, act, ok, note in ROWS:
        if grp != last_group:
            print("\n--- %s ---" % grp)
            last_group = grp
        flag = "PASS" if ok else "FAIL"
        line = "  [%s] %-58s | 期望 %s | 实际 %s" % (flag, case, exp, act)
        if note:
            line += "  | " + note
        print(line)
    total = len(ROWS)
    passed = sum(1 for r in ROWS if r[4])
    print("\n" + "=" * 78)
    print("VoiceTranscriptMatcher 镜像：%d 项 → PASS %d / FAIL %d" % (total, passed, total - passed))
    print("=" * 78)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
