package com.redpacket.alarm.core

import java.util.Locale

/**
 * 关键词引擎：规范化、匹配、增删校验。
 *
 * 纯 Kotlin，无 Android 依赖。匹配语义：
 * 1. 关键词与「通知标题 / 正文」分别 [normalize] 后做 `contains`；
 * 2. 忽略大小写与首尾空格（规范化后比较）；
 * 3. [MatchResult.primaryKeyword] = 命中的关键词中原始长度最长者（等长取靠前者）。
 */
object KeywordEngine {

    /** 关键词长度上限（normalize 之后）。 */
    const val MAX_KEYWORD_LENGTH: Int = 20

    /** 零宽字符 / 不可见字符，规范化时直接丢弃。 */
    private val INVISIBLE_CHARS: CharArray = charArrayOf(
        '\u200B', '\u200C', '\u200D', '\u200E', '\u200F',
        '\u2060', '\uFEFF'
    )

    /** 空白折叠：半角空白 + 全角空格（\u3000）+ 不换行空格（\u00A0）统一折成一个半角空格。 */
    private val WHITESPACE_REGEX: Regex = Regex("[\\s\\u3000\\u00A0]+")

    /** 默认 10 个关键词。 */
    fun defaultKeywords(): List<Keyword> = listOf(
        Keyword("红包", true),
        Keyword("开抢", true),
        Keyword("抢红包", true),
        Keyword("预约", true),
        Keyword("红包雨", true),
        Keyword("口令红包", true),
        Keyword("倒计时", true),
        Keyword("到账", true),
        Keyword("开奖", true),
        Keyword("福袋", true)
    )

    /**
     * 文本规范化：去零宽字符 → 连续空白折叠为单空格 → 去首尾空格 → 转小写。
     * 入参为 null 时返回空串。
     */
    fun normalize(s: String?): String {
        if (s == null) return ""
        val sb = StringBuilder(s.length)
        for (ch in s) {
            if (INVISIBLE_CHARS.contains(ch)) continue
            sb.append(ch)
        }
        val collapsed = WHITESPACE_REGEX.replace(sb.toString(), " ")
        return collapsed.trim().lowercase(Locale.ROOT)
    }

    /**
     * 校验能否新增关键词。
     *
     * @return null 表示可新增；否则返回 [AddError]（BLANK / TOO_LONG / DUPLICATE）
     */
    fun validateAdd(list: List<Keyword>, input: String?): AddError? {
        val n = normalize(input)
        if (n.isBlank()) return AddError.BLANK
        if (n.length > MAX_KEYWORD_LENGTH) return AddError.TOO_LONG
        val duplicated = list.any { normalize(it.text) == n }
        if (duplicated) return AddError.DUPLICATE
        return null
    }

    /** 新增关键词（插入列表顶部并启用）。校验不通过时原样返回。 */
    fun addKeyword(list: List<Keyword>, input: String?): List<Keyword> {
        if (validateAdd(list, input) != null) return list
        val n = normalize(input)
        return listOf(Keyword(n, true)) + list
    }

    /** 删除关键词（按规范化文本比较）。 */
    fun removeKeyword(list: List<Keyword>, text: String?): List<Keyword> {
        val n = normalize(text)
        if (n.isEmpty()) return list
        return list.filter { normalize(it.text) != n }
    }

    /** 启用 / 停用关键词（按规范化文本比较）。 */
    fun toggleKeyword(list: List<Keyword>, text: String?, enabled: Boolean): List<Keyword> {
        val n = normalize(text)
        if (n.isEmpty()) return list
        return list.map {
            if (normalize(it.text) == n) it.copy(enabled = enabled) else it
        }
    }

    /**
     * 用「标题 + 正文」匹配关键词列表（只匹配 enabled 的词）。
     *
     * @param keywords 关键词列表
     * @param title 通知标题，可为 null
     * @param text 通知正文，可为 null
     */
    fun match(keywords: List<Keyword>, title: String?, text: String?): MatchResult {
        val t = normalize(title)
        val b = normalize(text)
        val matched = ArrayList<String>()
        var primary = ""
        var primaryLength = 0

        for (kw in keywords) {
            if (!kw.enabled) continue
            val nk = normalize(kw.text)
            if (nk.isEmpty()) continue
            val hit = (t.isNotEmpty() && t.contains(nk)) || (b.isNotEmpty() && b.contains(nk))
            if (!hit) continue

            val display = kw.text.trim()
            val already = matched.any { normalize(it) == nk }
            if (!already) matched.add(display)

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

    /** 关键词测试器：把一段文本当作正文做匹配。 */
    fun matchText(keywords: List<Keyword>, input: String?): MatchResult = match(keywords, null, input)
}

/** 新增关键词时的校验失败原因。 */
enum class AddError {
    /** 空关键词 */
    BLANK,

    /** 超长（> 20 字符） */
    TOO_LONG,

    /** 已存在（忽略大小写与首尾空格） */
    DUPLICATE
}
