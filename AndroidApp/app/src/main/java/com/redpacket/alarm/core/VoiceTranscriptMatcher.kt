package com.redpacket.alarm.core

import java.util.Locale

/**
 * 语音识别文本的压缩与关键词匹配。
 *
 * 纯 Kotlin 逻辑（**禁止 import 任何 android.* **），只依赖 JDK。
 *
 * 为什么要「压缩」：Vosk 中文小模型的输出词与词之间带空格（如「抢 红 包」），
 * 而用户配置的关键词是不带空格的（「抢红包」）。因此匹配前把文本里**所有**空白
 * （半角/全角/不换行空格）与不可见字符（零宽等）直接删除，再做 `contains`。
 *
 * 与通知链路的 [KeywordEngine] 的差别：KeywordEngine 把空白「折叠成一个空格」，
 * 本类把空白「全部删除」——因为 ASR 的词间空格是识别产物，不是语义分隔。
 */
object VoiceTranscriptMatcher {

    /** 零宽字符 / 不可见字符（与 [KeywordEngine] 同一集合），压缩时直接丢弃。 */
    private val INVISIBLE_CHARS: CharArray = charArrayOf(
        '\u200B', '\u200C', '\u200D', '\u200E', '\u200F',
        '\u2060', '\uFEFF'
    )

    /** 空白：半角空白 + 全角空格（\u3000）+ 不换行空格（\u00A0）。 */
    private val WHITESPACE_REGEX: Regex = Regex("[\\s\\u3000\\u00A0]+")

    /**
     * 压缩文本：丢弃不可见字符 → **删除全部空白**（不是折叠成空格）→ 转小写。
     *
     * @param s 原始文本，可为 null
     * @return 压缩后的文本；null / 全空白 / 全不可见字符均返回 `""`
     */
    fun compact(s: String?): String {
        if (s == null) return ""
        val sb = StringBuilder(s.length)
        for (ch in s) {
            if (INVISIBLE_CHARS.contains(ch)) continue
            sb.append(ch)
        }
        val noSpace = WHITESPACE_REGEX.replace(sb.toString(), "")
        return noSpace.lowercase(Locale.ROOT)
    }

    /**
     * 用一段识别文本匹配关键词列表（只匹配 `enabled` 的词）。
     *
     * 语义：
     * · 关键词与文本都先 [compact]；压缩后为空的关键词直接跳过；
     * · 命中 = 压缩文本非空且 `contains(压缩关键词)`；
     * · [MatchResult.matched] 按关键词列表顺序、按压缩形式去重，展示原文 `kw.text.trim()`；
     * · [MatchResult.primaryKeyword] = 命中词中 `kw.text.trim()` 最长者，等长取列表靠前者；
     * · 无命中 → `MatchResult(false, emptyList(), "")`。
     */
    fun match(transcript: String?, keywords: List<Keyword>): MatchResult {
        val compactTranscript = compact(transcript)
        if (compactTranscript.isEmpty() || keywords.isEmpty()) {
            return MatchResult(false, emptyList(), "")
        }
        val matched = ArrayList<String>()
        val compactSeen = ArrayList<String>()
        var primary = ""
        var primaryLength = 0

        for (kw in keywords) {
            if (!kw.enabled) continue
            val ck = compact(kw.text)
            if (ck.isEmpty()) continue
            if (!compactTranscript.contains(ck)) continue
            // 同一压缩形式只认列表里首次出现的那个词：避免 primary 落到未在 matched 里展示的变体
            //（如 [红包, 红 包] 时 primary 变成带空格的「红 包」，导致冷却 key 分裂）
            if (compactSeen.contains(ck)) continue

            val display = kw.text.trim()
            compactSeen.add(ck)
            matched.add(display)
            val len = display.length
            if (len > primaryLength) {
                primaryLength = len
                primary = display
            }
        }

        if (matched.isEmpty()) {
            return MatchResult(false, emptyList(), "")
        }
        return MatchResult(true, matched, primary)
    }
}
