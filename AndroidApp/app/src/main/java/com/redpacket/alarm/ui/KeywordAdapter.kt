package com.redpacket.alarm.ui

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.button.MaterialButton
import com.google.android.material.materialswitch.MaterialSwitch
import com.redpacket.alarm.R
import com.redpacket.alarm.core.Keyword

/**
 * 关键词列表适配器。
 *
 * @param onToggle 启用开关变化（回调外部做持久化，避免 bind 期间回流）
 * @param onDelete 删除按钮点击
 */
class KeywordAdapter(
    private val onToggle: (Keyword, Boolean) -> Unit = { _, _ -> },
    private val onDelete: (Keyword) -> Unit = {}
) : RecyclerView.Adapter<KeywordAdapter.KeywordViewHolder>() {

    private val items: MutableList<Keyword> = ArrayList()

    /** 整体替换数据。 */
    fun submit(list: List<Keyword>) {
        items.clear()
        items.addAll(list)
        notifyDataSetChanged()
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): KeywordViewHolder {
        val view = LayoutInflater.from(parent.context)
            .inflate(R.layout.item_keyword, parent, false)
        return KeywordViewHolder(view)
    }

    override fun onBindViewHolder(holder: KeywordViewHolder, position: Int) {
        holder.bind(items[position])
    }

    override fun getItemCount(): Int = items.size

    /** 单条关键词的 ViewHolder。 */
    inner class KeywordViewHolder(itemView: View) : RecyclerView.ViewHolder(itemView) {

        private val tvKeywordText: TextView = itemView.findViewById(R.id.tvKeywordText)
        private val swKeywordEnabled: MaterialSwitch = itemView.findViewById(R.id.swKeywordEnabled)
        private val btnDeleteKeyword: MaterialButton = itemView.findViewById(R.id.btnDeleteKeyword)

        fun bind(keyword: Keyword) {
            tvKeywordText.text = keyword.text
            // 先摘掉监听器再设值，避免绑定期间误触发 onToggle
            swKeywordEnabled.setOnCheckedChangeListener(null)
            swKeywordEnabled.isChecked = keyword.enabled
            swKeywordEnabled.setOnCheckedChangeListener { _, checked ->
                onToggle(keyword, checked)
            }
            btnDeleteKeyword.setOnClickListener { onDelete(keyword) }
        }
    }
}
