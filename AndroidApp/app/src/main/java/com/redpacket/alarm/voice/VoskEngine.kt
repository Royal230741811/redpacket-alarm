package com.redpacket.alarm.voice

import com.redpacket.alarm.util.L
import org.json.JSONObject
import org.vosk.LibVosk
import org.vosk.LogLevel
import org.vosk.Model
import org.vosk.Recognizer
import java.io.File
import java.io.IOException

/**
 * 一次识别回调结果。
 *
 * @param isFinal 是否为句末（`getResult()`）结果；false 表示中间态（`getPartialResult()`）
 * @param text 识别出的原始文本（Vosk 中文输出词间带空格，匹配前需 `VoiceTranscriptMatcher.compact`）
 */
data class AsrUpdate(
    val isFinal: Boolean = false,
    val text: String = ""
)

/**
 * Vosk 离线识别引擎（中文小模型）的生命周期封装。
 *
 * 线程约定：`load` / `accept` 只在 worker 线程调用；`close` 可能由主线程（onDestroy）调用，
 * 因此三个方法都 `@Synchronized`（同一把锁，互斥且可重入）。
 *
 * 注意：模型目录必须**解压后的绝对路径**（模型无 `uuid` 文件，不走官方示例的解包工具）。
 */
class VoskEngine {

    private var model: Model? = null
    private var recognizer: Recognizer? = null

    /**
     * 加载模型 + 创建识别器。
     *
     * @param modelDir 解压后的模型目录（含 am / conf / graph / ivector）
     * @throws IOException 任一环节失败（已创建的对象会先关闭）
     */
    @Synchronized
    @Throws(IOException::class)
    fun load(modelDir: File) {
        close()
        try {
            LibVosk.setLogLevel(LogLevel.WARNINGS)
            val m = Model(modelDir.absolutePath)
            model = m
            val r = Recognizer(m, VoiceAudioSource.SAMPLE_RATE.toFloat())
            recognizer = r
        } catch (t: Throwable) {
            L.e(TAG, "load failed", t)
            close()
            throw IOException("Vosk load failed", t)
        }
    }

    /**
     * 喂一块 16bit PCM 采样，返回本次识别结果（不会抛异常）。
     *
     * @param samples 采样缓冲
     * @param len 有效长度（`read` 的返回值）
     */
    @Synchronized
    fun accept(samples: ShortArray, len: Int): AsrUpdate {
        val r = recognizer ?: return AsrUpdate(false, "")
        if (len <= 0 || samples.isEmpty()) return AsrUpdate(false, "")
        return try {
            if (r.acceptWaveForm(samples, len)) {
                AsrUpdate(true, parseField(r.result, "text"))
            } else {
                AsrUpdate(false, parseField(r.partialResult, "partial"))
            }
        } catch (t: Throwable) {
            L.e(TAG, "accept failed", t)
            AsrUpdate(false, "")
        }
    }

    /** 关闭识别器与模型（幂等，各自吞异常）。 */
    @Synchronized
    fun close() {
        try {
            recognizer?.close()
        } catch (t: Throwable) {
            L.e(TAG, "recognizer close failed", t)
        }
        recognizer = null
        try {
            model?.close()
        } catch (t: Throwable) {
            L.e(TAG, "model close failed", t)
        }
        model = null
    }

    /** 解析 Vosk 的 JSON 字符串，取指定字段；任何异常返回空串。 */
    private fun parseField(json: String, key: String): String {
        return try {
            JSONObject(json).optString(key, "")
        } catch (t: Throwable) {
            L.e(TAG, "parse json failed", t)
            ""
        }
    }

    companion object {
        private const val TAG: String = "VoskEngine"
    }
}
