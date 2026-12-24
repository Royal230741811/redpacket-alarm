package com.redpacket.alarm.ui

import android.content.Context
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import com.redpacket.alarm.R
import com.redpacket.alarm.core.ActionTokens
import com.redpacket.alarm.core.HitRecord
import com.redpacket.alarm.core.Sources
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 命中记录列表适配器（普通 RecyclerView.Adapter，数据量 ≤ 50 条，整表刷新足够）。
 */
class HitAdapter(
    private val onItemClick: (HitRecord) -> Unit = {}
) : RecyclerView.Adapter<HitAdapter.HitViewHolder>() {

    private val items: MutableList<HitRecord> = ArrayList()

    /** 整体替换数据。 */
    fun submit(list: List<HitRecord>) {
        items.clear()
        items.addAll(list)
        notifyDataSetChanged()
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): HitViewHolder {
        val view = LayoutInflater.from(parent.context)
            .inflate(R.layout.item_hit, parent, false)
        return HitViewHolder(view)
    }

    override fun onBindViewHolder(holder: HitViewHolder, position: Int) {
        holder.bind(items[position])
    }

    override fun getItemCount(): Int = items.size

    /** 单条记录的 ViewHolder。 */
    inner class HitViewHolder(itemView: View) : RecyclerView.ViewHolder(itemView) {

        private val tvHitTime: TextView = itemView.findViewById(R.id.tvHitTime)
        private val tvHitSource: TextView = itemView.findViewById(R.id.tvHitSource)
        private val tvHitKeyword: TextView = itemView.findViewById(R.id.tvHitKeyword)
        private val tvHitTitle: TextView = itemView.findViewById(R.id.tvHitTitle)
        private val tvHitBody: TextView = itemView.findViewById(R.id.tvHitBody)
        private val tvHitActions: TextView = itemView.findViewById(R.id.tvHitActions)

        fun bind(record: HitRecord) {
            val ctx: Context = itemView.context
            tvHitTime.text = timeText(record.time)
            tvHitSource.text = Sources.displayName(record.sourcePackage)
            tvHitKeyword.text = ctx.getString(R.string.main_hit_keyword_fmt, record.keyword)
            tvHitTitle.text = if (record.title.isBlank()) {
                ctx.getString(R.string.main_hit_no_title)
            } else {
                record.title
            }
            if (record.text.isBlank()) {
                tvHitBody.visibility = View.GONE
            } else {
                tvHitBody.visibility = View.VISIBLE
                tvHitBody.text = record.text
            }
            tvHitActions.text = actionsText(ctx, record.actions)
            itemView.setOnClickListener { onItemClick(record) }
        }
    }

    private fun timeText(time: Long): String {
        return try {
            val safe = if (time > 0L) time else System.currentTimeMillis()
            SimpleDateFormat(TIME_PATTERN, Locale.getDefault()).format(Date(safe))
        } catch (t: Throwable) {
            ""
        }
    }

    /** 动作 token → 中文短语拼接。 */
    private fun actionsText(ctx: Context, tokens: List<String>): String {
        if (tokens.isEmpty()) return ctx.getString(R.string.main_action_none)
        val parts = ArrayList<String>(tokens.size)
        for (token in tokens) {
            when (token) {
                ActionTokens.SOUND -> parts.add(ctx.getString(R.string.main_action_sound))
                ActionTokens.VIBRATE -> parts.add(ctx.getString(R.string.main_action_vibrate))
                ActionTokens.HEADS_UP -> parts.add(ctx.getString(R.string.main_action_heads_up))
                else -> {
                    // 未知 token 直接忽略，兼容未来新增动作
                }
            }
        }
        if (parts.isEmpty()) return ctx.getString(R.string.main_action_none)
        return parts.joinToString(" · ")
    }

    companion object {
        private const val TIME_PATTERN: String = "MM-dd HH:mm:ss"
    }
}
