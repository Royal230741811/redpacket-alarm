package com.redpacket.alarm.alarm

import android.content.Context
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.media.Ringtone
import android.media.RingtoneManager
import android.net.Uri
import android.os.Handler
import android.os.Looper
import com.redpacket.alarm.util.L

/**
 * 提示音播放器：用 RingtoneManager 主动播放系统通知音（不走通知渠道声音，
 * 这样 URI 与开关都能即时生效）。
 *
 * · 每次 [play] 前先 [stop] 上一次播放，避免叠音；
 * · 播放 5 秒后自动停止（主线程 Handler.postDelayed 调度，不阻塞调用线程）；
 * · Ringtone 失败时回退 MediaPlayer；
 * · 全程 try/catch，无铃声设备静默失败。
 */
object SoundPlayer {

    private const val TAG: String = "Sound"

    /** 单次播放时长（毫秒）。 */
    private const val PLAY_DURATION_MS: Long = 5_000L

    private val handler: Handler = Handler(Looper.getMainLooper())

    private var currentRingtone: Ringtone? = null
    private var currentPlayer: MediaPlayer? = null
    private var stopTask: Runnable? = null

    /**
     * 播放提示音。
     *
     * @param ctx 任意 Context（内部取 applicationContext）
     * @param uriStr 铃声 URI 字符串；null / 空 / 非法 → 回退系统默认通知音
     */
    @Synchronized
    fun play(ctx: Context, uriStr: String?) {
        val app = ctx.applicationContext ?: ctx
        stop()
        val uri = resolveUri(uriStr)
        try {
            val ringtone = RingtoneManager.getRingtone(app, uri)
            if (ringtone == null) {
                L.e(TAG, "getRingtone returned null, uri=$uri", null)
                playWithMediaPlayer(app, uri)
                scheduleStop()
                return
            }
            try {
                ringtone.audioAttributes = AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_NOTIFICATION_EVENT)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                    .build()
            } catch (t: Throwable) {
                L.e(TAG, "setAudioAttributes failed", t)
            }
            ringtone.play()
            currentRingtone = ringtone
        } catch (t: Throwable) {
            L.e(TAG, "ringtone play failed, fallback to MediaPlayer", t)
            playWithMediaPlayer(app, uri)
        }
        scheduleStop()
    }

    /** 停止当前播放（幂等）。 */
    @Synchronized
    fun stop() {
        val task = stopTask
        if (task != null) {
            try {
                handler.removeCallbacks(task)
            } catch (t: Throwable) {
                L.e(TAG, "removeCallbacks failed", t)
            }
            stopTask = null
        }
        val ringtone = currentRingtone
        currentRingtone = null
        if (ringtone != null) {
            try {
                if (ringtone.isPlaying) ringtone.stop()
            } catch (t: Throwable) {
                L.e(TAG, "ringtone stop failed", t)
            }
        }
        val player = currentPlayer
        currentPlayer = null
        if (player != null) {
            try {
                if (player.isPlaying) player.stop()
            } catch (t: Throwable) {
                L.e(TAG, "player stop failed", t)
            }
            try {
                player.release()
            } catch (t: Throwable) {
                L.e(TAG, "player release failed", t)
            }
        }
    }

    // ---------------- 内部实现 ----------------

    /** 解析 URI：非法或空则回退系统默认通知音。 */
    private fun resolveUri(uriStr: String?): Uri {
        val fallback: Uri? = try {
            RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)
        } catch (t: Throwable) {
            L.e(TAG, "getDefaultUri failed", t)
            null
        }
        if (uriStr.isNullOrBlank()) {
            return fallback ?: Uri.EMPTY
        }
        return try {
            Uri.parse(uriStr)
        } catch (t: Throwable) {
            L.e(TAG, "parse uri failed: $uriStr", t)
            fallback ?: Uri.EMPTY
        }
    }

    /** 用 MediaPlayer 作为兜底播放。 */
    private fun playWithMediaPlayer(app: Context, uri: Uri) {
        try {
            val player = MediaPlayer()
            player.setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_NOTIFICATION_EVENT)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                    .build()
            )
            player.setDataSource(app, uri)
            player.prepare()
            player.start()
            currentPlayer = player
        } catch (t: Throwable) {
            L.e(TAG, "MediaPlayer fallback failed, uri=$uri", t)
        }
    }

    /** 5 秒后自动停止。 */
    private fun scheduleStop() {
        val task = Runnable { stop() }
        stopTask = task
        try {
            handler.postDelayed(task, PLAY_DURATION_MS)
        } catch (t: Throwable) {
            L.e(TAG, "postDelayed failed", t)
        }
    }
}
