package com.redpacket.alarm.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioRecord
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.redpacket.alarm.R
import com.redpacket.alarm.alarm.AlarmNotifier
import com.redpacket.alarm.core.ActionPlan
import com.redpacket.alarm.core.ActionTokens
import com.redpacket.alarm.core.AlarmPolicy
import com.redpacket.alarm.core.CooldownTracker
import com.redpacket.alarm.core.HitRecord
import com.redpacket.alarm.core.Sources
import com.redpacket.alarm.core.VoiceSources
import com.redpacket.alarm.core.VoiceTranscriptMatcher
import com.redpacket.alarm.data.ConfigRepository
import com.redpacket.alarm.data.HitLogRepository
import com.redpacket.alarm.ui.MainActivity
import com.redpacket.alarm.util.L
import com.redpacket.alarm.voice.AsrUpdate
import com.redpacket.alarm.voice.VoiceAudioSource
import com.redpacket.alarm.voice.VoiceModelStore
import com.redpacket.alarm.voice.VoskEngine
import java.util.Calendar
import java.util.UUID
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/**
 * 直播语音监听前台服务（v1.1 新增）。
 *
 * 职责：用户手动开启 → 常驻通知 → worker 线程解包模型 / 加载 Vosk / 开音频流 / 采集循环
 * → 识别文本走 [VoiceTranscriptMatcher] 匹配 v1.0 的同一份关键词 → 冷却 → 裁决 → 落库 + 提醒。
 *
 * 硬边界：音频只在内存中处理，不落盘、不保存识别原文；不联网、不读屏、不截图、不点击。
 * 通知监听链路（[RedPacketListenerService]）不依赖本类，本类失败也不影响它。
 *
 * 线程模型：主线程只做 `onStartCommand` / `startForeground` / `getMediaProjection` /
 * `registerCallback` / `onStop` / 停止时的 `closeAudio`；解包、加载、`read`、识别都在
 * 单线程 `worker` 上。
 */
class VoiceMonitorService : Service() {

    private val worker: ExecutorService = Executors.newSingleThreadExecutor()
    private val engine: VoskEngine = VoskEngine()
    private val repo: ConfigRepository by lazy { ConfigRepository.get(this) }
    private val hitRepo: HitLogRepository by lazy { HitLogRepository.get(this) }

    /** 是否已请求停止（采集循环 / 流水线各步之间检查）。 */
    @Volatile
    private var stopRequested: Boolean = false

    /** 是否是「我们自己」停的 MediaProjection（true 时 onStop 回调直接忽略）。 */
    @Volatile
    private var stoppedByUs: Boolean = false

    /** 上一次已处理的识别文本（压缩后），避免同一段 partial 重复匹配。 */
    @Volatile
    private var lastProcessedCompact: String = ""

    /** 是否已投递 worker 任务（决定收尾由谁做：worker 的 finally 还是当前线程）。 */
    @Volatile
    private var workerSubmitted: Boolean = false

    /** worker 任务是否仍在运行（未收尾完成前拒绝新的 ACTION_START）。 */
    @Volatile
    private var workerAlive: Boolean = false

    /** 采集流，只在 @Synchronized 方法内读写。 */
    private var record: AudioRecord? = null

    /** 媒体投影，只在主线程 / cleanupResources 读写。 */
    private var projection: MediaProjection? = null

    /** 内部音频静音统计：连续静音采样数。 */
    private var silentSamples: Int = 0

    /** 主线程 Handler（pending 重试调度；随服务实例回收，不做静态 Handler）。 */
    private val handler: Handler = Handler(Looper.getMainLooper())

    /** 会话序号：每次真正启动新会话 +1；worker 收尾时用于判断「是否仍属当前会话」。 */
    @Volatile
    private var sessionSeq: Long = 0L

    /**
     * 「停服归属」startId：worker 收尾时用它调用系统停服 API。
     * 系统契约是「仅当传入的 id == 最近一次 onStartCommand 收到的 startId 才真正停止」，
     * 而用户点「停止」/重复点「开始」本身也是新的 onStartCommand（startId 递增），
     * 所以这个值不能在 onStartCommand 入口无条件写——「被暂存进 pending 的 START」还不是会话，
     * 写进来会让旧 worker 收尾时 `stopSelf(sid)` 恰好命中最新 startId，把刚暂存的「开始」连服务一起停掉。
     * 因此只由 4 个「命令有了归属」的分支各自更新：
     *  · 真实启动新会话（handleStart 的 ++sessionSeq 之后）
     *  · 重复 ACTION_START（handleStart 的 isActive 分支）
     *  · ACTION_STOP（handleStopAction 首行）
     *  · pending 真正启动（pendingStartRunnable）/ pending 重试耗尽（fail 前）
     * `schedulePendingStart` 只暂存、不赋值。
     */
    @Volatile
    private var stopOwnerStartId: Int = 0

    /** 旧 worker 仍在收尾时暂存的待启动请求（不丢弃用户这次点击）。 */
    private var pendingIntent: Intent? = null

    /** 暂存请求对应的 startId（会话归属语义：真正启动时它会成为最新的停服依据）。 */
    private var pendingStartId: Int = 0

    /** pending 重试已尝试的次数。 */
    private var pendingRetryCount: Int = 0

    /**
     * pending 重试：每 100ms 检查一次旧 worker 是否收尾完成（最多 20 次 ≈ 2s）。
     * · `!workerAlive` → 真正执行暂存的 handleStart；
     * · 重试耗尽仍 `workerAlive`（异常卡死）→ fail(voice_err_fgs)。
     */
    private val pendingStartRunnable: Runnable = object : Runnable {
        override fun run() {
            try {
                val pending = pendingIntent ?: return
                if (!workerAlive) {
                    val id = pendingStartId
                    pendingIntent = null
                    pendingRetryCount = 0
                    // pending 的 startId 不经过 onStartCommand，这里就是它「成为最新命令」的时刻
                    stopOwnerStartId = id
                    handleStart(pending, id)
                    return
                }
                pendingRetryCount += 1
                if (pendingRetryCount >= MAX_PENDING_RETRIES) {
                    L.e(TAG, "pending start retries exhausted", null)
                    // clearPendingStart 会把 pendingStartId 归零，先取出来；
                    // 这条 pending 命令本身已是最新 startId，把归属交给它，旧 worker 收尾才能真的停服。
                    val stuckId = pendingStartId
                    clearPendingStart()
                    stopOwnerStartId = stuckId
                    fail(R.string.voice_err_fgs)
                    return
                }
                handler.postDelayed(this, PENDING_RETRY_INTERVAL_MS)
            } catch (t: Throwable) {
                L.e(TAG, "pendingStartRunnable failed", t)
            }
        }
    }

    /** 系统收回录屏/内录授权时的回调（主线程 Handler 派发）。 */
    private val projectionCallback: MediaProjection.Callback =
        object : MediaProjection.Callback() {
            override fun onStop() {
                try {
                    if (stoppedByUs) return
                    L.d(TAG, "projection stopped by system")
                    fail(R.string.voice_err_projection_stopped)
                } catch (t: Throwable) {
                    L.e(TAG, "projection onStop failed", t)
                }
            }
        }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        try {
            // 注意：这里不能无条件写 stopOwnerStartId。被暂存进 pending 的 START 还不是会话，
            // 若在此赋值，旧 worker 收尾的 stopSelf(sid) 会命中这个最新 startId 并把 pending 一起停掉，
            // 导致「停止后立刻再开始」被吞。归属由 handleStart / handleStopAction / pending 分支各自更新。
            if (intent == null) {
                // 服务被系统重建（我们返回 START_NOT_STICKY，正常不会走到这里）：安全退出
                L.d(TAG, "onStartCommand with null intent -> stopSelf")
                stopSelf()
                return START_NOT_STICKY
            }
            when (intent.action) {
                ACTION_START -> handleStart(intent, startId)
                ACTION_STOP -> handleStopAction(startId)
                else -> {
                    L.d(TAG, "unknown action=${intent.action} -> stopSelf")
                    stopSelf()
                }
            }
        } catch (t: Throwable) {
            L.e(TAG, "onStartCommand failed", t)
            try {
                fail(R.string.voice_err_fgs)
            } catch (ignored: Throwable) {
                L.e(TAG, "fail inside onStartCommand catch failed", ignored)
            }
            try {
                stopSelf()
            } catch (ignored: Throwable) {
                L.e(TAG, "stopSelf inside onStartCommand catch failed", ignored)
            }
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        try {
            stopRequested = true
            silentHint = false
            clearPendingStart()
            try {
                handler.removeCallbacksAndMessages(null)
            } catch (t: Throwable) {
                L.e(TAG, "onDestroy removeCallbacks failed", t)
            }
            try {
                cleanupResources()
            } catch (t: Throwable) {
                L.e(TAG, "onDestroy cleanup failed", t)
            }
            try {
                stopForeground(STOP_FOREGROUND_REMOVE)
            } catch (t: Throwable) {
                L.e(TAG, "onDestroy stopForeground failed", t)
            }
            try {
                val nm = getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
                nm?.cancel(FGS_NOTIFY_ID)
            } catch (t: Throwable) {
                L.e(TAG, "onDestroy cancel notification failed", t)
            }
            // 失败原因要保留到下次开始；只有仍处于活动态时才回落 IDLE。
            // 与 fail() / requestStop() 的状态写入共用同一把锁（this），避免把 ERROR 覆盖成 IDLE。
            synchronized(this@VoiceMonitorService) {
                val st = state
                if (st == VoiceState.STARTING || st == VoiceState.LOADING || st == VoiceState.LISTENING) {
                    state = VoiceState.IDLE
                    lastError = ""
                }
            }
        } catch (t: Throwable) {
            L.e(TAG, "onDestroy failed", t)
        }
        try {
            worker.shutdownNow()
        } catch (t: Throwable) {
            L.e(TAG, "worker shutdownNow failed", t)
        }
        super.onDestroy()
    }

    // ---------------- 启动 / 停止 ----------------

    /** 处理 ACTION_START（主线程，全程不阻塞）。 */
    private fun handleStart(intent: Intent, startId: Int) {
        if (isActive()) {
            // 重复 ACTION_START：不建第二条流水线；但仍要满足 startForegroundService 的时序要求，
            // 并按当前 state 刷新常驻通知文案（不要打回「正在准备…」）。
            // 这是「终态命令」：latest startId 已被本条命令顶大，归属要同步更新，
            // 否则当前会话收尾时的停服调用会变成 no-op（服务实例滞留）。
            stopOwnerStartId = startId
            L.d(TAG, "ACTION_START ignored, already active state=$state")
            refreshForegroundForActiveState()
            return
        }
        if (workerAlive) {
            // 上一次流水线的 worker 还在收尾（cleanupResources 可能耗时数十~数百毫秒）：
            // 暂存本次请求 + 先保活前台 + 定时重试，绝不丢弃这次点击，也不并发建第二条流水线。
            L.d(TAG, "ACTION_START deferred: previous pipeline still draining")
            schedulePendingStart(intent, startId)
            return
        }

        val src = VoiceSources.normalize(intent.getStringExtra(EXTRA_SOURCE))
        val mySession = ++sessionSeq
        // 真实启动新会话：本条命令就是「停服归属」命令（必须在 startForeground / 投递 worker 之前）
        stopOwnerStartId = startId
        stopRequested = false
        stoppedByUs = false
        workerSubmitted = false
        lastProcessedCompact = ""
        silentHint = false
        silentSamples = 0
        lastError = ""
        activeSource = src
        state = VoiceState.STARTING

        // ① 必须先进入前台（Android 12+ 后台限制 / Android 14 类型校验）
        if (!startForegroundCompat(src)) {
            fail(R.string.voice_err_fgs)
            return
        }

        // ② 内部音频：在 startForeground 之后才取 MediaProjection + 注册回调
        if (src == VoiceSources.INTERNAL) {
            if (!attachProjection(intent)) {
                return
            }
        }

        // ③ 投递 worker（解包 → 加载 → 开流 → 采集循环）
        val submitted = try {
            workerSubmitted = true
            workerAlive = true
            worker.execute {
                try {
                    runPipeline(src)
                } catch (t: Throwable) {
                    L.e(TAG, "runPipeline crashed", t)
                    fail(R.string.voice_err_asr_init)
                } finally {
                    // 只有仍是「当前会话」才清理并请求停止，避免旧会话的收尾误杀新会话
                    if (sessionSeq == mySession) {
                        // 必须在放开 workerAlive 守卫之前读：一旦放开，主线程的 pending 可能立刻
                        // 启动新会话并改写该字段，旧 worker 就会用新会话的 startId 误杀新会话。
                        val sid = stopOwnerStartId
                        try {
                            cleanupResources()
                        } catch (t: Throwable) {
                            L.e(TAG, "worker cleanup failed", t)
                        }
                        // cleanup 完成后才放开守卫：期间到达的新 ACTION_START 只会进入 pending 重试
                        workerAlive = false
                        workerSubmitted = false
                        try {
                            // 用最新命令的 startId 停止：START 之后的 STOP 也能让 onDestroy 真正执行
                            // （worker.shutdownNow() 才会被调用）；此处禁止不带参数的兜底停服（会误杀新会话）。
                            stopSelf(sid)
                        } catch (t: Throwable) {
                            L.e(TAG, "worker stopSelf failed", t)
                        }
                    }
                }
            }
            true
        } catch (t: Throwable) {
            L.e(TAG, "worker submit failed", t)
            workerSubmitted = false
            workerAlive = false
            false
        }
        if (!submitted) {
            fail(R.string.voice_err_fgs)
        }
    }

    /**
     * 重复 ACTION_START 且服务仍活动：保证仍在前台（满足 startForegroundService 时序），
     * 并按当前 state 刷新常驻通知文案，不新建流水线。
     */
    private fun refreshForegroundForActiveState() {
        try {
            startForegroundCompat(activeSource)
            val text = when (state) {
                VoiceState.LOADING -> getString(R.string.voice_fgs_text_loading)
                VoiceState.LISTENING -> getString(
                    R.string.voice_fgs_text_listening_fmt,
                    sourceLabel(activeSource)
                )
                else -> getString(R.string.voice_fgs_text_starting)
            }
            updateFgsNotification(text)
        } catch (t: Throwable) {
            L.e(TAG, "refreshForegroundForActiveState failed", t)
        }
    }

    /**
     * 旧 worker 仍在收尾：暂存本次 ACTION_START（intent 原样保留 resultCode/resultData），
     * 先 startForeground 保活（否则系统会抛 ForegroundServiceDidNotStartInTimeException），
     * 再由 [pendingStartRunnable] 每 100ms 重试，等 `!workerAlive` 后真正启动。
     */
    private fun schedulePendingStart(intent: Intent, startId: Int) {
        try {
            pendingIntent = intent
            pendingStartId = startId
            pendingRetryCount = 0
            val src = VoiceSources.normalize(intent.getStringExtra(EXTRA_SOURCE))
            activeSource = src
            if (!startForegroundCompat(src)) {
                clearPendingStart()
                fail(R.string.voice_err_fgs)
                return
            }
            handler.removeCallbacks(pendingStartRunnable)
            handler.postDelayed(pendingStartRunnable, PENDING_RETRY_INTERVAL_MS)
        } catch (t: Throwable) {
            L.e(TAG, "schedulePendingStart failed", t)
        }
    }

    /** 清掉 pending 暂存与重试回调（requestStop / fail / onDestroy 调用）。 */
    private fun clearPendingStart() {
        try {
            pendingIntent = null
            pendingStartId = 0
            pendingRetryCount = 0
            handler.removeCallbacks(pendingStartRunnable)
        } catch (t: Throwable) {
            L.e(TAG, "clearPendingStart failed", t)
        }
    }

    /**
     * 内部音频：获取 MediaProjection 并注册停止回调。
     *
     * @return true = 成功；false = 已走 [fail] 降级
     */
    private fun attachProjection(intent: Intent): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
            fail(R.string.voice_err_projection)
            return false
        }
        val resultCode = intent.getIntExtra(EXTRA_RESULT_CODE, 0)
        val data = resultDataOf(intent)
        if (data == null) {
            L.e(TAG, "missing projection result data", null)
            fail(R.string.voice_err_projection)
            return false
        }
        val proj: MediaProjection? = try {
            val mpm = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as? MediaProjectionManager
            mpm?.getMediaProjection(resultCode, data)
        } catch (t: Throwable) {
            L.e(TAG, "getMediaProjection failed", t)
            null
        }
        if (proj == null) {
            fail(R.string.voice_err_projection)
            return false
        }
        return try {
            proj.registerCallback(projectionCallback, Handler(Looper.getMainLooper()))
            projection = proj
            true
        } catch (t: Throwable) {
            L.e(TAG, "registerCallback failed", t)
            try {
                proj.stop()
            } catch (ignored: Throwable) {
                L.e(TAG, "projection stop failed", ignored)
            }
            fail(R.string.voice_err_projection)
            false
        }
    }

    /** 处理 ACTION_STOP：只做置位 + 打断采集 + 撤前台，收尾交给 worker（或本线程兜底）。 */
    private fun handleStopAction(startId: Int) {
        // 会话归属移交给这条 STOP：latest startId 已被它顶大，worker 收尾必须用这个 id 才能真正停服。
        stopOwnerStartId = startId
        requestStop()
        if (!workerSubmitted) {
            try {
                cleanupResources()
            } catch (t: Throwable) {
                L.e(TAG, "cleanup on stop failed", t)
            }
            try {
                stopSelf()
            } catch (t: Throwable) {
                L.e(TAG, "stopSelf on stop failed", t)
            }
        }
    }

    /** 用户主动停止：非 ERROR 时回 IDLE 并清 lastError；打断采集；撤掉前台通知。 */
    private fun requestStop() {
        // 与 fail() / onDestroy 共用 this 锁，保证「读-判断-写」原子（ERROR 不被覆盖）
        synchronized(this@VoiceMonitorService) {
            if (state != VoiceState.ERROR) {
                state = VoiceState.IDLE
                lastError = ""
            }
        }
        stopRequested = true
        silentHint = false
        clearPendingStart()
        try {
            closeAudio()
        } catch (t: Throwable) {
            L.e(TAG, "requestStop closeAudio failed", t)
        }
        stopForegroundAndNotify()
    }

    /**
     * 失败降级：先保存错误（保留到下次开始），再走同一套收尾（幂等）。
     * worker 已投递时由 worker 的 finally 做 cleanupResources + stopSelf；否则此处完成。
     */
    private fun fail(resId: Int) {
        synchronized(this@VoiceMonitorService) {
            state = VoiceState.ERROR
            lastError = try {
                getString(resId)
            } catch (t: Throwable) {
                L.e(TAG, "fail getString failed", t)
                ""
            }
        }
        stopRequested = true
        silentHint = false
        clearPendingStart()
        try {
            closeAudio()
        } catch (t: Throwable) {
            L.e(TAG, "fail closeAudio failed", t)
        }
        stopForegroundAndNotify()
        if (!workerSubmitted) {
            try {
                cleanupResources()
            } catch (t: Throwable) {
                L.e(TAG, "fail cleanup failed", t)
            }
            try {
                stopSelf()
            } catch (t: Throwable) {
                L.e(TAG, "fail stopSelf failed", t)
            }
        }
    }

    /** 撤掉常驻通知（try/catch 包住，任何系统异常都不冒泡）。 */
    private fun stopForegroundAndNotify() {
        try {
            stopForeground(STOP_FOREGROUND_REMOVE)
        } catch (t: Throwable) {
            L.e(TAG, "stopForeground failed", t)
        }
        try {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
            nm?.cancel(FGS_NOTIFY_ID)
        } catch (t: Throwable) {
            L.e(TAG, "cancel fgs notification failed", t)
        }
    }

    // ---------------- 资源释放（幂等） ----------------

    /** 关闭并释放采集流（@Synchronized；可打断 worker 阻塞中的 read）。 */
    @Synchronized
    private fun closeAudio() {
        val rec = record
        record = null
        if (rec != null) {
            try {
                rec.stop()
            } catch (t: Throwable) {
                L.e(TAG, "record stop failed", t)
            }
            try {
                rec.release()
            } catch (t: Throwable) {
                L.e(TAG, "record release failed", t)
            }
        }
    }

    /** 安装采集流（@Synchronized，与 closeAudio 互斥）。 */
    @Synchronized
    private fun installRecord(rec: AudioRecord) {
        record = rec
    }

    /** 释放全部资源：采集流、识别引擎、媒体投影（幂等，worker 与 onDestroy 都会调）。 */
    @Synchronized
    private fun cleanupResources() {
        try {
            closeAudio()
        } catch (t: Throwable) {
            L.e(TAG, "cleanup closeAudio failed", t)
        }
        try {
            engine.close()
        } catch (t: Throwable) {
            L.e(TAG, "cleanup engine close failed", t)
        }
        val p = projection
        projection = null
        if (p != null) {
            // stoppedByUs 必须在 stop() 之前置位，否则 onStop 回调会把「我们自己的停止」误报成失败
            stoppedByUs = true
            try {
                p.unregisterCallback(projectionCallback)
            } catch (t: Throwable) {
                L.e(TAG, "unregisterCallback failed", t)
            }
            try {
                p.stop()
            } catch (t: Throwable) {
                L.e(TAG, "projection stop failed", t)
            }
        }
    }

    // ---------------- worker：流水线 ----------------

    /** worker：解包 → 加载模型 → 开音频流 → 采集循环；每步之间检查 stopRequested。 */
    private fun runPipeline(source: String) {
        if (stopRequested) return
        if (!VoiceModelStore.isBundled(this)) {
            fail(R.string.voice_err_model_missing)
            return
        }
        if (stopRequested) return

        state = VoiceState.LOADING
        updateFgsNotification(getString(R.string.voice_fgs_text_loading))

        val modelDir = try {
            VoiceModelStore.ensureUnpacked(this)
        } catch (t: Throwable) {
            L.e(TAG, "ensureUnpacked failed", t)
            fail(R.string.voice_err_model_unpack)
            return
        }
        if (stopRequested) return

        try {
            engine.load(modelDir)
        } catch (t: Throwable) {
            L.e(TAG, "engine load failed", t)
            fail(R.string.voice_err_asr_init)
            return
        }
        if (stopRequested) return

        val rec: AudioRecord? = try {
            if (source == VoiceSources.INTERNAL) {
                val p = projection
                if (p == null) null else VoiceAudioSource.openInternal(p)
            } else {
                VoiceAudioSource.openMic()
            }
        } catch (t: Throwable) {
            L.e(TAG, "open audio source failed", t)
            null
        }
        if (rec == null) {
            fail(R.string.voice_err_audio_init)
            return
        }
        installRecord(rec)
        if (stopRequested) return

        state = VoiceState.LISTENING
        updateFgsNotification(getString(R.string.voice_fgs_text_listening_fmt, sourceLabel(source)))
        captureLoop(rec, source)
    }

    /** worker：采集循环。read 阻塞约 128ms/块；stopRequested 或 read 失败即退出。 */
    private fun captureLoop(rec: AudioRecord, source: String) {
        val buf = ShortArray(VoiceAudioSource.BLOCK_SIZE)
        var zeroReads: Int = 0
        while (!stopRequested) {
            val n = try {
                rec.read(buf, 0, buf.size)
            } catch (t: Throwable) {
                L.e(TAG, "record read threw", t)
                -1
            }
            if (n > 0) {
                zeroReads = 0
                updateSilenceHint(source, buf, n)
                try {
                    val update: AsrUpdate = engine.accept(buf, n)
                    if (update.text.isNotBlank()) {
                        handleHypothesis(update.text)
                    }
                } catch (t: Throwable) {
                    L.e(TAG, "engine accept failed", t)
                }
            } else if (n == 0) {
                // 0 不是失败：短暂退避防忙等；连续 25 次（约 3s）仍为 0 视为采集异常
                zeroReads += 1
                if (zeroReads >= MAX_ZERO_READS) {
                    if (!stopRequested) {
                        fail(R.string.voice_err_read)
                    }
                    break
                }
                try {
                    Thread.sleep(ZERO_READ_BACKOFF_MS)
                } catch (ie: InterruptedException) {
                    Thread.currentThread().interrupt()
                    break
                }
                continue
            } else {
                if (!stopRequested) {
                    fail(R.string.voice_err_read)
                }
                break
            }
        }
    }

    /**
     * 内部音频静音统计：整块所有采样 `abs < 300` 视为静音块，
     * 连续静音累计到 192000 采样（12s @16k）→ `silentHint = true`（界面引导改用麦克风）。
     * 麦克风模式不统计。
     */
    private fun updateSilenceHint(source: String, buf: ShortArray, n: Int) {
        if (source != VoiceSources.INTERNAL) {
            silentSamples = 0
            silentHint = false
            return
        }
        var allSilent = true
        for (i in 0 until n) {
            val v = buf[i].toInt()
            val abs = if (v < 0) -v else v
            if (abs >= SILENCE_THRESHOLD) {
                allSilent = false
                break
            }
        }
        if (allSilent) {
            silentSamples += n
            if (silentSamples >= SILENT_SAMPLES_THRESHOLD) silentHint = true
        } else {
            silentSamples = 0
            silentHint = false
        }
    }

    /**
     * worker：处理一段识别文本（中间态/句末都走这里）。
     *
     * 不保存音频、不保存识别原文；命中记录只存固定文案 + 命中词 + 动作 token。
     */
    private fun handleHypothesis(text: String) {
        val compact = VoiceTranscriptMatcher.compact(text)
        if (compact.isEmpty()) return
        if (compact == lastProcessedCompact) return
        lastProcessedCompact = compact

        val cfg = repo.load()
        // 总开关关闭：不匹配、不写记录、不提醒
        if (!cfg.masterEnabled) return

        val m = VoiceTranscriptMatcher.match(text, cfg.keywords)
        if (!m.hit || m.primaryKeyword.isEmpty()) return

        val cooldownMs = cfg.cooldownSeconds.toLong() * 1000L
        val cKey = cooldown.key(Sources.PKG_VOICE, m.primaryKeyword)
        if (!cooldown.evaluate(cKey, cooldownMs)) {
            L.d(TAG, "voice drop by cooldown key=$cKey")
            return
        }

        val plan = AlarmPolicy.decide(cfg, true, minuteOfDay())
        val record = HitRecord(
            id = UUID.randomUUID().toString(),
            time = System.currentTimeMillis(),
            sourcePackage = Sources.PKG_VOICE,
            title = getString(R.string.voice_record_title_fmt, sourceLabel(activeSource)),
            text = getString(R.string.voice_record_text_fmt, m.primaryKeyword),
            keyword = m.primaryKeyword,
            actions = actionsOf(plan)
        )
        hitRepo.append(record)
        hitRepo.incrementTodayCount()
        L.d(TAG, "voice hit kw=${m.primaryKeyword} reason=${plan.reason}")
        notifierOf(this).notifyHit(record, plan, cfg)
    }

    /** ActionPlan → 记录里的动作 token 列表（与通知监听链路口径一致）。 */
    private fun actionsOf(plan: ActionPlan): List<String> {
        val list = ArrayList<String>(3)
        if (plan.sound) list.add(ActionTokens.SOUND)
        if (plan.vibrate) list.add(ActionTokens.VIBRATE)
        if (plan.headsUp) list.add(ActionTokens.HEADS_UP)
        return list
    }

    /** 当前时刻的分钟偏移。 */
    private fun minuteOfDay(): Int {
        val cal = Calendar.getInstance()
        return cal.get(Calendar.HOUR_OF_DAY) * 60 + cal.get(Calendar.MINUTE)
    }

    /** 音频来源 → 中文标签。 */
    private fun sourceLabel(source: String): String {
        return getString(
            if (source == VoiceSources.MIC) R.string.voice_source_mic_label
            else R.string.voice_source_internal_label
        )
    }

    // ---------------- 前台常驻通知 ----------------

    /** 进入前台（失败返回 false，由调用方 fail）。 */
    private fun startForegroundCompat(source: String): Boolean {
        return try {
            ensureFgsChannel()
            val notification = buildFgsNotification(getString(R.string.voice_fgs_text_starting))
            val type: Int = when {
                source == VoiceSources.INTERNAL && Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q ->
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION
                source != VoiceSources.INTERNAL && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R ->
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
                else -> 0
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && type != 0) {
                startForeground(FGS_NOTIFY_ID, notification, type)
            } else {
                startForeground(FGS_NOTIFY_ID, notification)
            }
            true
        } catch (t: Throwable) {
            L.e(TAG, "startForeground failed", t)
            false
        }
    }

    /** 更新常驻通知文案（状态切换用）。 */
    private fun updateFgsNotification(text: String) {
        try {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return
            nm.notify(FGS_NOTIFY_ID, buildFgsNotification(text))
        } catch (t: Throwable) {
            L.e(TAG, "updateFgsNotification failed", t)
        }
    }

    /** 创建常驻通知渠道（幂等，IMPORTANCE_LOW 静默、无声音无震动）。 */
    private fun ensureFgsChannel() {
        try {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return
            if (nm.getNotificationChannel(CHANNEL_ID) != null) return
            val channel = NotificationChannel(
                CHANNEL_ID,
                getString(R.string.voice_fgs_channel_name),
                NotificationManager.IMPORTANCE_LOW
            )
            channel.description = getString(R.string.voice_fgs_channel_desc)
            channel.setSound(null, null)
            channel.enableVibration(false)
            channel.setShowBadge(false)
            nm.createNotificationChannel(channel)
        } catch (t: Throwable) {
            L.e(TAG, "ensureFgsChannel failed", t)
        }
    }

    /** 构建常驻通知：标题「直播语音监听中」+ 正文 + 「停止」动作 + 点击回本 App。 */
    private fun buildFgsNotification(text: String): Notification {
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        val contentIntent = PendingIntent.getActivity(
            this,
            REQ_CONTENT,
            Intent(this, MainActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            },
            flags
        )
        val stopIntent = PendingIntent.getService(
            this,
            REQ_STOP,
            Intent(this, VoiceMonitorService::class.java).apply {
                action = ACTION_STOP
            },
            flags
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_stat_alarm)
            .setContentTitle(getString(R.string.voice_fgs_title))
            .setContentText(text)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setContentIntent(contentIntent)
            .addAction(0, getString(R.string.voice_fgs_stop), stopIntent)
            .build()
    }

    /** 取 EXTRA_RESULT_DATA（API 33+ 用类型安全重载，旧版走弃用重载）。 */
    private fun resultDataOf(intent: Intent): Intent? {
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                intent.getParcelableExtra(EXTRA_RESULT_DATA, Intent::class.java)
            } else {
                @Suppress("DEPRECATION")
                val raw: Intent? = intent.getParcelableExtra(EXTRA_RESULT_DATA)
                raw as? Intent
            }
        } catch (t: Throwable) {
            L.e(TAG, "resultDataOf failed", t)
            null
        }
    }

    /**
     * 服务状态（写只在服务内，Activity 只读）。
     * 直接嵌套在服务类下（不放进 companion object）：这样外部可以直接写
     * `VoiceMonitorService.VoiceState.XXX`（Kotlin 不允许用类名访问 companion 内的嵌套类）。
     */
    enum class VoiceState {
        /** 已停止 / 从未开始 */
        IDLE,

        /** 正在准备（startForeground 阶段） */
        STARTING,

        /** 正在解包模型 / 加载识别引擎 */
        LOADING,

        /** 正在监听（采集 + 识别） */
        LISTENING,

        /** 失败（lastError 有效，保留到下次开始） */
        ERROR
    }

    companion object {
        private const val TAG: String = "VoiceService"

        @Volatile
        var state: VoiceState = VoiceState.IDLE
            private set

        @Volatile
        var activeSource: String = VoiceSources.INTERNAL
            private set

        @Volatile
        var lastError: String = ""
            private set

        @Volatile
        var silentHint: Boolean = false
            private set

        /** 服务是否处于活动态（STARTING / LOADING / LISTENING）。ERROR 时为 false。 */
        fun isActive(): Boolean =
            state == VoiceState.STARTING || state == VoiceState.LOADING || state == VoiceState.LISTENING

        const val ACTION_START: String = "com.redpacket.alarm.action.VOICE_START"
        const val ACTION_STOP: String = "com.redpacket.alarm.action.VOICE_STOP"
        const val EXTRA_SOURCE: String = "source"
        const val EXTRA_RESULT_CODE: String = "result_code"
        const val EXTRA_RESULT_DATA: String = "result_data"

        const val FGS_NOTIFY_ID: Int = 3001
        const val CHANNEL_ID: String = "voice_monitor"

        /** 内部静音判定阈值（|采样| < 300 视为静音）。 */
        private const val SILENCE_THRESHOLD: Int = 300

        /** 连续静音采样数阈值：192000 @16k = 12 秒。 */
        private const val SILENT_SAMPLES_THRESHOLD: Int = 192000

        private const val REQ_CONTENT: Int = 3003
        private const val REQ_STOP: Int = 3002

        /** read() 连续返回 0 的容忍次数（25 次 ≈ 3s @128ms/块）。 */
        private const val MAX_ZERO_READS: Int = 25

        /** read() 返回 0 时的退避毫秒数（防忙等）。 */
        private const val ZERO_READ_BACKOFF_MS: Long = 10L

        /** pending 重试间隔（毫秒）与最大次数（20 次 ≈ 2s）。 */
        private const val PENDING_RETRY_INTERVAL_MS: Long = 100L
        private const val MAX_PENDING_RETRIES: Int = 20

        /** 进程级共享的冷却器：与通知监听用同一套「来源|命中词」key，前缀不同自然隔离。 */
        val cooldown: CooldownTracker = CooldownTracker()

        /** 进程级共享的提醒执行器（禁止在 onCreate 里 new，否则每次启动泄漏一个单线程 Executor）。 */
        @Volatile
        private var sharedNotifier: AlarmNotifier? = null

        @Synchronized
        private fun notifierOf(ctx: Context): AlarmNotifier {
            val app = ctx.applicationContext ?: ctx
            sharedNotifier?.let { return it }
            val n = AlarmNotifier(app)
            sharedNotifier = n
            return n
        }

        /** 启动麦克风模式的语音监听（Activity 已确保已授予 RECORD_AUDIO）。 */
        fun startMic(ctx: Context) {
            try {
                val app = ctx.applicationContext ?: ctx
                val intent = Intent(app, VoiceMonitorService::class.java).apply {
                    action = ACTION_START
                    putExtra(EXTRA_SOURCE, VoiceSources.MIC)
                }
                ContextCompat.startForegroundService(ctx, intent)
            } catch (t: Throwable) {
                L.e(TAG, "startMic failed", t)
            }
        }

        /** 启动内部音频模式的语音监听（resultCode / data 来自 createScreenCaptureIntent 的授权结果）。 */
        fun startInternal(ctx: Context, resultCode: Int, data: Intent) {
            try {
                val app = ctx.applicationContext ?: ctx
                val intent = Intent(app, VoiceMonitorService::class.java).apply {
                    action = ACTION_START
                    putExtra(EXTRA_SOURCE, VoiceSources.INTERNAL)
                    putExtra(EXTRA_RESULT_CODE, resultCode)
                    putExtra(EXTRA_RESULT_DATA, data)
                }
                ContextCompat.startForegroundService(ctx, intent)
            } catch (t: Throwable) {
                L.e(TAG, "startInternal failed", t)
            }
        }

        /** 停止语音监听（未在运行时也可安全调用）。 */
        fun stop(ctx: Context) {
            try {
                val app = ctx.applicationContext ?: ctx
                val intent = Intent(app, VoiceMonitorService::class.java).apply {
                    action = ACTION_STOP
                }
                ctx.startService(intent)
            } catch (t: Throwable) {
                L.e(TAG, "stop failed", t)
                try {
                    val app = ctx.applicationContext ?: ctx
                    ctx.stopService(Intent(app, VoiceMonitorService::class.java))
                } catch (ignored: Throwable) {
                    L.e(TAG, "stopService fallback failed", ignored)
                }
            }
        }
    }
}
