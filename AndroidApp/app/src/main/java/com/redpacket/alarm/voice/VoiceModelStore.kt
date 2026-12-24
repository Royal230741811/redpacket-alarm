package com.redpacket.alarm.voice

import android.content.Context
import android.content.res.AssetManager
import com.redpacket.alarm.util.L
import java.io.File
import java.io.FileOutputStream
import java.io.IOException

/**
 * Vosk 中文小模型的检查与一次性解压。
 *
 * 为什么不用官方示例自带的解包工具：它要求模型目录里存在 uuid 文件，并且把模型解到
 * 应用外部存储目录；本仓库的 `vosk-model-small-cn-0.22` 既没有 uuid 文件，我们也不
 * 希望写外部存储。所以这里只做一件事：把 `assets/model-cn/` 下的所有文件递归复制到
 * `filesDir/vosk_model/`，成功后才写 `.unpacked_v1` 标记文件，下次直接复用。
 */
object VoiceModelStore {

    private const val TAG: String = "VoiceModel"

    /** assets 下的模型根目录。 */
    private const val ASSET_ROOT: String = "model-cn"

    /** 解压完成标记文件名（放在解压目标目录里）。 */
    private const val MARKER: String = ".unpacked_v1"

    /** 复制缓冲区大小（64KB）。 */
    private const val BUFFER_SIZE: Int = 64 * 1024

    /** 判定「模型在包里」必须同时存在的四个子目录。 */
    private val REQUIRED_DIRS: List<String> = listOf("am", "conf", "graph", "ivector")

    /** isBundled 结果缓存（assets 在运行期不会变）。null = 还没查过。 */
    @Volatile
    private var bundledCache: Boolean? = null

    /** 解压目标目录：`filesDir/vosk_model`（应用私有目录，不碰外部存储）。 */
    fun modelDir(ctx: Context): File = File(ctx.filesDir, "vosk_model")

    /**
     * 模型是否已随 APK 打包（`assets/model-cn` 下同时含 am / conf / graph / ivector）。
     * 任何异常都返回 false（按模型缺失处理，走降级提示）。
     */
    fun isBundled(ctx: Context): Boolean {
        bundledCache?.let { return it }
        val result = try {
            val assets = ctx.applicationContext?.assets ?: ctx.assets
            val children = assets.list(ASSET_ROOT)
            if (children == null || children.isEmpty()) {
                false
            } else {
                REQUIRED_DIRS.all { children.contains(it) }
            }
        } catch (t: Throwable) {
            L.e(TAG, "isBundled failed", t)
            false
        }
        bundledCache = result
        return result
    }

    /**
     * 确保模型已解压到应用私有目录，返回模型目录。
     *
     * · 标记文件 `.unpacked_v1` 存在且目录存在 → 直接返回（幂等，只解压一次）；
     * · 否则清空目标目录 → 递归复制 `assets/model-cn/` 下全部文件 → 全部成功后写标记；
     * · 任何失败：清理半成品目录与标记，抛 [IOException]（下次重新解压）。
     */
    @Synchronized
    @Throws(IOException::class)
    fun ensureUnpacked(ctx: Context): File {
        val target = modelDir(ctx)
        val marker = File(target, MARKER)
        if (target.isDirectory && marker.exists()) {
            return target
        }
        val assets = ctx.applicationContext?.assets ?: ctx.assets
        try {
            deleteRecursively(target)
            if (!target.mkdirs() && !target.isDirectory) {
                throw IOException("cannot create model dir")
            }
            copyAssetTree(assets, ASSET_ROOT, target)
            writeMarker(marker)
            L.d(TAG, "model unpacked")
            return target
        } catch (t: Throwable) {
            try {
                marker.delete()
            } catch (ignored: Throwable) {
                // 标记删不掉也没关系，下面整目录会被删
            }
            try {
                deleteRecursively(target)
            } catch (ignored: Throwable) {
                L.e(TAG, "cleanup half-unpacked dir failed", ignored)
            }
            throw IOException("unpack voice model failed", t)
        }
    }

    // ---------------- 内部实现 ----------------

    /** 递归复制 `assetPath` 目录下的全部内容到 `destDir`（保持目录层级）。 */
    @Throws(IOException::class)
    private fun copyAssetTree(assets: AssetManager, assetPath: String, destDir: File) {
        val children = assets.list(assetPath)
        if (children == null || children.isEmpty()) {
            // assets.list 对单个文件返回空数组/null：把 assetPath 当文件复制
            copyAssetFile(assets, assetPath, destDir)
            return
        }
        for (name in children) {
            if (name.isEmpty()) continue
            val childPath = "$assetPath/$name"
            val grandChildren = try {
                assets.list(childPath)
            } catch (t: Throwable) {
                null
            }
            if (grandChildren == null || grandChildren.isEmpty()) {
                copyAssetFile(assets, childPath, destDir)
            } else {
                val subDir = File(destDir, name)
                if (!subDir.isDirectory && !subDir.mkdirs()) {
                    throw IOException("cannot create dir ${subDir.name}")
                }
                copyAssetTree(assets, childPath, subDir)
            }
        }
    }

    /** 把单个 asset 文件流式复制到 `destDir/<文件名>`。 */
    @Throws(IOException::class)
    private fun copyAssetFile(assets: AssetManager, assetPath: String, destDir: File) {
        val name = assetPath.substringAfterLast('/')
        if (name.isEmpty()) throw IOException("empty asset name")
        val outFile = File(destDir, name)
        var input: java.io.InputStream? = null
        var output: FileOutputStream? = null
        try {
            input = assets.open(assetPath)
            output = FileOutputStream(outFile)
            val buffer = ByteArray(BUFFER_SIZE)
            while (true) {
                val n = input.read(buffer)
                if (n <= 0) break
                output.write(buffer, 0, n)
            }
            output.flush()
        } catch (t: Throwable) {
            throw IOException("copy asset failed: $assetPath", t)
        } finally {
            try {
                output?.close()
            } catch (ignored: Throwable) {
                // 忽略
            }
            try {
                input?.close()
            } catch (ignored: Throwable) {
                // 忽略
            }
        }
    }

    /** 写完成标记（只写一个字节，内容无语义）。 */
    @Throws(IOException::class)
    private fun writeMarker(marker: File) {
        var out: FileOutputStream? = null
        try {
            out = FileOutputStream(marker)
            out.write(1)
            out.flush()
        } catch (t: Throwable) {
            throw IOException("write marker failed", t)
        } finally {
            try {
                out?.close()
            } catch (ignored: Throwable) {
                // 忽略
            }
        }
    }

    /** 递归删除文件/目录（失败不抛，尽量删）。 */
    private fun deleteRecursively(file: File) {
        try {
            if (!file.exists()) return
            if (file.isDirectory) {
                val children = file.listFiles()
                if (children != null) {
                    for (c in children) {
                        deleteRecursively(c)
                    }
                }
            }
            file.delete()
        } catch (t: Throwable) {
            L.e(TAG, "deleteRecursively failed", t)
        }
    }
}
