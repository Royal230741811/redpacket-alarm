package com.redpacket.alarm.voice

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioPlaybackCaptureConfiguration
import android.media.AudioRecord
import android.media.MediaRecorder
import android.media.projection.MediaProjection
import android.os.Build
import androidx.annotation.RequiresApi
import com.redpacket.alarm.util.L
import java.io.IOException

/**
 * 音频采集源的开启 / 释放（两种来源）。
 *
 * · 麦克风：`AudioRecord(VOICE_RECOGNITION, 16000Hz, 单声道, 16bit)`；
 * · 内部音频（Android 10+）：`AudioPlaybackCaptureConfiguration` 捕获本机媒体播放声，
 *   匹配 USAGE_MEDIA / USAGE_GAME / USAGE_UNKNOWN；**不加 excludeUid**
 *   （本 App 的提示音走 USAGE_NOTIFICATION_EVENT，不在匹配范围里，无需排除）。
 *
 * 所有失败都转成 [IOException] 抛出，由调用方走统一降级（不崩溃）。
 */
object VoiceAudioSource {

    /** 采样率：Vosk 中文小模型要求 16kHz。 */
    const val SAMPLE_RATE: Int = 16000

    /** 每块采样数：2048 @16k ≈ 128ms。 */
    const val BLOCK_SIZE: Int = 2048

    private const val TAG: String = "VoiceAudio"

    /** 缓冲区下限（字节）：16bit 单声道 2048 采样 = 4096B，留 1.5 倍余量。 */
    private const val MIN_BUFFER_BYTES: Int = 6400

    /**
     * 开启麦克风采集。
     *
     * @throws IOException 初始化失败（不支持 / 被占用 / 无权限）
     */
    @Throws(IOException::class)
    fun openMic(): AudioRecord {
        try {
            val minBytes = AudioRecord.getMinBufferSize(
                SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT
            )
            val bufferBytes = maxOf(minBytes * 2, MIN_BUFFER_BYTES)
            val rec = AudioRecord(
                MediaRecorder.AudioSource.VOICE_RECOGNITION,
                SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                bufferBytes
            )
            if (rec.state != AudioRecord.STATE_INITIALIZED) {
                releaseQuietly(rec)
                throw IOException("AudioRecord not initialized (mic)")
            }
            // 必须 startRecording()：未 start 的 AudioRecord 上 read() 按 Android 契约返回
            // ERROR_INVALID_OPERATION(-3)，采集循环会立刻失败退出。
            rec.startRecording()
            if (rec.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
                releaseQuietly(rec)
                throw IOException("AudioRecord not recording (mic)")
            }
            return rec
        } catch (io: IOException) {
            throw io
        } catch (t: Throwable) {
            throw IOException("openMic failed", t)
        }
    }

    /**
     * 开启内部音频采集（Android 10 / API 29 起）。
     *
     * @throws IOException API < 29 或初始化失败
     */
    @Throws(IOException::class)
    fun openInternal(projection: MediaProjection): AudioRecord {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
            throw IOException("AudioPlaybackCapture requires Android 10 (API 29)")
        }
        return openInternalApi29(projection)
    }

    /** 释放 AudioRecord（stop + release，全部吞异常，可传 null、可重复调用）。 */
    fun releaseQuietly(record: AudioRecord?) {
        if (record == null) return
        try {
            record.stop()
        } catch (t: Throwable) {
            L.e(TAG, "record stop failed", t)
        }
        try {
            record.release()
        } catch (t: Throwable) {
            L.e(TAG, "record release failed", t)
        }
    }

    // ---------------- 内部实现 ----------------

    /** API 29+ 才允许引用 AudioPlaybackCaptureConfiguration，单独拆方法避免低版本类加载问题。 */
    @RequiresApi(Build.VERSION_CODES.Q)
    @Throws(IOException::class)
    private fun openInternalApi29(projection: MediaProjection): AudioRecord {
        try {
            val config = AudioPlaybackCaptureConfiguration.Builder(projection)
                .addMatchingUsage(AudioAttributes.USAGE_MEDIA)
                .addMatchingUsage(AudioAttributes.USAGE_GAME)
                .addMatchingUsage(AudioAttributes.USAGE_UNKNOWN)
                .build()
            val format = AudioFormat.Builder()
                .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                .setSampleRate(SAMPLE_RATE)
                .setChannelMask(AudioFormat.CHANNEL_IN_MONO)
                .build()
            val rec = AudioRecord.Builder()
                .setAudioFormat(format)
                .setBufferSizeInBytes(MIN_BUFFER_BYTES)
                .setAudioPlaybackCaptureConfig(config)
                .build()
            if (rec.state != AudioRecord.STATE_INITIALIZED) {
                releaseQuietly(rec)
                throw IOException("AudioRecord not initialized (internal)")
            }
            // 同麦克风：不 startRecording() 则 read() 返回 -3（ERROR_INVALID_OPERATION）
            rec.startRecording()
            if (rec.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
                releaseQuietly(rec)
                throw IOException("AudioRecord not recording (internal)")
            }
            return rec
        } catch (io: IOException) {
            throw io
        } catch (t: Throwable) {
            throw IOException("openInternal failed", t)
        }
    }
}
