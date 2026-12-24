package com.redpacket.alarm.ui

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.widget.RadioButton
import android.widget.RadioGroup
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.button.MaterialButton
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.materialswitch.MaterialSwitch
import com.redpacket.alarm.R
import com.redpacket.alarm.core.HitRecord
import com.redpacket.alarm.core.Sources
import com.redpacket.alarm.core.VoiceSources
import com.redpacket.alarm.data.ConfigRepository
import com.redpacket.alarm.data.HitLogRepository
import com.redpacket.alarm.service.RedPacketListenerService
import com.redpacket.alarm.service.VoiceMonitorService
import com.redpacket.alarm.util.L
import com.redpacket.alarm.voice.VoiceModelStore
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 首页：状态卡 + 全部开关 + 直播语音提醒卡 + 命中记录列表。
 * 所有开关改动立即持久化（无「保存」按钮）。
 * 语音服务的运行状态由 [VoiceMonitorService] 的静态字段只读提供，本 Activity 绝不直接写。
 */
class MainActivity : AppCompatActivity() {

    private lateinit var repo: ConfigRepository
    private lateinit var hitRepo: HitLogRepository
    private lateinit var hitAdapter: HitAdapter
    private val handler: Handler = Handler(Looper.getMainLooper())

    private lateinit var tvAccessState: TextView
    private lateinit var tvServiceState: TextView
    private lateinit var tvLastNotify: TextView
    private lateinit var tvTodayCount: TextView
    private lateinit var tvStatusTip: TextView
    private lateinit var btnOpenAccess: MaterialButton
    private lateinit var swMaster: MaterialSwitch
    private lateinit var swSound: MaterialSwitch
    private lateinit var swVibrate: MaterialSwitch
    private lateinit var swHeadsUp: MaterialSwitch
    private lateinit var swSrcLive: MaterialSwitch
    private lateinit var swSrcTaobao: MaterialSwitch
    private lateinit var rgVoiceSource: RadioGroup
    private lateinit var rbVoiceInternal: RadioButton
    private lateinit var rbVoiceMic: RadioButton
    private lateinit var tvVoiceState: TextView
    private lateinit var btnVoiceToggle: MaterialButton
    private lateinit var tvVoiceTip: TextView
    private lateinit var tvKeywordSummary: TextView
    private lateinit var btnManageKeywords: MaterialButton
    private lateinit var btnAdvanced: MaterialButton
    private lateinit var btnClearHits: MaterialButton
    private lateinit var btnAbout: MaterialButton
    private lateinit var rvHits: RecyclerView
    private lateinit var tvEmptyHits: TextView

    /** 本次 onCreate 是否来自状态恢复（旋转/进程重建）：语音引导不重复弹。 */
    private var restoredFromState: Boolean = false

    /** Android 13+ 通知权限申请（不申请也不影响监听，只是收不到提醒通知）。 */
    private val postNotificationsLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            L.d(TAG, "POST_NOTIFICATIONS granted=$granted")
        }

    /** 麦克风权限申请（语音提醒：麦克风模式必须；内部音频模式也需要它）。 */
    private val recordAudioLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            try {
                if (granted) {
                    continueStartVoice()
                } else {
                    toast(getString(R.string.toast_voice_audio_denied))
                    refreshVoiceCard()
                }
            } catch (t: Throwable) {
                L.e(TAG, "recordAudioLauncher callback failed", t)
            }
        }

    /** 录屏 / 音频捕获授权（内部音频模式；Android 14+ 每次开始都要重新申请）。 */
    private val projectionLauncher =
        registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
            try {
                val data = result.data
                if (result.resultCode == Activity.RESULT_OK && data != null) {
                    VoiceMonitorService.startInternal(this, result.resultCode, data)
                    refreshVoiceCard()
                } else {
                    toast(getString(R.string.toast_voice_projection_denied))
                    refreshVoiceCard()
                }
            } catch (t: Throwable) {
                L.e(TAG, "projectionLauncher callback failed", t)
            }
        }

    /** 语音服务状态轮询（每 800ms 只读刷新语音卡）。 */
    private val voicePollRunnable: Runnable = object : Runnable {
        override fun run() {
            try {
                refreshVoiceCard()
            } catch (t: Throwable) {
                L.e(TAG, "voice poll failed", t)
            }
            try {
                handler.postDelayed(this, VOICE_POLL_INTERVAL_MS)
            } catch (t: Throwable) {
                L.e(TAG, "voice poll reschedule failed", t)
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        try {
            restoredFromState = savedInstanceState != null
            setContentView(R.layout.activity_main)
            repo = ConfigRepository.get(this)
            hitRepo = HitLogRepository.get(this)

            bindViews()
            setupList()
            setupClicks()
            refreshUi()
            requestPostNotificationsIfNeeded()
            // onCreate 末尾：首次启动弹出一次性说明引导
            showFirstLaunchGuideIfNeeded(savedInstanceState)
        } catch (t: Throwable) {
            L.e(TAG, "onCreate failed", t)
        }
    }

    override fun onResume() {
        super.onResume()
        try {
            refreshUi()
            // 刚授权/刚绑定服务时存在进程绑定竞态，1 秒后再复检一次状态卡
            handler.postDelayed({
                try {
                    applyStatusCard()
                } catch (t: Throwable) {
                    L.e(TAG, "delayed applyStatusCard failed", t)
                }
            }, STATUS_RECHECK_DELAY_MS)
            // 语音服务状态轮询
            handler.removeCallbacks(voicePollRunnable)
            handler.postDelayed(voicePollRunnable, VOICE_POLL_INTERVAL_MS)
        } catch (t: Throwable) {
            L.e(TAG, "onResume failed", t)
        }
    }

    override fun onPause() {
        super.onPause()
        try {
            // 移除全部回调（含语音轮询与延迟复检）
            handler.removeCallbacksAndMessages(null)
        } catch (t: Throwable) {
            L.e(TAG, "onPause failed", t)
        }
    }

    override fun onDestroy() {
        try {
            handler.removeCallbacksAndMessages(null)
        } catch (t: Throwable) {
            L.e(TAG, "onDestroy failed", t)
        }
        super.onDestroy()
    }

    // ---------------- 视图绑定 ----------------

    private fun bindViews() {
        tvAccessState = findViewById(R.id.tvAccessState)
        tvServiceState = findViewById(R.id.tvServiceState)
        tvLastNotify = findViewById(R.id.tvLastNotify)
        tvTodayCount = findViewById(R.id.tvTodayCount)
        tvStatusTip = findViewById(R.id.tvStatusTip)
        btnOpenAccess = findViewById(R.id.btnOpenAccess)
        swMaster = findViewById(R.id.swMaster)
        swSound = findViewById(R.id.swSound)
        swVibrate = findViewById(R.id.swVibrate)
        swHeadsUp = findViewById(R.id.swHeadsUp)
        swSrcLive = findViewById(R.id.swSrcLive)
        swSrcTaobao = findViewById(R.id.swSrcTaobao)
        rgVoiceSource = findViewById(R.id.rgVoiceSource)
        rbVoiceInternal = findViewById(R.id.rbVoiceInternal)
        rbVoiceMic = findViewById(R.id.rbVoiceMic)
        tvVoiceState = findViewById(R.id.tvVoiceState)
        btnVoiceToggle = findViewById(R.id.btnVoiceToggle)
        tvVoiceTip = findViewById(R.id.tvVoiceTip)
        tvKeywordSummary = findViewById(R.id.tvKeywordSummary)
        btnManageKeywords = findViewById(R.id.btnManageKeywords)
        btnAdvanced = findViewById(R.id.btnAdvanced)
        btnClearHits = findViewById(R.id.btnClearHits)
        btnAbout = findViewById(R.id.btnAbout)
        rvHits = findViewById(R.id.rvHits)
        tvEmptyHits = findViewById(R.id.tvEmptyHits)
        rgVoiceSource.setOnCheckedChangeListener { _, checkedId ->
            try {
                onVoiceSourceChanged(checkedId)
            } catch (t: Throwable) {
                L.e(TAG, "onVoiceSourceChanged failed", t)
            }
        }
    }

    private fun setupList() {
        hitAdapter = HitAdapter { record -> showHitDetail(record) }
        rvHits.layoutManager = LinearLayoutManager(this)
        rvHits.adapter = hitAdapter
        rvHits.setHasFixedSize(false)
    }

    private fun setupClicks() {
        btnOpenAccess.setOnClickListener {
            try {
                PermissionHelper.openNotificationListenerSettings(this)
            } catch (t: Throwable) {
                L.e(TAG, "open access settings failed", t)
            }
        }
        btnManageKeywords.setOnClickListener {
            try {
                startActivity(Intent(this, KeywordsActivity::class.java))
            } catch (t: Throwable) {
                L.e(TAG, "open keywords failed", t)
            }
        }
        btnAdvanced.setOnClickListener {
            try {
                startActivity(Intent(this, AdvancedActivity::class.java))
            } catch (t: Throwable) {
                L.e(TAG, "open advanced failed", t)
            }
        }
        btnAbout.setOnClickListener {
            try {
                startActivity(Intent(this, AboutActivity::class.java))
            } catch (t: Throwable) {
                L.e(TAG, "open about failed", t)
            }
        }
        btnClearHits.setOnClickListener { clearHits() }
        btnVoiceToggle.setOnClickListener { onVoiceToggleClick() }
    }

    // ---------------- 刷新 ----------------

    /** 刷新全部控件（开关、关键词统计、最近通知、今日命中、记录列表、状态卡、语音卡）。 */
    private fun refreshUi() {
        val cfg = repo.load()

        setSwitch(swMaster, cfg.masterEnabled)
        setSwitch(swSound, cfg.soundEnabled)
        setSwitch(swVibrate, cfg.vibrateEnabled)
        setSwitch(swHeadsUp, cfg.headsUpEnabled)
        setSwitch(swSrcLive, cfg.sourceLive)
        setSwitch(swSrcTaobao, cfg.sourceTaobao)

        val enabledCount = cfg.keywords.count { it.enabled }
        tvKeywordSummary.text = getString(
            R.string.main_keyword_summary_fmt,
            enabledCount,
            cfg.keywords.size
        )

        val lastAt = repo.lastNotificationAt()
        val lastPkg = repo.lastNotificationPkg()
        val lastText = if (lastAt <= 0L) {
            getString(R.string.main_no_notify_yet)
        } else {
            val time = try {
                SimpleDateFormat(TIME_PATTERN, Locale.getDefault()).format(Date(lastAt))
            } catch (t: Throwable) {
                ""
            }
            if (lastPkg.isNotBlank()) "$time ${Sources.displayName(lastPkg)}" else time
        }
        tvLastNotify.text = getString(R.string.main_last_notify_fmt, lastText)
        tvTodayCount.text = getString(R.string.main_today_count_fmt, hitRepo.todayCount())

        renderHits()
        applyStatusCard()
        refreshVoiceCard()
    }

    /** 状态卡三态：未授权（红）/ 已授权未运行（黄）/ 运行中（绿）。 */
    private fun applyStatusCard() {
        val granted = PermissionHelper.hasNotificationAccess(this)
        val running = RedPacketListenerService.connected

        tvAccessState.text = getString(
            R.string.main_access_state_fmt,
            getString(if (granted) R.string.main_access_granted else R.string.main_access_denied)
        )
        tvAccessState.setTextColor(
            ContextCompat.getColor(this, if (granted) R.color.status_ok else R.color.status_err)
        )

        val stateColorRes = when {
            !granted -> R.color.status_err
            running -> R.color.status_ok
            else -> R.color.status_warn
        }
        tvServiceState.text = getString(
            R.string.main_service_state_fmt,
            getString(if (running) R.string.main_service_running else R.string.main_service_stopped)
        )
        tvServiceState.setTextColor(ContextCompat.getColor(this, stateColorRes))

        when {
            !granted -> {
                btnOpenAccess.visibility = View.VISIBLE
                btnOpenAccess.text = getString(R.string.main_btn_open_access)
                tvStatusTip.visibility = View.VISIBLE
                tvStatusTip.text = getString(R.string.main_status_tip_denied)
            }
            !running -> {
                btnOpenAccess.visibility = View.VISIBLE
                btnOpenAccess.text = getString(R.string.main_btn_reopen_listener)
                tvStatusTip.visibility = View.VISIBLE
                tvStatusTip.text = getString(R.string.main_status_tip_stopped)
            }
            else -> {
                btnOpenAccess.visibility = View.GONE
                tvStatusTip.visibility = View.VISIBLE
                tvStatusTip.text = getString(R.string.main_status_tip_granted_running)
            }
        }
    }

    /**
     * 语音提醒卡：按服务静态状态映射状态行 / 主按钮 / 来源单选 / 提示行。
     * 只读服务状态，绝不写。
     */
    private fun refreshVoiceCard() {
        try {
            val cfg = repo.load()
            val st = VoiceMonitorService.state
            val activeSource = VoiceMonitorService.activeSource
            val bundled = VoiceModelStore.isBundled(this)
            val busy = VoiceMonitorService.isActive()
            val sdkBelowQ = Build.VERSION.SDK_INT < Build.VERSION_CODES.Q

            // 状态行
            val stateText = when (st) {
                VoiceMonitorService.VoiceState.IDLE -> getString(R.string.main_voice_state_idle)
                VoiceMonitorService.VoiceState.STARTING -> getString(R.string.main_voice_state_starting)
                VoiceMonitorService.VoiceState.LOADING -> getString(R.string.main_voice_state_loading)
                VoiceMonitorService.VoiceState.LISTENING -> getString(
                    R.string.main_voice_state_listening_fmt,
                    voiceSourceLabel(activeSource)
                )
                VoiceMonitorService.VoiceState.ERROR -> getString(
                    R.string.main_voice_state_error_fmt,
                    VoiceMonitorService.lastError
                )
            }
            tvVoiceState.text = stateText
            val stateColorRes = when (st) {
                VoiceMonitorService.VoiceState.LISTENING -> R.color.status_ok
                VoiceMonitorService.VoiceState.ERROR -> R.color.status_err
                else -> R.color.status_warn
            }
            tvVoiceState.setTextColor(ContextCompat.getColor(this, stateColorRes))

            // 主按钮（ERROR 态文案为「重新开始」，与 PRD §7.4 一致）
            when (st) {
                VoiceMonitorService.VoiceState.STARTING,
                VoiceMonitorService.VoiceState.LOADING -> {
                    btnVoiceToggle.text = getString(R.string.main_voice_btn_preparing)
                    btnVoiceToggle.isEnabled = false
                }
                VoiceMonitorService.VoiceState.LISTENING -> {
                    btnVoiceToggle.text = getString(R.string.main_voice_btn_stop)
                    btnVoiceToggle.isEnabled = true
                }
                VoiceMonitorService.VoiceState.ERROR -> {
                    btnVoiceToggle.text = getString(R.string.main_voice_btn_restart)
                    btnVoiceToggle.isEnabled = bundled
                }
                else -> {
                    btnVoiceToggle.text = getString(R.string.main_voice_btn_start)
                    btnVoiceToggle.isEnabled = bundled
                }
            }

            // 来源单选：运行中全部置灰；空闲且 SDK < Q 时内部音频不可选并回填麦克风
            rgVoiceSource.setOnCheckedChangeListener(null)
            try {
                rbVoiceInternal.isEnabled = !busy && !sdkBelowQ
                rbVoiceMic.isEnabled = !busy
                val effective = if (sdkBelowQ) {
                    VoiceSources.MIC
                } else {
                    VoiceSources.normalize(cfg.voiceSource)
                }
                val targetId = if (effective == VoiceSources.MIC) rbVoiceMic.id else rbVoiceInternal.id
                if (rgVoiceSource.checkedRadioButtonId != targetId) {
                    rgVoiceSource.check(targetId)
                }
            } finally {
                rgVoiceSource.setOnCheckedChangeListener { _, checkedId ->
                    try {
                        onVoiceSourceChanged(checkedId)
                    } catch (t: Throwable) {
                        L.e(TAG, "onVoiceSourceChanged failed", t)
                    }
                }
            }

            // 提示行（优先级：无模型 → 系统版本 → 未捕获声音 → 运行中 → 默认）
            val tip = when {
                !bundled && !busy -> getString(R.string.main_voice_tip_no_model)
                sdkBelowQ -> getString(R.string.main_voice_tip_mic_only)
                busy && VoiceMonitorService.silentHint -> getString(R.string.main_voice_tip_no_audio)
                busy -> getString(R.string.main_voice_tip_running)
                else -> getString(R.string.main_voice_tip)
            }
            tvVoiceTip.text = tip
        } catch (t: Throwable) {
            L.e(TAG, "refreshVoiceCard failed", t)
        }
    }

    /** 渲染命中记录列表 + 空态。 */
    private fun renderHits() {
        val list = hitRepo.list()
        hitAdapter.submit(list)
        val empty = list.isEmpty()
        tvEmptyHits.visibility = if (empty) View.VISIBLE else View.GONE
        rvHits.visibility = if (empty) View.GONE else View.VISIBLE
    }

    // ---------------- 交互 ----------------

    /** 先摘监听器再设值，然后挂上统一的监听器，避免刷新时误触发持久化。 */
    private fun setSwitch(sw: MaterialSwitch, checked: Boolean) {
        sw.setOnCheckedChangeListener(null)
        sw.isChecked = checked
        sw.setOnCheckedChangeListener { _, _ ->
            try {
                onSwitchChanged()
            } catch (t: Throwable) {
                L.e(TAG, "onSwitchChanged failed", t)
            }
        }
    }

    /** 任一开关变化：读当前控件状态 → 立即持久化 → 刷新状态卡；总开关关掉时立即停语音服务。 */
    private fun onSwitchChanged() {
        val next = repo.load().copy(
            masterEnabled = swMaster.isChecked,
            soundEnabled = swSound.isChecked,
            vibrateEnabled = swVibrate.isChecked,
            headsUpEnabled = swHeadsUp.isChecked,
            sourceLive = swSrcLive.isChecked,
            sourceTaobao = swSrcTaobao.isChecked
        )
        repo.save(next)
        if (!next.masterEnabled && VoiceMonitorService.isActive()) {
            try {
                VoiceMonitorService.stop(this)
            } catch (t: Throwable) {
                L.e(TAG, "stop voice service on master off failed", t)
            }
            handler.postDelayed({
                try {
                    refreshVoiceCard()
                } catch (t: Throwable) {
                    L.e(TAG, "refreshVoiceCard after stop failed", t)
                }
            }, VOICE_TOGGLE_REFRESH_DELAY_MS)
        }
        applyStatusCard()
        refreshVoiceCard()
    }

    /** 语音卡主按钮：运行中 → 停止；空闲 → 校验后按来源启动。 */
    private fun onVoiceToggleClick() {
        try {
            if (VoiceMonitorService.isActive()) {
                VoiceMonitorService.stop(this)
                handler.postDelayed({
                    try {
                        refreshVoiceCard()
                    } catch (t: Throwable) {
                        L.e(TAG, "refreshVoiceCard after stop failed", t)
                    }
                }, VOICE_TOGGLE_REFRESH_DELAY_MS)
                return
            }
            val cfg = repo.load()
            if (!cfg.masterEnabled) {
                toast(getString(R.string.toast_voice_no_master))
                return
            }
            if (!VoiceModelStore.isBundled(this)) {
                toast(getString(R.string.toast_voice_model_missing))
                return
            }
            if (!repo.isVoiceGuideDone()) {
                showVoiceGuideOnce { continueStartVoice() }
                return
            }
            continueStartVoice()
        } catch (t: Throwable) {
            L.e(TAG, "onVoiceToggleClick failed", t)
        }
    }

    /**
     * 真正的启动流程：先确保已授 RECORD_AUDIO（麦克风模式必须；内部音频的
     * AudioPlaybackCapture 同样要求它），再按来源走系统授权弹窗或直接启动。
     * SDK < Q 强制麦克风。
     */
    private fun continueStartVoice() {
        try {
            val cfg = repo.load()
            val src = if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
                VoiceSources.MIC
            } else {
                VoiceSources.normalize(cfg.voiceSource)
            }
            if (!PermissionHelper.hasRecordAudio(this)) {
                recordAudioLauncher.launch(Manifest.permission.RECORD_AUDIO)
                return
            }
            if (src == VoiceSources.MIC) {
                VoiceMonitorService.startMic(this)
                refreshVoiceCard()
                return
            }
            // 内部音频：每次开始都重新走一次系统授权（Android 14 起为单次 token，不能缓存）
            try {
                val mpm = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as? MediaProjectionManager
                if (mpm == null) {
                    toast(getString(R.string.toast_voice_projection_denied))
                    return
                }
                projectionLauncher.launch(mpm.createScreenCaptureIntent())
            } catch (t: Throwable) {
                L.e(TAG, "createScreenCaptureIntent failed", t)
                toast(getString(R.string.toast_voice_projection_denied))
            }
        } catch (t: Throwable) {
            L.e(TAG, "continueStartVoice failed", t)
        }
    }

    /**
     * 首次进入直播语音卡片的一次性说明。
     * 正按钮 → 标记完成并继续启动流程；负按钮 → 只标记完成（不启动）。
     * 状态恢复重建（savedInstanceState != null）时不弹，直接放行。
     */
    private fun showVoiceGuideOnce(onContinue: () -> Unit) {
        try {
            if (restoredFromState) {
                try {
                    repo.markVoiceGuideDone()
                } catch (t: Throwable) {
                    L.e(TAG, "markVoiceGuideDone failed", t)
                }
                onContinue()
                return
            }
            if (isFinishing || isDestroyed) return
            MaterialAlertDialogBuilder(this)
                .setTitle(R.string.voice_guide_title)
                .setMessage(R.string.voice_guide_body)
                .setCancelable(false)
                .setPositiveButton(R.string.voice_guide_ok) { _, _ ->
                    try {
                        repo.markVoiceGuideDone()
                    } catch (t: Throwable) {
                        L.e(TAG, "markVoiceGuideDone failed", t)
                    }
                    try {
                        onContinue()
                    } catch (t: Throwable) {
                        L.e(TAG, "voice guide continue failed", t)
                    }
                }
                .setNegativeButton(R.string.voice_guide_cancel) { _, _ ->
                    try {
                        repo.markVoiceGuideDone()
                    } catch (t: Throwable) {
                        L.e(TAG, "markVoiceGuideDone failed", t)
                    }
                    try {
                        refreshVoiceCard()
                    } catch (t: Throwable) {
                        L.e(TAG, "refreshVoiceCard after guide cancel failed", t)
                    }
                }
                .show()
        } catch (t: Throwable) {
            L.e(TAG, "showVoiceGuideOnce failed", t)
        }
    }

    /** 音频来源单选切换：运行中拒绝并回填；空闲则持久化。 */
    private fun onVoiceSourceChanged(checkedId: Int) {
        if (VoiceMonitorService.isActive()) {
            toast(getString(R.string.toast_voice_switch_running))
            refreshVoiceCard()
            return
        }
        val next = if (checkedId == rbVoiceMic.id) VoiceSources.MIC else VoiceSources.INTERNAL
        val normalized = VoiceSources.normalize(next)
        repo.save(repo.load().copy(voiceSource = normalized))
        refreshVoiceCard()
    }

    /** 清空命中记录（二次确认）。 */
    private fun clearHits() {
        try {
            AlertDialog.Builder(this)
                .setTitle(R.string.main_dialog_clear_title)
                .setMessage(R.string.main_dialog_clear_msg)
                .setNegativeButton(R.string.main_dialog_cancel, null)
                .setPositiveButton(R.string.main_dialog_ok) { _, _ ->
                    try {
                        hitRepo.clear()
                        renderHits()
                        android.widget.Toast.makeText(
                            this,
                            R.string.toast_cleared,
                            android.widget.Toast.LENGTH_SHORT
                        ).show()
                    } catch (t: Throwable) {
                        L.e(TAG, "clear hits failed", t)
                    }
                }
                .show()
        } catch (t: Throwable) {
            L.e(TAG, "clearHits dialog failed", t)
        }
    }

    /** 单条命中记录的详情弹窗。 */
    private fun showHitDetail(record: HitRecord) {
        try {
            val message = buildString {
                append(Sources.displayName(record.sourcePackage))
                append("  ")
                append(record.keyword)
                append("\n\n")
                if (record.title.isNotBlank()) {
                    append(record.title)
                    append("\n")
                }
                append(record.text)
            }
            AlertDialog.Builder(this)
                .setTitle(R.string.main_hit_detail_title)
                .setMessage(message)
                .setPositiveButton(R.string.main_dialog_ok, null)
                .show()
        } catch (t: Throwable) {
            L.e(TAG, "showHitDetail failed", t)
        }
    }

    /**
     * 首次启动的一次性说明引导（只在首次进入且不是配置变更重建时弹）。
     * 正按钮「去开启权限」→ 跳系统通知使用权设置；负按钮「稍后」→ 仅标记完成。
     */
    private fun showFirstLaunchGuideIfNeeded(savedInstanceState: Bundle?) {
        try {
            if (savedInstanceState != null) return
            if (repo.isFirstLaunchDone()) return
            MaterialAlertDialogBuilder(this)
                .setTitle(R.string.main_guide_title)
                .setMessage(R.string.main_guide_body)
                .setNegativeButton(R.string.main_guide_later) { _, _ ->
                    try {
                        repo.markFirstLaunchDone()
                    } catch (t: Throwable) {
                        L.e(TAG, "markFirstLaunchDone failed", t)
                    }
                }
                .setPositiveButton(R.string.main_guide_go) { _, _ ->
                    try {
                        repo.markFirstLaunchDone()
                        PermissionHelper.openNotificationListenerSettings(this)
                    } catch (t: Throwable) {
                        L.e(TAG, "guide open access settings failed", t)
                    }
                }
                .setOnDismissListener {
                    try {
                        // 引导关闭后刷新一次状态卡
                        refreshUi()
                    } catch (t: Throwable) {
                        L.e(TAG, "guide dismiss failed", t)
                    }
                }
                .show()
        } catch (t: Throwable) {
            L.e(TAG, "showFirstLaunchGuideIfNeeded failed", t)
        }
    }

    /** Android 13+ 首次进入时申请通知权限。 */
    private fun requestPostNotificationsIfNeeded() {
        try {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return
            if (PermissionHelper.hasPostNotifications(this)) return
            postNotificationsLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        } catch (t: Throwable) {
            L.e(TAG, "requestPostNotifications failed", t)
        }
    }

    // ---------------- 小工具 ----------------

    /** 音频来源 → 中文标签（复用服务里的同一对文案）。 */
    private fun voiceSourceLabel(source: String): String {
        return getString(
            if (source == VoiceSources.MIC) R.string.voice_source_mic_label
            else R.string.voice_source_internal_label
        )
    }

    /** 统一的 toast 封装（内部吞异常）。 */
    private fun toast(message: String) {
        try {
            Toast.makeText(this, message, Toast.LENGTH_SHORT).show()
        } catch (t: Throwable) {
            L.e(TAG, "toast failed", t)
        }
    }

    companion object {
        private const val TAG: String = "Main"
        private const val STATUS_RECHECK_DELAY_MS: Long = 1000L
        private const val VOICE_POLL_INTERVAL_MS: Long = 800L
        private const val VOICE_TOGGLE_REFRESH_DELAY_MS: Long = 300L
        private const val TIME_PATTERN: String = "MM-dd HH:mm:ss"
    }
}
