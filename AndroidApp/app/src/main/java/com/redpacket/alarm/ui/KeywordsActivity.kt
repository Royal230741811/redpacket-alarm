package com.redpacket.alarm.ui

import android.os.Bundle
import android.view.View
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.button.MaterialButton
import com.google.android.material.snackbar.Snackbar
import com.redpacket.alarm.R
import com.redpacket.alarm.core.AddError
import com.redpacket.alarm.core.Keyword
import com.redpacket.alarm.core.KeywordEngine
import com.redpacket.alarm.data.ConfigRepository
import com.redpacket.alarm.util.L

/**
 * 关键词管理：增 / 删（可撤销）/ 启用停用 / 恢复默认。
 * 所有改动都写回 ConfigRepository.saveKeywords，服务端每条通知 load() 一次，立即生效。
 */
class KeywordsActivity : AppCompatActivity() {

    private lateinit var repo: ConfigRepository
    private lateinit var adapter: KeywordAdapter

    private lateinit var etKeyword: EditText
    private lateinit var btnAddKeyword: MaterialButton
    private lateinit var btnRestoreDefaults: MaterialButton
    private lateinit var rvKeywords: RecyclerView
    private lateinit var tvKwEmpty: TextView

    private var keywords: List<Keyword> = emptyList()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        try {
            setContentView(R.layout.activity_keywords)
            repo = ConfigRepository.get(this)
            bindViews()
            adapter = KeywordAdapter(
                onToggle = { keyword, checked -> onToggle(keyword.text, checked) },
                onDelete = { keyword -> deleteWithUndo(keyword) }
            )
            rvKeywords.layoutManager = LinearLayoutManager(this)
            rvKeywords.adapter = adapter
            btnAddKeyword.setOnClickListener { onAdd() }
            btnRestoreDefaults.setOnClickListener { onRestoreDefaults() }
            refreshFromRepo()
        } catch (t: Throwable) {
            L.e(TAG, "onCreate failed", t)
        }
    }

    override fun onResume() {
        super.onResume()
        try {
            refreshFromRepo()
        } catch (t: Throwable) {
            L.e(TAG, "onResume failed", t)
        }
    }

    private fun bindViews() {
        etKeyword = findViewById(R.id.etKeyword)
        btnAddKeyword = findViewById(R.id.btnAddKeyword)
        btnRestoreDefaults = findViewById(R.id.btnRestoreDefaults)
        rvKeywords = findViewById(R.id.rvKeywords)
        tvKwEmpty = findViewById(R.id.tvKwEmpty)
    }

    private fun refreshFromRepo() {
        keywords = repo.load().keywords
        renderList()
    }

    /** 渲染列表 + 空态。 */
    private fun renderList() {
        adapter.submit(keywords)
        tvKwEmpty.visibility = if (keywords.isEmpty()) View.VISIBLE else View.GONE
    }

    /** 持久化并刷新。 */
    private fun persist(list: List<Keyword>) {
        keywords = list
        repo.saveKeywords(list)
        renderList()
    }

    /** 添加关键词：空白 / 超长 / 重复都会被拦下。 */
    private fun onAdd() {
        try {
            val input = etKeyword.text?.toString() ?: ""
            val error = KeywordEngine.validateAdd(keywords, input)
            if (error != null) {
                val msgRes = when (error) {
                    AddError.BLANK -> R.string.kw_error_blank
                    AddError.TOO_LONG -> R.string.kw_error_too_long
                    AddError.DUPLICATE -> R.string.kw_error_duplicate
                }
                toast(getString(msgRes))
                return
            }
            persist(KeywordEngine.addKeyword(keywords, input))
            etKeyword.setText("")
            toast(getString(R.string.kw_added, KeywordEngine.normalize(input)))
        } catch (t: Throwable) {
            L.e(TAG, "onAdd failed", t)
        }
    }

    /** 切换启用状态。 */
    private fun onToggle(text: String, checked: Boolean) {
        try {
            persist(KeywordEngine.toggleKeyword(keywords, text, checked))
        } catch (t: Throwable) {
            L.e(TAG, "onToggle failed", t)
        }
    }

    /** 删除并可撤销（撤销即恢复删除前的整份列表）。 */
    private fun deleteWithUndo(keyword: Keyword) {
        try {
            val before = keywords
            persist(KeywordEngine.removeKeyword(keywords, keyword.text))
            Snackbar.make(findViewById(android.R.id.content), getString(R.string.kw_deleted, keyword.text), Snackbar.LENGTH_LONG)
                .setAction(R.string.kw_undo) {
                    try {
                        persist(before)
                    } catch (t: Throwable) {
                        L.e(TAG, "undo failed", t)
                    }
                }
                .show()
        } catch (t: Throwable) {
            L.e(TAG, "deleteWithUndo failed", t)
        }
    }

    /** 恢复默认 10 个词（二次确认）。 */
    private fun onRestoreDefaults() {
        try {
            AlertDialog.Builder(this)
                .setTitle(R.string.kw_restore_title)
                .setMessage(R.string.kw_restore_msg)
                .setNegativeButton(R.string.main_dialog_cancel, null)
                .setPositiveButton(R.string.main_dialog_ok) { _, _ ->
                    try {
                        persist(KeywordEngine.defaultKeywords())
                    } catch (t: Throwable) {
                        L.e(TAG, "restore defaults failed", t)
                    }
                }
                .show()
        } catch (t: Throwable) {
            L.e(TAG, "onRestoreDefaults failed", t)
        }
    }

    private fun toast(msg: String) {
        try {
            Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()
        } catch (t: Throwable) {
            L.e(TAG, "toast failed", t)
        }
    }

    companion object {
        private const val TAG: String = "Keywords"
    }
}
