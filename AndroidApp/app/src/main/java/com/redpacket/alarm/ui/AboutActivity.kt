package com.redpacket.alarm.ui

import android.os.Bundle
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.button.MaterialButton
import com.redpacket.alarm.R
import com.redpacket.alarm.util.L

/**
 * 关于与隐私：静态文案 + 权限清单 + 跳系统应用详情页引导。
 */
class AboutActivity : AppCompatActivity() {

    private lateinit var tvAboutVersion: TextView
    private lateinit var btnAppSettings: MaterialButton

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        try {
            setContentView(R.layout.activity_about)
            tvAboutVersion = findViewById(R.id.tvAboutVersion)
            btnAppSettings = findViewById(R.id.btnAppSettings)
            tvAboutVersion.text = getString(R.string.about_version_fmt, versionName())
            btnAppSettings.setOnClickListener {
                try {
                    PermissionHelper.openAppDetailSettings(this)
                } catch (t: Throwable) {
                    L.e(TAG, "open app detail settings failed", t)
                }
            }
        } catch (t: Throwable) {
            L.e(TAG, "onCreate failed", t)
        }
    }

    /** 读取 versionName；失败返回空串。 */
    private fun versionName(): String {
        return try {
            val info = packageManager.getPackageInfo(packageName, 0)
            info.versionName ?: ""
        } catch (t: Throwable) {
            L.e(TAG, "versionName failed", t)
            ""
        }
    }

    companion object {
        private const val TAG: String = "About"
    }
}
