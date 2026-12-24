package com.redpacket.alarm.ui

import android.app.Activity
import android.app.TimePickerDialog
import android.content.Intent
import android.media.RingtoneManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.style.BackgroundColorSpan
import android.text.style.StyleSpan
import android.graphics.Typeface
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.google.android.material.button.MaterialButton
import com.google.android.material.materialswitch.MaterialSwitch
import com.redpacket.alarm.R
import com.redpacket.alarm.core.AlarmPolicy
import com.redpacket.alarm.core.KeywordEngine
import com.redpacket.alarm.core.QuietHours
import com.redpacket.alarm.data.ConfigRepository
import com.redpacket.alarm.util.L
import java.util.Calendar

/**
 * 高级设置：冷却秒数、夜间静默时段、提醒音选择、关键词测试器。
 */
class AdvancedActivity : AppCompatActivity() {

    private lateinit var repo: ConfigRepository

    private lateinit var etCooldown: EditText
    private lateinit var btnApplyCooldown: MaterialButton
    private lateinit var swQuiet: MaterialSwitch
    private lateinit var btnQuietStart: MaterialButton
    private lateinit var btnQuietEnd: MaterialButton
    private lateinit var btnPickRingtone: MaterialButton
    private lateinit var tvRingtoneName: TextView
    private lateinit var etTester: EditText
    private lateinit var btnRunTest: MaterialButton
    private lateinit var tvTesterResult: TextView

    /** 系统铃声选择器回调。 */
    private val ringtonePicker =
        registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
            try {
                if (result.resultCode == Activity.RESULT_OK) {
                    val uri = extractPickedUri(result.data)
                    repo.save(repo.load().copy(soundUri = uri?.toString()))
                    bindSound()
                }
            } catch (t: Throwable) {
                L.e(TAG, "ringtone result failed", t)
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        try {
            setContentView(R.layout.activity_advanced)
            repo = ConfigRepository.get(this)
            bindViews()
            setupClicks()
            bindCooldown()
            bindQuiet()
            bindSound()
        } catch (t: Throwable) {
            L.e(TAG, "onCreate failed", t)
        }
    }

    private fun bindViews() {
        etCooldown = findViewById(R.id.etCooldown)
        btnApplyCooldown = findViewById(R.id.btnApplyCooldown)
        swQuiet = findViewById(R.id.swQuiet)
        btnQuietStart = findViewById(R.id.btnQuietStart)
        btnQuietEnd = findViewById(R.id.btnQuietEnd)
        btnPickRingtone = findViewById(R.id.btnPickRingtone)
        tvRingtoneName = findViewById(R.id.tvRingtoneName)
        etTester = findViewById(R.id.etTester)
        btnRunTest = findViewById(R.id.btnRunTest)
        tvTesterResult = findViewById(R.id.tvTesterResult)
    }

    private fun setupClicks() {
        btnApplyCooldown.setOnClickListener { applyCooldown() }
        btnPickRingtone.setOnClickListener { pickRingtone() }
        btnRunTest.setOnClickListener {
            runTester(etTester.text?.toString() ?: "")
        }
        btnQuietStart.setOnClickListener { pickQuietTime(true) }
        btnQuietEnd.setOnClickListener { pickQuietTime(false) }
        swQuiet.setOnCheckedChangeListener { _, checked ->
            try {
                repo.save(repo.load().copy(quietEnabled = checked))
            } catch (t: Throwable) {
                L.e(TAG, "save quietEnabled failed", t)
            }
        }
    }

    // ---------------- 冷却秒数 ----------------

    /** 把当前冷却秒数填进输入框。 */
    private fun bindCooldown() {
        try {
            val cfg = repo.load()
            etCooldown.setText(cfg.cooldownSeconds.toString())
        } catch (t: Throwable) {
            L.e(TAG, "bindCooldown failed", t)
        }
    }

    /** 读取输入并 clamp 到 5~120 后保存。 */
    private fun applyCooldown() {
        try {
            val raw = etCooldown.text?.toString()?.trim() ?: ""
            val parsed = raw.toIntOrNull()
            if (parsed == null) {
                toast(getString(R.string.adv_cooldown_clamped))
                bindCooldown()
                return
            }
            val clamped = parsed.coerceIn(
                ConfigRepository.MIN_COOLDOWN,
                ConfigRepository.MAX_COOLDOWN
            )
            repo.save(repo.load().copy(cooldownSeconds = clamped))
            etCooldown.setText(clamped.toString())
            if (clamped != parsed) {
                toast(getString(R.string.adv_cooldown_clamped))
            } else {
                toast(getString(R.string.adv_saved))
            }
        } catch (t: Throwable) {
            L.e(TAG, "applyCooldown failed", t)
        }
    }

    // ---------------- 静默时段 ----------------

    /** 刷新静默开关与起止时间按钮文案。 */
    private fun bindQuiet() {
        try {
            val cfg = repo.load()
            swQuiet.setOnCheckedChangeListener(null)
            swQuiet.isChecked = cfg.quietEnabled
            swQuiet.setOnCheckedChangeListener { _, checked ->
                try {
                    repo.save(repo.load().copy(quietEnabled = checked))
                } catch (t: Throwable) {
                    L.e(TAG, "save quietEnabled failed", t)
                }
            }
            btnQuietStart.text = getString(
                R.string.adv_quiet_start_fmt,
                QuietHours.formatMinute(cfg.quietStart)
            )
            btnQuietEnd.text = getString(
                R.string.adv_quiet_end_fmt,
                QuietHours.formatMinute(cfg.quietEnd)
            )
        } catch (t: Throwable) {
            L.e(TAG, "bindQuiet failed", t)
        }
    }

    /** 弹出时间选择器设置静默起点 / 终点。 */
    private fun pickQuietTime(isStart: Boolean) {
        try {
            val cfg = repo.load()
            val current = if (isStart) cfg.quietStart else cfg.quietEnd
            val dialog = TimePickerDialog(
                this,
                { _, hour, minute ->
                    try {
                        val value = QuietHours.minuteOfDay(hour, minute)
                        val latest = repo.load()
                        val next = if (isStart) {
                            latest.copy(quietStart = value)
                        } else {
                            latest.copy(quietEnd = value)
                        }
                        repo.save(next)
                        bindQuiet()
                    } catch (t: Throwable) {
                        L.e(TAG, "save quiet time failed", t)
                    }
                },
                current / 60,
                current % 60,
                true
            )
            dialog.show()
        } catch (t: Throwable) {
            L.e(TAG, "pickQuietTime failed", t)
        }
    }

    // ---------------- 提醒音 ----------------

    /** 刷新当前提醒音文案。 */
    private fun bindSound() {
        try {
            val cfg = repo.load()
            val uri = cfg.soundUri
            val name = if (uri.isNullOrBlank()) {
                getString(R.string.adv_ringtone_default)
            } else {
                uri
            }
            tvRingtoneName.text = getString(R.string.adv_ringtone_current_fmt, name)
        } catch (t: Throwable) {
            L.e(TAG, "bindSound failed", t)
        }
    }

    /** 打开系统铃声选择器（只选通知音）。 */
    private fun pickRingtone() {
        try {
            val cfg = repo.load()
            val intent = Intent(RingtoneManager.ACTION_RINGTONE_PICKER)
            intent.putExtra(RingtoneManager.EXTRA_RINGTONE_TYPE, RingtoneManager.TYPE_NOTIFICATION)
            intent.putExtra(RingtoneManager.EXTRA_RINGTONE_TITLE, getString(R.string.adv_btn_pick_ringtone))
            intent.putExtra(RingtoneManager.EXTRA_RINGTONE_SHOW_DEFAULT, true)
            intent.putExtra(RingtoneManager.EXTRA_RINGTONE_SHOW_SILENT, false)
            val existing = cfg.soundUri
            if (!existing.isNullOrBlank()) {
                try {
                    intent.putExtra(RingtoneManager.EXTRA_RINGTONE_EXISTING_URI, Uri.parse(existing))
                } catch (t: Throwable) {
                    L.e(TAG, "parse existing uri failed", t)
                }
            }
            ringtonePicker.launch(intent)
        } catch (t: Throwable) {
            L.e(TAG, "pickRingtone failed", t)
            toast(getString(R.string.toast_no_ringtone_picker))
        }
    }

    /** 从铃声选择器返回结果里取出选中的 URI（兼容 API 33 前后两种取法）。 */
    private fun extractPickedUri(data: Intent?): Uri? {
        if (data == null) return null
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                data.getParcelableExtra(RingtoneManager.EXTRA_RINGTONE_PICKED_URI, Uri::class.java)
            } else {
                @Suppress("DEPRECATION")
                val picked: Uri? = data.getParcelableExtra(RingtoneManager.EXTRA_RINGTONE_PICKED_URI)
                picked
            }
        } catch (t: Throwable) {
            L.e(TAG, "extractPickedUri failed", t)
            null
        }
    }

    // ---------------- 关键词测试器 ----------------

    /** 用当前关键词列表测试一段文本，命中词高亮 + 显示会触发的提醒。 */
    private fun runTester(input: String) {
        try {
            val text = input.trim()
            if (text.isEmpty()) {
                tvTesterResult.text = getString(R.string.adv_tester_empty_input)
                return
            }
            val cfg = repo.load()
            val result = KeywordEngine.matchText(cfg.keywords, text)
            if (!result.hit) {
                tvTesterResult.text = getString(R.string.adv_tester_no_hit)
                return
            }

            val plan = AlarmPolicy.decide(cfg, true, nowMinuteOfDay())
            val actions = ArrayList<String>(3)
            if (plan.sound) actions.add(getString(R.string.main_action_sound))
            if (plan.vibrate) actions.add(getString(R.string.main_action_vibrate))
            if (plan.headsUp) actions.add(getString(R.string.main_action_heads_up))

            val planText = when {
                plan.reason == AlarmPolicy.REASON_QUIET_HOURS -> getString(R.string.adv_tester_quiet)
                plan.reason == AlarmPolicy.REASON_MASTER_OFF -> getString(R.string.adv_tester_no_action)
                actions.isEmpty() -> getString(R.string.adv_tester_no_action)
                else -> getString(R.string.adv_tester_plan_fmt, actions.joinToString(" + "))
            }

            val sb = SpannableStringBuilder()
            sb.append(highlight(text, result.matched))
            sb.append("\n\n")
            sb.append(
                getString(
                    R.string.adv_tester_hit_fmt,
                    result.matched.size,
                    result.matched.joinToString("、")
                )
            )
            sb.append("\n")
            sb.append(getString(R.string.adv_tester_primary_fmt, result.primaryKeyword))
            sb.append("\n")
            sb.append(planText)
            tvTesterResult.text = sb
        } catch (t: Throwable) {
            L.e(TAG, "runTester failed", t)
        }
    }

    /** 把命中的关键词在原文里高亮（不区分大小写，逐个查找）。 */
    private fun highlight(source: String, keywords: List<String>): CharSequence {
        val sb = SpannableStringBuilder(source)
        val bg = ContextCompat.getColor(this, R.color.highlight_bg)
        try {
            for (kw in keywords) {
                if (kw.isBlank()) continue
                var from = 0
                while (from <= source.length) {
                    val index = source.indexOf(kw, from, ignoreCase = true)
                    if (index < 0) break
                    val end = index + kw.length
                    sb.setSpan(
                        BackgroundColorSpan(bg),
                        index,
                        end,
                        Spanned.SPAN_EXCLUSIVE_EXCLUSIVE
                    )
                    sb.setSpan(
                        StyleSpan(Typeface.BOLD),
                        index,
                        end,
                        Spanned.SPAN_EXCLUSIVE_EXCLUSIVE
                    )
                    from = if (end > index) end else index + 1
                }
            }
        } catch (t: Throwable) {
            L.e(TAG, "highlight failed", t)
        }
        return sb
    }

    private fun nowMinuteOfDay(): Int {
        val cal = Calendar.getInstance()
        return QuietHours.minuteOfDay(
            cal.get(Calendar.HOUR_OF_DAY),
            cal.get(Calendar.MINUTE)
        )
    }

    private fun toast(msg: String) {
        try {
            Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()
        } catch (t: Throwable) {
            L.e(TAG, "toast failed", t)
        }
    }

    companion object {
        private const val TAG: String = "Advanced"
    }
}
