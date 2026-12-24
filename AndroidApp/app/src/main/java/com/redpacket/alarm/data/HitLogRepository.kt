package com.redpacket.alarm.data

import android.content.Context
import android.content.SharedPreferences
import com.redpacket.alarm.core.HitRecord
import com.redpacket.alarm.util.L
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 命中记录仓库（单例）：`hits_json` 里保存最近 50 条，新 → 旧，FIFO 淘汰。
 * 另维护「今日命中次数」（跨天自动归零）。
 */
class HitLogRepository private constructor(context: Context) {

    private val prefs: SharedPreferences =
        context.getSharedPreferences(PKeys.FILE, Context.MODE_PRIVATE)

    /** 读取全部记录（新 → 旧）。JSON 损坏时返回空列表，不崩。 */
    @Synchronized
    fun list(): List<HitRecord> {
        val out = ArrayList<HitRecord>()
        try {
            val raw = prefs.getString(PKeys.HITS, null)
            if (raw.isNullOrBlank()) return emptyList()
            val arr = JSONArray(raw)
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                out.add(fromJson(o))
            }
        } catch (t: Throwable) {
            L.e(TAG, "list failed", t)
            return emptyList()
        }
        return out
    }

    /** 追加一条记录到头部，超过 50 条时淘汰最旧的一条。 */
    @Synchronized
    fun append(r: HitRecord) {
        try {
            val all = ArrayList(list())
            all.add(0, r)
            while (all.size > MAX_ITEMS) {
                all.removeAt(all.size - 1)
            }
            val arr = JSONArray()
            for (item in all) {
                arr.put(toJson(item))
            }
            prefs.edit().putString(PKeys.HITS, arr.toString()).apply()
        } catch (t: Throwable) {
            L.e(TAG, "append failed", t)
        }
    }

    /** 清空全部记录。 */
    @Synchronized
    fun clear() {
        try {
            prefs.edit().putString(PKeys.HITS, "[]").apply()
        } catch (t: Throwable) {
            L.e(TAG, "clear failed", t)
        }
    }

    /** 今日命中次数 +1，并返回累加后的值（日期变化即从 1 开始）。 */
    @Synchronized
    fun incrementTodayCount(): Int {
        return try {
            val today = todayKey()
            val storedDate = prefs.getString(PKeys.TODAY_DATE, "") ?: ""
            var count = if (storedDate == today) prefs.getInt(PKeys.TODAY_COUNT, 0) else 0
            count += 1
            prefs.edit()
                .putString(PKeys.TODAY_DATE, today)
                .putInt(PKeys.TODAY_COUNT, count)
                .apply()
            count
        } catch (t: Throwable) {
            L.e(TAG, "incrementTodayCount failed", t)
            0
        }
    }

    /** 读取今日命中次数（跨天自动视为 0）。 */
    @Synchronized
    fun todayCount(): Int {
        return try {
            val storedDate = prefs.getString(PKeys.TODAY_DATE, "") ?: ""
            if (storedDate == todayKey()) prefs.getInt(PKeys.TODAY_COUNT, 0) else 0
        } catch (t: Throwable) {
            L.e(TAG, "todayCount failed", t)
            0
        }
    }

    // ---------------- JSON 转换 ----------------

    private fun toJson(r: HitRecord): JSONObject {
        val o = JSONObject()
        try {
            o.put("id", r.id)
            o.put("time", r.time)
            o.put("pkg", r.sourcePackage)
            o.put("title", r.title)
            o.put("text", r.text)
            o.put("keyword", r.keyword)
            val arr = JSONArray()
            for (a in r.actions) {
                arr.put(a)
            }
            o.put("actions", arr)
        } catch (t: Throwable) {
            L.e(TAG, "toJson failed", t)
        }
        return o
    }

    private fun fromJson(o: JSONObject): HitRecord {
        val actions = ArrayList<String>()
        try {
            val arr = o.optJSONArray("actions")
            if (arr != null) {
                for (i in 0 until arr.length()) {
                    val s = arr.optString(i, "")
                    if (s.isNotBlank()) actions.add(s)
                }
            }
        } catch (t: Throwable) {
            L.e(TAG, "fromJson actions failed", t)
        }
        return HitRecord(
            id = o.optString("id", ""),
            time = o.optLong("time", 0L),
            sourcePackage = o.optString("pkg", ""),
            title = o.optString("title", ""),
            text = o.optString("text", ""),
            keyword = o.optString("keyword", ""),
            actions = actions
        )
    }

    private fun todayKey(): String =
        SimpleDateFormat(DATE_PATTERN, Locale.ROOT).format(Date())

    companion object {
        /** 记录上限。 */
        const val MAX_ITEMS: Int = 50

        private const val TAG: String = "HitRepo"
        private const val DATE_PATTERN: String = "yyyy-MM-dd"

        @Volatile
        private var instance: HitLogRepository? = null

        /** 取单例。 */
        fun get(ctx: Context): HitLogRepository {
            val app = ctx.applicationContext ?: ctx
            instance?.let { return it }
            return synchronized(this) {
                instance ?: HitLogRepository(app).also { instance = it }
            }
        }
    }
}
