package com.redpacket.alarm.ui

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.redpacket.alarm.util.L

/**
 * 权限桥：通知使用权 / 通知发送权限 / 麦克风权限 / 系统设置页跳转。
 * 「授权态」不缓存，每次实时查（用户可能在系统设置里随时改动）。
 */
object PermissionHelper {

    private const val TAG: String = "Perm"

    /** 是否已获得麦克风权限（直播语音提醒的麦克风模式、以及内部音频捕获都要求它）。 */
    fun hasRecordAudio(ctx: Context): Boolean {
        return try {
            val granted = ContextCompat.checkSelfPermission(
                ctx,
                Manifest.permission.RECORD_AUDIO
            ) == PackageManager.PERMISSION_GRANTED
            granted
        } catch (t: Throwable) {
            L.e(TAG, "hasRecordAudio failed", t)
            false
        }
    }

    /** 是否已获得通知使用权（NotificationListenerService 已被系统绑定）。 */
    fun hasNotificationAccess(ctx: Context): Boolean {
        return try {
            val enabled = NotificationManagerCompat.getEnabledListenerPackages(ctx)
            enabled.contains(ctx.packageName)
        } catch (t: Throwable) {
            L.e(TAG, "hasNotificationAccess failed", t)
            false
        }
    }

    /** 打开系统「通知使用权」列表页；失败则退化到应用详情页。 */
    fun openNotificationListenerSettings(activity: Activity) {
        try {
            val intent = Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            activity.startActivity(intent)
        } catch (t: Throwable) {
            L.e(TAG, "openNotificationListenerSettings failed", t)
            openAppDetailSettings(activity)
        }
    }

    /** 是否允许发通知（Android 13 以下恒为 true）。 */
    fun hasPostNotifications(ctx: Context): Boolean {
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                NotificationManagerCompat.from(ctx).areNotificationsEnabled()
            } else {
                true
            }
        } catch (t: Throwable) {
            L.e(TAG, "hasPostNotifications failed", t)
            true
        }
    }

    /** 打开本 App 的系统应用详情页（关闭电池优化 / 允许自启动的入口）。 */
    fun openAppDetailSettings(ctx: Context) {
        try {
            val intent = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS)
            intent.data = Uri.fromParts("package", ctx.packageName, null)
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            ctx.startActivity(intent)
        } catch (t: Throwable) {
            L.e(TAG, "openAppDetailSettings failed", t)
        }
    }
}
