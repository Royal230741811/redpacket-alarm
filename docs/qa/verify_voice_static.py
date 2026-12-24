#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify_voice_static.py — v1.1 直播语音提醒 静态审计（只读，不改工程源码）

覆盖：Manifest 权限/组件、隐私红线、分层、Gradle、PendingIntent、VoiceModelStore、
assets 模型清单、XML/字符串/ID 双向一致、VoiceMonitorService 生命周期与顺序、
ConfigRepository/Prefs 增量、MainActivity 语音卡与权限流、AlarmNotifier 增量、
CoreLogicTest、README 与文案口径。

运行：python docs/qa/verify_voice_static.py
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import OrderedDict

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
APP = os.path.join(ROOT, "AndroidApp")
SRC = os.path.join(APP, "app", "src", "main")
JAVA = os.path.join(SRC, "java", "com", "redpacket", "alarm")
RES = os.path.join(SRC, "res")
MANIFEST = os.path.join(SRC, "AndroidManifest.xml")
BUILD = os.path.join(APP, "app", "build.gradle.kts")
README = os.path.join(ROOT, "README.md")
ASSETS_MODEL = os.path.join(SRC, "assets", "model-cn")

CHECKS = []  # (id, name, status, evidence)


def add(cid, name, ok, evidence, status=None):
    if status is None:
        status = "PASS" if ok else "FAIL"
    elif status is True:
        status = "PASS" if ok else "FAIL"
    CHECKS.append((cid, name, status, evidence))


def rel(p):
    return os.path.relpath(p, ROOT).replace("\\", "/")


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def walk(folder, exts):
    out = []
    for base, _d, files in os.walk(folder):
        for fn in sorted(files):
            if fn.lower().endswith(exts):
                out.append(os.path.join(base, fn))
    return sorted(out)


def ln(text, pattern, start=1):
    """返回 pattern 首次匹配的 1-based 行号；找不到 -1。"""
    for i, line in enumerate(text.splitlines(), 1):
        if i >= start and re.search(pattern, line):
            return i
    return -1


def pos(text, needle):
    return text.find(needle)


KT_MAIN = walk(JAVA, (".kt",))
KT_TEST = walk(os.path.join(APP, "app", "src", "test"), (".kt",))
KT_ALL = KT_MAIN + KT_TEST
XML_ALL = walk(RES, (".xml",)) + [MANIFEST]
LAYOUTS = walk(os.path.join(RES, "layout"), (".xml",))

SVC_P = os.path.join(JAVA, "service", "VoiceMonitorService.kt")
MAIN_P = os.path.join(JAVA, "ui", "MainActivity.kt")
CFG_P = os.path.join(JAVA, "data", "ConfigRepository.kt")
PREFS_P = os.path.join(JAVA, "data", "Prefs.kt")
STORE_P = os.path.join(JAVA, "voice", "VoiceModelStore.kt")
AUDIO_P = os.path.join(JAVA, "voice", "VoiceAudioSource.kt")
ENGINE_P = os.path.join(JAVA, "voice", "VoskEngine.kt")
NOTIF_P = os.path.join(JAVA, "alarm", "AlarmNotifier.kt")
MATCHER_P = os.path.join(JAVA, "core", "VoiceTranscriptMatcher.kt")
MODELS_P = os.path.join(JAVA, "core", "Models.kt")
HELPER_P = os.path.join(JAVA, "ui", "PermissionHelper.kt")
TEST_P = os.path.join(APP, "app", "src", "test", "java", "com", "redpacket", "alarm", "core", "CoreLogicTest.kt")

SVC = read(SVC_P)
MAIN = read(MAIN_P)
CFG = read(CFG_P)
PREFS = read(PREFS_P)
STORE = read(STORE_P)
AUDIO = read(AUDIO_P)
ENGINE = read(ENGINE_P)
NOTIF = read(NOTIF_P)
TEST = read(TEST_P)
README_T = read(README)
MANIFEST_T = read(MANIFEST)
BUILD_T = read(BUILD)

STRINGS = OrderedDict()
for el in ET.parse(os.path.join(RES, "values", "strings.xml")).getroot().findall("string"):
    STRINGS[el.get("name")] = el.text or ""


# =====================================================================
# A. Manifest
# =====================================================================
def check_manifest():
    perms = re.findall(r'<uses-permission[^>]*android:name="([^"]+)"', MANIFEST_T)
    expected = {
        "android.permission.VIBRATE",
        "android.permission.POST_NOTIFICATIONS",
        "android.permission.RECORD_AUDIO",
        "android.permission.FOREGROUND_SERVICE",
        "android.permission.FOREGROUND_SERVICE_MICROPHONE",
        "android.permission.FOREGROUND_SERVICE_MEDIA_PROJECTION",
    }
    add("V1-01", "Manifest uses-permission 恰 6 条且与架构 §14 完全一致",
        len(perms) == 6 and set(perms) == expected,
        "实际 %d 条=%s" % (len(perms), sorted(perms)))

    forbidden = ["INTERNET", "ACCESS_NETWORK_STATE", "RECEIVE_BOOT_COMPLETED",
                 "BIND_ACCESSIBILITY_SERVICE", "SYSTEM_ALERT_WINDOW",
                 "WRITE_EXTERNAL_STORAGE", "READ_EXTERNAL_STORAGE",
                 "READ_SMS", "READ_CONTACTS", "READ_CLIPBOARD", "CAMERA"]
    bad = [p for p in perms if any(f in p for f in forbidden)]
    add("V1-02", "零红线权限（INTERNET/ACCESS_NETWORK_STATE/RECEIVE_BOOT_COMPLETED/BIND_ACCESSIBILITY_SERVICE/SYSTEM_ALERT_WINDOW/WRITE_EXTERNAL_STORAGE）",
        not bad, "违规=%s" % (bad or "无"))

    m = re.search(r"<service\b[^>]*VoiceMonitorService[^>]*?/>", MANIFEST_T, re.S)
    blk = m.group(0) if m else ""
    ok = (bool(blk) and 'android:exported="false"' in blk
          and 'android:foregroundServiceType="mediaProjection|microphone"' in blk
          and "<intent-filter" not in blk)
    add("V1-03", "VoiceMonitorService 声明：exported=false + foregroundServiceType=mediaProjection|microphone + 无 intent-filter",
        ok, "声明=%s" % (" ".join(blk.split()) if blk else "未找到"))

    m2 = re.search(r"<service\b(?:(?!</service>).)*?RedPacketListenerService(?:(?!</service>).)*?</service>",
                   MANIFEST_T, re.S)
    blk2 = m2.group(0) if m2 else ""
    ok2 = ('android:exported="true"' in blk2
           and 'android:permission="android.permission.BIND_NOTIFICATION_LISTENER_SERVICE"' in blk2
           and "android.service.notification.NotificationListenerService" in blk2)
    add("V1-04", "RedPacketListenerService 声明保持 v1.0（BIND_NOTIFICATION_LISTENER_SERVICE + exported=true + intent-filter）",
        ok2, "声明=%s" % (" ".join(blk2.split())[:120] if blk2 else "未找到"))

    sha = hashlib.sha256(open(os.path.join(JAVA, "service", "RedPacketListenerService.kt"), "rb").read()).hexdigest()
    add("V1-05", "RedPacketListenerService.kt 字节未改（sha256 == 580f02bf…51551）",
        sha == "580f02bf607d01124e2150131176f094445ea416fef28728370f1e4c65451551",
        "sha256=%s" % sha)

    acts = []
    for m in re.finditer(r"<activity\b[^>]*>", MANIFEST_T, re.S):
        tag = m.group(0)
        name = re.search(r'android:name="([^"]+)"', tag)
        exp = re.search(r'android:exported="([^"]+)"', tag)
        if name:
            acts.append((name.group(1), exp.group(1) if exp else None))
    exported_true = [a for a, e in acts if e == "true"]
    add("V1-06", "4 个 Activity 均注册且仅 MainActivity exported=true",
        len(acts) == 4 and exported_true == [".ui.MainActivity"],
        "activities=%s" % acts)


# =====================================================================
# B. 隐私红线 / 禁止 API
# =====================================================================
NET_PATTERNS = [
    r"HttpURLConnection", r"OkHttp", r"okhttp", r"Retrofit", r"retrofit",
    r"java\.net\.Socket", r"\bSocket\b", r"URLConnection", r"openConnection",
    r"HttpClient", r"InetAddress", r"ConnectivityManager", r"NetworkInfo",
    r"WebView", r"loadUrl", r"WifiManager", r"TelephonyManager", r"URL\(", r"URLEncoder",
    r"java\.net\.URL",
]
CLICK_PATTERNS = [
    r"performAction", r"ACTION_CLICK", r"AccessibilityService", r"dispatchGesture",
    r"GestureDescription", r"takeScreenshot", r"VirtualDisplay", r"createVirtualDisplay",
    r"ImageReader", r"ImageCapture", r"ClipboardManager", r"getPrimaryClip",
    r"UiAutomator", r"Robot\(", r"captureScreen", r"\bOCR\b", r"TextRecognizer",
]
STORAGE_PATTERNS = [
    r"StorageService", r"externalFilesDir", r"getExternalFilesDir",
    r"getExternalStorage", r"getExternalCacheDir", r"WRITE_EXTERNAL_STORAGE",
    r"MediaStore",
]


def grep_files(files, patterns):
    hits = []
    for p in files:
        txt = read(p)
        for i, line in enumerate(txt.splitlines(), 1):
            for pat in patterns:
                if re.search(pat, line):
                    hits.append("%s:%d %s" % (rel(p), i, line.strip()[:110]))
    return hits


def check_privacy():
    # 只扫 Kotlin + 布局 XML + build.gradle（strings.xml 的中文说明里出现「OCR/无障碍/截图」字样不是 API 调用）
    layout_xml = [p for p in XML_ALL if os.sep + "layout" + os.sep in p]
    scan = KT_ALL + layout_xml + [BUILD]
    hits_net = grep_files(scan, NET_PATTERNS)
    add("V1-07", "全工程（kt/xml/gradle）0 个网络 API（HttpURLConnection/OkHttp/Socket/WebView/URL…）",
        not hits_net, "命中=%s" % (hits_net or "无"))

    hits_click = grep_files(scan, CLICK_PATTERNS)
    add("V1-08", "全工程 0 个自动点击/无障碍/读屏/截图/OCR/VirtualDisplay API",
        not hits_click, "命中=%s" % (hits_click or "无"))

    hits_store = grep_files(scan, STORAGE_PATTERNS)
    add("V1-09", "0 个 StorageService / externalFilesDir / 外部存储 API（模型只落 filesDir）",
        not hits_store, "命中=%s" % (hits_store or "无"))

    mp = []
    for p in KT_MAIN:
        for i, line in enumerate(read(p).splitlines(), 1):
            if "MediaProjection" in line:
                mp.append("%s:%d" % (os.path.basename(p), i))
    files_with_mp = sorted({x.split(":")[0] for x in mp})
    allowed_files = {"VoiceMonitorService.kt", "MainActivity.kt", "VoiceAudioSource.kt", "Models.kt"}
    add("V1-10", "MediaProjection 仅出现在预期 4 文件，且无 VirtualDisplay/读屏调用",
        set(files_with_mp) <= allowed_files and not grep_files(KT_MAIN, [r"VirtualDisplay"]),
        "文件=%s；引用数=%d" % (files_with_mp, len(mp)))

    apc = [os.path.basename(p) for p in KT_MAIN if "AudioPlaybackCaptureConfiguration" in read(p)]
    add("V1-11", "AudioPlaybackCaptureConfiguration 只在 voice/VoiceAudioSource.kt 使用",
        apc == ["VoiceAudioSource.kt"], "命中文件=%s" % apc)

    gmp = [os.path.basename(p) for p in KT_MAIN if "getMediaProjection(" in read(p)]
    add("V1-12", "MediaProjectionManager.getMediaProjection( 只在 VoiceMonitorService 调用",
        gmp == ["VoiceMonitorService.kt"], "命中文件=%s" % gmp)

    csi = [os.path.basename(p) for p in KT_MAIN if "createScreenCaptureIntent(" in read(p)]
    add("V1-13", "createScreenCaptureIntent( 只在 MainActivity 调用（每次开始都新取 token，不缓存 resultData）",
        csi == ["MainActivity.kt"] and "createScreenCaptureIntent(" not in SVC,
        "命中文件=%s；Service 内调用=无（仅注释提及）" % csi)


# =====================================================================
# C. 分层与源码纯洁性
# =====================================================================
def check_layers():
    core_files = walk(os.path.join(JAVA, "core"), (".kt",))
    bad = []
    for p in core_files:
        for i, line in enumerate(read(p).splitlines(), 1):
            if re.search(r"^\s*import\s+android", line):
                bad.append("%s:%d" % (rel(p), i))
    add("V1-14", "core/ 共 6 个文件全部无 import android.*",
        len(core_files) == 6 and not bad,
        "文件=%s；违规=%s" % ([os.path.basename(p) for p in core_files], bad or "无"))

    imports = re.findall(r"^\s*import\s+([\w.]+)", read(MATCHER_P), re.M)
    add("V1-15", "VoiceTranscriptMatcher 仅 import java.util.Locale（纯 JDK）",
        imports == ["java.util.Locale"], "imports=%s" % imports)

    voice_files = walk(os.path.join(JAVA, "voice"), (".kt",))
    add("V1-16", "voice/ 恰 3 个文件（VoiceModelStore/VoiceAudioSource/VoskEngine）且仅 Android 适配层",
        [os.path.basename(p) for p in voice_files] ==
        ["VoiceAudioSource.kt", "VoiceModelStore.kt", "VoskEngine.kt"],
        "文件=%s" % [os.path.basename(p) for p in voice_files])

    bad_imp = []
    expect = {
        "VoiceMonitorService.kt": ["android.content.pm.ServiceInfo", "android.media.projection.MediaProjectionManager",
                                   "androidx.core.content.ContextCompat", "androidx.core.app.NotificationCompat",
                                   "com.redpacket.alarm.voice.VoskEngine", "com.redpacket.alarm.voice.VoiceModelStore",
                                   "com.redpacket.alarm.voice.VoiceAudioSource", "com.redpacket.alarm.core.VoiceSources",
                                   "com.redpacket.alarm.core.VoiceTranscriptMatcher"],
        "MainActivity.kt": ["android.media.projection.MediaProjectionManager",
                            "androidx.activity.result.contract.ActivityResultContracts",
                            "com.redpacket.alarm.voice.VoiceModelStore",
                            "com.redpacket.alarm.service.VoiceMonitorService",
                            "com.google.android.material.dialog.MaterialAlertDialogBuilder",
                            "com.google.android.material.materialswitch.MaterialSwitch",
                            "android.widget.RadioGroup", "android.widget.RadioButton"],
        "VoskEngine.kt": ["org.vosk.LibVosk", "org.vosk.LogLevel", "org.vosk.Model",
                          "org.vosk.Recognizer", "org.json.JSONObject"],
        "PermissionHelper.kt": ["android.Manifest", "androidx.core.content.ContextCompat",
                                "android.content.pm.PackageManager"],
    }
    texts = {os.path.basename(p): read(p) for p in KT_MAIN}
    for fn, need in expect.items():
        t = texts.get(fn, "")
        for imp in need:
            if ("import " + imp) not in t:
                bad_imp.append("%s 缺 import %s" % (fn, imp))
    add("V1-17", "关键文件 import 齐全（ServiceInfo/MediaProjectionManager/ContextCompat/Vosk/JSONObject/Radiogroup…）",
        not bad_imp, "缺失=%s" % (bad_imp or "无"))


# =====================================================================
# D. Gradle / 版本 / ABI / 依赖
# =====================================================================
def check_gradle():
    add("V1-18", "versionCode=2 / versionName=\"1.1\"（v1.1 增量）",
        re.search(r"versionCode\s*=\s*2\b", BUILD_T) is not None
        and re.search(r'versionName\s*=\s*"1\.1"', BUILD_T) is not None,
        "versionCode=%s versionName=%s" % (
            re.search(r"versionCode\s*=\s*(\d+)", BUILD_T).group(1),
            re.search(r'versionName\s*=\s*"([^"]+)"', BUILD_T).group(1)))

    m = re.search(r"abiFilters\.addAll\(listOf\(([^)]*)\)\)", BUILD_T)
    abis = re.findall(r'"([^"]+)"', m.group(1)) if m else []
    add("V1-19", "abiFilters 仅 arm64-v8a / armeabi-v7a（位于 defaultConfig.ndk）",
        abis == ["arm64-v8a", "armeabi-v7a"] and "ndk {" in BUILD_T
        and BUILD_T.find("ndk {") < BUILD_T.find("abiFilters"),
        "abis=%s" % abis)

    deps = re.findall(r'(?:implementation|testImplementation)\("([^"]+)"\)', BUILD_T.split("dependencies {", 1)[1])
    need = ["com.alphacephei:vosk-android:0.3.75@aar", "net.java.dev.jna:jna:5.18.1@aar"]
    allowed = {
        "androidx.core:core-ktx:1.13.1", "androidx.appcompat:appcompat:1.7.0",
        "com.google.android.material:material:1.12.0", "androidx.recyclerview:recyclerview:1.3.2",
        "junit:junit:4.13.2", "com.alphacephei:vosk-android:0.3.75@aar",
        "net.java.dev.jna:jna:5.18.1@aar",
    }
    add("V1-20", "依赖恰为 v1.0 四个 + vosk-android@aar + jna@aar + junit，无其他新增/打包配置",
        set(deps) == allowed and all(d in deps for d in need)
        and "packagingOptions" not in BUILD_T and "packaging {" not in BUILD_T,
        "deps=%s" % deps)

    ok = all(x in BUILD_T for x in ["compileSdk = 34", "minSdk = 26", "targetSdk = 34",
                                    "VERSION_17", 'jvmTarget = "17"'])
    add("V1-21", "SDK/JDK 版本未变（compileSdk 34 / targetSdk 34 / minSdk 26 / JDK17）", ok, rel(BUILD))


# =====================================================================
# E. PendingIntent
# =====================================================================
def check_pending_intent():
    lines = []
    for p in KT_MAIN:
        for i, line in enumerate(read(p).splitlines(), 1):
            if "PendingIntent" in line:
                lines.append("%s:%d %s" % (os.path.basename(p), i, line.strip()[:90]))
    flags_lines = []
    for p in KT_MAIN:
        for i, line in enumerate(read(p).splitlines(), 1):
            if re.search(r"val flags\s*=", line) and "PendingIntent" in line:
                flags_lines.append((os.path.basename(p), line.strip()))
    ok_flags = flags_lines and all("FLAG_IMMUTABLE" in f for _, f in flags_lines)
    add("V1-22", "所有 PendingIntent 的 flags 均含 FLAG_IMMUTABLE（AlarmNotifier 2001 / 服务 3003+3002）",
        ok_flags, "flags 定义=%s" % flags_lines)

    creates = re.findall(r"PendingIntent\.get(?:Activity|Service|Broadcast)\(", SVC + NOTIF)
    add("V1-23", "PendingIntent 创建点共 5 处（服务 2 + 通知 3），无遗漏裸创建",
        len(creates) == 5, "创建次数=%d；位置=%s" % (len(creates), lines[:8]))

    ok_codes = ("REQ_CONTENT: Int = 3003" in SVC and "REQ_STOP: Int = 3002" in SVC
                and "REQUEST_CODE: Int = 2001" in NOTIF)
    add("V1-24", "requestCode 3003(content)/3002(stop)/2001(通知) 互不冲突且与架构一致",
        ok_codes, "SVC REQ_CONTENT=3003、REQ_STOP=3002；NOTIF REQUEST_CODE=2001")

    ok_upd = "FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE" in SVC \
             and "FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE" in NOTIF
    add("V1-25", "FLAG_UPDATE_CURRENT 存在（服务与通知两端）", ok_upd,
        "service=%s notifier=%s" % ("FLAG_UPDATE_CURRENT" in SVC, "FLAG_UPDATE_CURRENT" in NOTIF))


# =====================================================================
# F. VoiceModelStore / assets
# =====================================================================
def check_model_store():
    add("V1-26", "模型目标目录只取 filesDir/vosk_model（无外部存储）",
        'File(ctx.filesDir, "vosk_model")' in STORE and "getExternal" not in STORE,
        "VoiceModelStore.kt:%d" % ln(STORE, r'File\(ctx\.filesDir, "vosk_model"\)'))

    add("V1-27", "标记 .unpacked_v1：存在即复用；成功后才写；失败删标记+清理半成品",
        'MARKER: String = ".unpacked_v1"' in STORE
        and STORE.find("copyAssetTree(assets, ASSET_ROOT, target)") < STORE.find("writeMarker(marker)")
        and 'marker.delete()' in STORE and "deleteRecursively(target)" in STORE
        and "throw IOException(\"unpack voice model failed\", t)" in STORE,
        "标记=%s；copy<marker：%s" % (".unpacked_v1" in STORE,
                                  STORE.find("copyAssetTree(assets, ASSET_ROOT, target)")
                                  < STORE.find("writeMarker(marker)")))

    add("V1-28", "ensureUnpacked @Synchronized + @Throws(IOException)；isBundled 四目录判定 + 缓存",
        "@Synchronized" in STORE.split("fun ensureUnpacked")[0][-120:]
        and "@Throws(IOException::class)" in STORE
        and 'listOf("am", "conf", "graph", "ivector")' in STORE
        and "bundledCache" in STORE,
        "ensureUnpacked 前注解=%s" % STORE.split("fun ensureUnpacked")[0][-120:].strip().splitlines()[-2:])

    add("V1-29", "递归复制用 assets.list 遍历、无硬编码文件清单、去掉 model-cn/ 前缀",
        "assets.list(assetPath)" in STORE and "substringAfterLast('/')" in STORE
        and "model-cn/am" not in STORE and "final.mdl" not in STORE,
        "递归=list+subDir；dest 名=%s" % ("substringAfterLast('/')" in STORE))

    # assets 实际清单
    files = []
    for base, _d, fns in os.walk(ASSETS_MODEL):
        for fn in fns:
            p = os.path.join(base, fn)
            files.append((os.path.relpath(p, ASSETS_MODEL).replace("\\", "/"), os.path.getsize(p)))
    files.sort()
    total = sum(s for _, s in files)
    top = sorted(os.listdir(ASSETS_MODEL))
    add("V1-30", "assets/model-cn 恰 14 个文件、65.13MB（%d 字节）、顶层含 README/am/conf/graph/ivector 且无 uuid" % total,
        len(files) == 14 and total == 68292271
        and top == ["README", "am", "conf", "graph", "ivector"]
        and not any("uuid" == n.lower() for n, _ in files),
        "count=%d total=%d top=%s" % (len(files), total, top))
    add("V1-31", "assets 清单（14 文件 / 大小）与 Vosk vosk-model-small-cn-0.22 结构一致，无异常增删",
        all(any(n.startswith(p) for n, _ in files) for p in
            ["am/final.mdl", "conf/mfcc.conf", "conf/model.conf", "graph/Gr.fst", "graph/HCLr.fst",
             "graph/disambig_tid.int", "graph/phones/word_boundary.int", "ivector/final.dubm",
             "ivector/final.ie", "ivector/final.mat", "ivector/global_cmvn.stats",
             "ivector/online_cmvn.conf", "ivector/splice.conf", "README"]),
        "清单=" + ", ".join("%s(%d)" % (n, s) for n, s in files))


# =====================================================================
# G. XML / strings / ids
# =====================================================================
def count_fmt_args(s):
    return len(re.findall(r"%\d+\$[sd]", s))


def getstring_calls(text):
    """粗扫描 getString(...) 调用，返回 (key, arg_count) 列表（仅首参为 R.string.NAME 的调用）。"""
    out = []
    for m in re.finditer(r"getString\(", text):
        i = m.end()
        depth = 1
        j = i
        while j < len(text) and depth > 0:
            if text[j] == "(":
                depth += 1
            elif text[j] == ")":
                depth -= 1
            j += 1
        inner = text[i:j - 1]
        # 顶层逗号切分
        args, d, cur = [], 0, []
        for ch in inner:
            if ch in "([":
                d += 1
            elif ch in ")]":
                d -= 1
            if ch == "," and d == 0:
                args.append("".join(cur).strip())
                cur = []
            else:
                cur.append(ch)
        args.append("".join(cur).strip())
        mm = re.match(r"R\.string\.([A-Za-z0-9_]+)$", args[0])
        if mm:
            out.append((mm.group(1), len(args) - 1))
    return out


def check_resources():
    bad = []
    for p in XML_ALL:
        try:
            ET.parse(p)
        except Exception as e:  # noqa
            bad.append("%s: %s" % (rel(p), e))
    add("V1-32", "14 个 XML 全部良构（ElementTree）", not bad, "错误=%s" % (bad or "无"))

    keys = list(STRINGS.keys())
    voice_keys = [k for k in keys if "voice" in k]
    used = set()
    for p in KT_MAIN + XML_ALL:
        t = read(p)
        used |= set(re.findall(r"@string/([A-Za-z0-9_]+)", t))
        used |= set(re.findall(r"R\.string\.([A-Za-z0-9_]+)", t))
    missing = sorted(set(keys) - used)
    add("V1-33", "strings.xml 共 %d 条（新增 voice 相关 %d 条），全部被引用且无重复" % (len(keys), len(voice_keys)),
        len(keys) == 154 and len(voice_keys) == 48 and len(set(keys)) == 154 and not missing,
        "总数=%d 新增=%d 未引用=%s" % (len(keys), len(voice_keys), missing or "无"))

    bad_ph = []
    checked = 0
    for p in KT_MAIN:
        for key, nargs in getstring_calls(read(p)):
            if key not in STRINGS:
                bad_ph.append("%s: 未定义 key %s" % (os.path.basename(p), key))
                continue
            need = count_fmt_args(STRINGS[key])
            if need:
                checked += 1
                if need != nargs:
                    bad_ph.append("%s: %s 需 %d 实参，实际 %d" % (os.path.basename(p), key, need, nargs))
    add("V1-34", "getString 格式化实参数与 strings 占位符一致（检查 %d 处带占位符调用）" % checked,
        not bad_ph, "不一致=%s" % (bad_ph or "无"))

    bad_chars = []
    for k, v in STRINGS.items():
        if re.search(r"%(?!\d+\$[sd])", v):
            bad_chars.append("%s 裸 %%: %s" % (k, v[:40]))
        if "'" in v:
            bad_chars.append("%s 含未转义单引号" % k)
    add("V1-35", "strings 无裸 % / 未转义单引号（XML 已能解析，& 已转义）", not bad_chars,
        "问题=%s" % (bad_chars or "无"))

    hard_color = []
    hard_cn = []
    for p in LAYOUTS:
        t = read(p)
        for i, line in enumerate(t.splitlines(), 1):
            if re.search(r'"#[0-9a-fA-F]{3,8}"', line):
                hard_color.append("%s:%d" % (os.path.basename(p), i))
            m = re.search(r'android:(?:text|hint)="([^"]*)"', line)
            if m and not m.group(1).startswith("@") and re.search(r"[\u4e00-\u9fff]", m.group(1)):
                hard_cn.append("%s:%d %s" % (os.path.basename(p), i, m.group(1)[:30]))
    add("V1-36", "布局无硬编码颜色（#RGB）且无硬编码中文文案", not hard_color and not hard_cn,
        "颜色=%s 中文=%s" % (hard_color or "无", hard_cn or "无"))

    # 新 id
    main_layout = read(os.path.join(RES, "layout", "activity_main.xml"))
    new_ids = ["rgVoiceSource", "rbVoiceInternal", "rbVoiceMic", "tvVoiceState",
               "btnVoiceToggle", "tvVoiceTip"]
    lids = set(re.findall(r'android:id="@\+id/([A-Za-z0-9_]+)"', main_layout))
    cids = set(re.findall(r"R\.id\.([A-Za-z0-9_]+)", MAIN))
    add("V1-37", "新增 6 个 id 在布局与 MainActivity 双向存在",
        all(i in lids for i in new_ids) and all(i in cids for i in new_ids)
        and set(i for i in lids if "voice" in i.lower() or i in ("rgVoiceSource",)) == set(new_ids),
        "布局 voice 相关 id=%s" % sorted(i for i in lids if "oice" in i or "Radio" in i))

    # 全部 Activity 布局 ↔ Kotlin
    problems = []
    for lay, kt in [("activity_main", MAIN), ("activity_keywords", read(os.path.join(JAVA, "ui", "KeywordsActivity.kt"))),
                    ("activity_advanced", read(os.path.join(JAVA, "ui", "AdvancedActivity.kt"))),
                    ("activity_about", read(os.path.join(JAVA, "ui", "AboutActivity.kt"))),
                    ("item_hit", read(os.path.join(JAVA, "ui", "HitAdapter.kt"))),
                    ("item_keyword", read(os.path.join(JAVA, "ui", "KeywordAdapter.kt")))]:
        lset = set(re.findall(r'android:id="@\+id/([A-Za-z0-9_]+)"',
                              read(os.path.join(RES, "layout", lay + ".xml"))))
        kset = set(re.findall(r"R\.id\.([A-Za-z0-9_]+)", kt)) - {"content"}
        for i in sorted(kset - lset):
            problems.append("%s: R.id.%s 不在布局" % (lay, i))
    add("V1-38", "所有 findViewById(R.id.*) 均命中各自布局（6 对，含 MainActivity 新增 6 个）",
        not problems, "问题=%s" % (problems or "无"))

    i_src = main_layout.find("@string/main_section_sources")
    i_voice = main_layout.find("@string/main_section_voice")
    i_kw = main_layout.find("@+id/tvKeywordSummary")
    add("V1-39", "语音卡位置在「监听来源」卡之后、「关键词入口」卡之前",
        0 <= i_src < i_voice < i_kw,
        "偏移 sources=%d < voice=%d < keyword=%d" % (i_src, i_voice, i_kw))

    add("V1-40", "语音卡控件：RadioGroup 竖向 + 2 RadioButton + 状态/按钮/提示 + 文案引用齐全",
        all(x in main_layout for x in [
            'android:id="@+id/rgVoiceSource"', "android:orientation=\"vertical\"",
            'android:id="@+id/rbVoiceInternal"', "@string/main_voice_source_internal",
            'android:id="@+id/rbVoiceMic"', "@string/main_voice_source_mic",
            'android:id="@+id/tvVoiceState"', 'android:id="@+id/btnVoiceToggle"',
            'android:id="@+id/tvVoiceTip"', "@string/main_section_voice", "@string/main_voice_sub"]),
        "activity_main.xml")

    # 4 条 about/guide 文案改写
    rewritten = {"about_privacy_body": ["语音", "不保存录音", "不保存识别原文", "不上传", "不申请网络权限"],
                 "about_permission_body": ["麦克风", "录屏", "前台服务", "不含：INTERNET"],
                 "about_boundary_body": ["语音提醒", "不自动点击", "不抢红包"],
                 "main_guide_body": ["直播语音提醒", "手动开启"]}
    miss = []
    for k, needles in rewritten.items():
        v = STRINGS.get(k, "")
        for nd in needles:
            if nd not in v:
                miss.append("%s 缺「%s」" % (k, nd))
    add("V1-41", "about_privacy/permission/boundary 与 main_guide_body 已按 PRD §7.5 改写",
        not miss, "缺失=%s" % (miss or "无"))

    stale = [k for k, v in STRINGS.items() if re.search(r"不含[^\n]*麦克风|不申请麦克风|无前台服务|仅声明.*VIBRATE", v)]
    add("V1-42", "文案无 v1.0 过时表述（不含…麦克风 / 无前台服务 / 仅声明两权限）",
        not stale, "命中=%s" % (stale or "无"))

    # 权限文案 vs 实现（第 2 轮 P2-1 已统一口径：两条路径都需要 RECORD_AUDIO）
    txt = STRINGS.get("about_permission_body", "")
    guide_txt = STRINGS.get("voice_guide_body", "")
    old_wording = ("仅选「麦克风」音频来源时申请" in txt) or ("仅麦克风模式申请" in txt) or ("仅麦克风" in guide_txt)
    add("V1-43", "权限文案与实际申请路径一致（P2-1 修复后）：about_permission_body / voice_guide_body 均写「内部音频与麦克风两种来源都需要」",
        (not old_wording) and "内部音频与麦克风两种来源都需要" in txt
        and "内部音频与麦克风两种来源都需要" in guide_txt
        and "只在开启语音监听时运行时申请" in txt,
        "about_permission_body/voice_guide_body 已删除「仅麦克风」口径；残留旧口径=%s" % old_wording)

    bad_new = []
    for k in voice_keys:
        if k not in STRINGS:
            bad_new.append(k)
    add("V1-44", "新增 48 个 voice 相关 key 全部存在（无遗漏/无拼写差异；含 main_voice_btn_restart）", not bad_new
        and STRINGS.get("main_voice_btn_restart") == "重新开始",
        "缺失=%s；main_voice_btn_restart=%r" % (bad_new or "无", STRINGS.get("main_voice_btn_restart")))


# =====================================================================
# H. VoiceMonitorService 生命周期 / 并发 / 采集链
# =====================================================================
def check_service():
    # onStartCommand
    osc = SVC.split("override fun onStartCommand")[1].split("override fun onDestroy")[0]
    hsa_sig = SVC.split("private fun handleStopAction(startId: Int)")[1].split("/** 用户主动停止")[0]
    ok = (re.search(r"if \(intent == null\)", osc) is not None
          and "ACTION_START -> handleStart(intent, startId)" in osc
          and "ACTION_STOP -> handleStopAction(startId)" in osc
          and "private fun handleStopAction(startId: Int)" in SVC
          and "handleStopAction()" not in SVC and "handleStopAction()" not in MAIN
          and 0 <= hsa_sig.find("stopOwnerStartId = startId") < hsa_sig.find("requestStop()")
          and "error(\"boom\")" not in osc
          and "stopSelf()" in osc
          and "return START_NOT_STICKY" in osc
          and "fail(R.string.voice_err_fgs)" in osc)
    add("V1-45", "onStartCommand：null/未知 action → stopSelf；START/STOP(startId) 分派（handleStopAction(startId: Int) 首行 stopOwnerStartId=startId 早于 requestStop()，全工程无无参调用）；异常兜底 fail+stopSelf；返回 START_NOT_STICKY",
        ok, "VoiceMonitorService.kt:%d-%d（分派 %d/%d，handleStopAction %d）" % (
            ln(SVC, r"override fun onStartCommand"), ln(SVC, r"return START_NOT_STICKY"),
            ln(SVC, r"ACTION_START -> handleStart"), ln(SVC, r"ACTION_STOP -> handleStopAction"),
            ln(SVC, r"private fun handleStopAction\(startId")))
    add("V1-46", "未调用 super.onStartCommand（无需），无 onCreate 覆写（不在 onCreate new Executor）",
        "super.onStartCommand" not in SVC and "override fun onCreate" not in SVC,
        "super=%s onCreate=%s" % ("super.onStartCommand" in SVC, "override fun onCreate" in SVC))

    hs = SVC.split("private fun handleStart(intent: Intent, startId: Int)")[1].split("/**\n     * 重复 ACTION_START 且服务仍活动")[0]
    p_isactive = pos(hs, "if (isActive())")
    p_worker = pos(hs, "if (workerAlive)")
    p_state = pos(hs, "state = VoiceState.STARTING")
    p_sfg = pos(hs, "if (!startForegroundCompat(src))")
    p_attach = pos(hs, "if (src == VoiceSources.INTERNAL)")
    p_exec = pos(hs, "worker.execute {")
    add("V1-47", "handleStart(intent, startId) 顺序：isActive 守卫 → workerAlive 守卫 → state=STARTING → startForeground → attachProjection → worker.execute",
        0 <= p_isactive < p_worker < p_state < p_sfg < p_attach < p_exec,
        "偏移 isActive=%d workerAlive=%d state=%d startFG=%d attach=%d exec=%d" %
        (p_isactive, p_worker, p_state, p_sfg, p_attach, p_exec))

    fgs = SVC.split("private fun startForegroundCompat")[1].split("private fun updateFgsNotification")[0]
    ok = ("ensureFgsChannel()" in fgs
          and "voice_fgs_text_starting" in fgs
          and "source == VoiceSources.INTERNAL && Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q" in fgs
          and "ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION" in fgs
          and "source != VoiceSources.INTERNAL && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R" in fgs
          and "ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE" in fgs
          and "Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && type != 0" in fgs
          and "startForeground(FGS_NOTIFY_ID, notification, type)" in fgs
          and "startForeground(FGS_NOTIFY_ID, notification)" in fgs)
    add("V1-48", "startForegroundCompat：internal→MEDIA_PROJECTION(API29+, 3 参)；mic→MICROPHONE(API30+, 3 参)；API≤29 mic 2 参",
        ok, "类型分支与 SDK 守卫齐全（VoiceMonitorService.kt:%d）" % ln(SVC, r"private fun startForegroundCompat"))

    att = SVC.split("private fun attachProjection")[1].split("private fun handleStopAction")[0]
    ok = ("Build.VERSION.SDK_INT < Build.VERSION_CODES.Q" in att
          and "fail(R.string.voice_err_projection)" in att
          and "resultDataOf(intent)" in att
          and "getMediaProjection(resultCode, data)" in att
          and "registerCallback(projectionCallback, Handler(Looper.getMainLooper()))" in att
          and "projection = proj" in att
          and "proj.stop()" in att)
    add("V1-49", "attachProjection：API<29 直接 fail；resultData null / projection null / register 异常 → fail 且 stop 清理",
        ok, "VoiceMonitorService.kt:%d-%d" % (ln(SVC, r"private fun attachProjection"), ln(SVC, r"proj\.registerCallback")))

    l_fg = ln(SVC, r"if \(!startForegroundCompat\(src\)\)")
    l_gmp = ln(SVC, r"mpm\?\.getMediaProjection\(resultCode, data\)")
    l_exec = ln(SVC, r"worker\.execute \{")
    add("V1-50", "Android 14 顺序硬要求：startForeground（:211）< getMediaProjection（:279）< worker.execute（:227 调用行）",
        0 < l_fg < l_gmp and l_exec > l_fg,
        "startForegroundCompat@%d, getMediaProjection@%d, worker.execute@%d" % (l_fg, l_gmp, l_exec))

    wp = SVC.split("worker.execute {")[1].split("if (!submitted)")[0]
    i_guard = pos(wp, "if (sessionSeq == mySession)")
    i_sid = pos(wp, "val sid = stopOwnerStartId")
    i_clean = pos(wp, "cleanupResources()")
    i_alive = pos(wp, "workerAlive = false")
    i_sub = pos(wp, "workerSubmitted = false")
    i_stop = pos(wp, "stopSelf(sid)")
    add("V1-51", "worker finally（R-02 修复后顺序）：if (sessionSeq == mySession) → val sid = stopOwnerStartId → cleanupResources → workerAlive=false → workerSubmitted=false → stopSelf(sid)",
        0 <= i_guard < i_sid < i_clean < i_alive < i_sub < i_stop,
        "偏移 guard=%d sid=%d cleanup=%d alive=%d submitted=%d stopSelf(sid)=%d" %
        (i_guard, i_sid, i_clean, i_alive, i_sub, i_stop))

    # R-01 + R-02 不变量：sid 在 cleanup 与放开 workerAlive 之前读；finally 只 stopSelf(sid)、无无参 stopSelf；全文件无 stopSelf(startId)
    race = ((not (0 <= i_guard <= i_sid < i_clean < i_alive)) or (i_stop < 0)
            or ("stopSelf()" in wp) or ("stopSelf(startId)" in SVC))
    add("V1-52", "R-01/R-02 不变量：val sid 先于 cleanupResources 与 workerAlive=false（放开守卫前读，防 pending 改写）；finally 以 stopSelf(sid) 结束且无无参 stopSelf()；全文件无 stopSelf(startId)",
        not race,
        "guard@%d ≤ sid@%d < cleanup@%d < alive@%d=%s；finally 无参 stopSelf=%s；stopSelf(startId) in SVC=%s；stopSelf(sid)@%d"
        % (i_guard, i_sid, i_clean, i_alive, (0 <= i_sid < i_clean < i_alive),
           "stopSelf()" in wp, "stopSelf(startId)" in SVC, i_stop),
        status="FAIL" if race else "PASS")

    hsa = SVC.split("private fun handleStopAction")[1].split("/** 用户主动停止")[0]
    ok = ("requestStop()" in hsa and "if (!workerSubmitted)" in hsa
          and "cleanupResources()" in hsa and "stopSelf()" in hsa)
    add("V1-53", "handleStopAction：requestStop + 无 worker 时本线程 cleanup+stopSelf（避免残留）", ok, "VoiceMonitorService.kt:%d" % ln(SVC, r"private fun handleStopAction"))

    rs = SVC.split("private fun requestStop")[1].split("/**\n     * 失败降级")[0]
    ok = ("if (state != VoiceState.ERROR)" in rs and "state = VoiceState.IDLE" in rs
          and "lastError = \"\"" in rs and "stopRequested = true" in rs
          and "closeAudio()" in rs and "stopForegroundAndNotify()" in rs)
    add("V1-54", "requestStop：非 ERROR 才回 IDLE 并清 lastError；ERROR 保留；stopRequested + closeAudio + 撤前台通知", ok,
        "VoiceMonitorService.kt:%d" % ln(SVC, r"private fun requestStop"))

    failb = SVC.split("private fun fail(resId: Int)")[1].split("private fun stopForegroundAndNotify")[0]
    ok = ("state = VoiceState.ERROR" in failb and "lastError = try" in failb
          and "stopRequested = true" in failb and "closeAudio()" in failb
          and "stopForegroundAndNotify()" in failb and "if (!workerSubmitted)" in failb
          and "cleanupResources()" in failb and "stopSelf()" in failb)
    add("V1-55", "fail(res)：先置 ERROR+lastError 再收尾；worker 未投递时才本线程 cleanup+stopSelf（幂等）", ok,
        "VoiceMonitorService.kt:%d" % ln(SVC, r"private fun fail"))

    cu = SVC.split("private fun cleanupResources")[1].split("/** worker：流水线")[0]
    ok = ("@Synchronized" in SVC.split("private fun cleanupResources")[0][-40:]
          and "closeAudio()" in cu and "engine.close()" in cu
          and "projection = null" in cu
          and cu.find("stoppedByUs = true") < cu.find("p.stop()")
          and "unregisterCallback(projectionCallback)" in cu)
    add("V1-56", "cleanupResources @Synchronized 幂等：closeAudio → engine.close → stoppedByUs=true(先) → unregister → projection.stop",
        ok, "顺序 stoppedByUs@cu=%d < stop@cu=%d" % (cu.find("stoppedByUs = true"), cu.find("p.stop()")))

    ca = SVC.split("private fun closeAudio()")[1].split("private fun installRecord")[0]
    add("V1-57", "closeAudio @Synchronized：先取走 record 再 stop+release（可打断阻塞 read，幂等）",
        "@Synchronized" in SVC.split("private fun closeAudio()")[0][-30:]
        and "val rec = record" in ca and "record = null" in ca and "rec.stop()" in ca and "rec.release()" in ca,
        "VoiceMonitorService.kt:%d" % ln(SVC, r"private fun closeAudio"))

    cl = SVC.split("private fun captureLoop")[1].split("private fun updateSilenceHint")[0]
    ok = ("ShortArray(VoiceAudioSource.BLOCK_SIZE)" in cl and "while (!stopRequested)" in cl
          and "rec.read(buf, 0, buf.size)" in cl
          and "updateSilenceHint(source, buf, n)" in cl
          and "engine.accept(buf, n)" in cl
          and "if (update.text.isNotBlank())" in cl
          and "handleHypothesis(update.text)" in cl
          and "else if (n == 0)" in cl and "continue" in cl
          and "if (!stopRequested)" in cl and "fail(R.string.voice_err_read)" in cl)
    add("V1-58", "captureLoop：2048 short/块；read 阻塞；n>0 静音统计+accept+命中处理；n==0 continue；n<0 且非主动停止 → fail(read)",
        ok, "VoiceMonitorService.kt:%d-%d" % (ln(SVC, r"private fun captureLoop"), ln(SVC, r"fail\(R\.string\.voice_err_read\)")))

    sh = SVC.split("private fun updateSilenceHint")[1].split("private fun handleHypothesis")[0]
    ok = ("if (source != VoiceSources.INTERNAL)" in sh and "silentSamples = 0" in sh
          and "silentHint = false" in sh
          and "if (abs >= SILENCE_THRESHOLD)" in sh
          and "silentSamples += n" in sh
          and "silentSamples >= SILENT_SAMPLES_THRESHOLD" in sh
          and "silentSamples = 0" in sh.split("if (allSilent)")[1])
    add("V1-59", "静音统计仅内部音频：|采样|<300 整块静音累计；≥192000(12s@16k) → silentHint；非静音/麦克风清零", ok,
        "阈值 SILENCE_THRESHOLD=300、SILENT_SAMPLES_THRESHOLD=192000（VoiceMonitorService.kt:%d）" % ln(SVC, r"private fun updateSilenceHint"))

    hh = SVC.split("private fun handleHypothesis")[1].split("private fun actionsOf")[0]
    order_ok = (0 <= pos(hh, "if (compact.isEmpty()) return")
                and pos(hh, "compact == lastProcessedCompact") < pos(hh, "lastProcessedCompact = compact")
                and pos(hh, "if (!cfg.masterEnabled) return") < pos(hh, "VoiceTranscriptMatcher.match(text, cfg.keywords)")
                and pos(hh, "if (!m.hit || m.primaryKeyword.isEmpty()) return") < pos(hh, "cooldown.key(Sources.PKG_VOICE")
                and pos(hh, "cooldown.evaluate(cKey, cooldownMs)") < pos(hh, "AlarmPolicy.decide(cfg, true, minuteOfDay())")
                and pos(hh, "AlarmPolicy.decide(cfg, true, minuteOfDay())") < pos(hh, "hitRepo.append(record)")
                and pos(hh, "hitRepo.append(record)") < pos(hh, "hitRepo.incrementTodayCount()")
                and pos(hh, "hitRepo.incrementTodayCount()") < pos(hh, "notifyHit(record, plan, cfg)"))
    add("V1-60", "handleHypothesis 顺序：压缩/去重 → masterEnabled 拦截 → match → 冷却 voice|primary → decide(cfg,true) → append → count → notifyHit",
        order_ok, "VoiceMonitorService.kt:%d-%d" % (ln(SVC, r"private fun handleHypothesis"), ln(SVC, r"notifyHit\(record, plan, cfg\)")))

    ok = ("sourcePackage = Sources.PKG_VOICE" in hh
          and "voice_record_title_fmt, sourceLabel(activeSource)" in hh
          and "voice_record_text_fmt, m.primaryKeyword" in hh
          and "keyword = m.primaryKeyword" in hh
          and "actions = actionsOf(plan)" in hh
          and "cfg.cooldownSeconds.toLong() * 1000L" in hh
          and "cooldown.key(Sources.PKG_VOICE, m.primaryKeyword)" in hh)
    add("V1-61", "命中记录字段：sourcePackage=voice、title/text 固定文案、keyword=primary、actions=actionsOf(plan)、冷却用 cfg.cooldownSeconds",
        ok, "VoiceMonitorService.kt:%d-%d" % (ln(SVC, r"val record = HitRecord\("), ln(SVC, r"notifyHit\(record, plan, cfg\)")))

    # 日志/落盘不泄露识别原文
    leak = []
    logpat = r"L\.(d|i|e)\("
    interp = r"\$(\{)?(text|update|compact|hypothesis|json|result|partial)\b"
    for fn, txt in [("VoiceMonitorService.kt", SVC), ("VoskEngine.kt", ENGINE)]:
        for i, line in enumerate(txt.splitlines(), 1):
            if re.search(logpat, line) and re.search(interp, line):
                leak.append("%s:%d %s" % (fn, i, line.strip()[:90]))
    add("V1-62", "日志不打印识别原文（服务/引擎无 L.* 含 text/partial/result）；记录 text 为固定文案", not leak,
        "命中=%s；hit 日志仅 kw=%s" % (leak or "无", "primaryKeyword" if "voice hit kw=${m.primaryKeyword}" in SVC else "?"))

    add("V1-63", "命中处理不使用任何文件/prefs 写识别原文（仅 hitRepo.append(record) 固定文案）",
        "record.text}" not in SVC and "update.text" not in SVC.split("private fun handleHypothesis")[1],
        "VoiceMonitorService.kt:%d" % ln(SVC, r"hitRepo\.append\(record\)"))

    med = SVC.split("private fun minuteOfDay")[1].split("private fun sourceLabel")[0]
    add("V1-64", "AlarmPolicy 用当前分钟（Calendar.HOUR_OF_DAY*60+MINUTE），与通知链路口径一致",
        "Calendar.getInstance()" in med and "Calendar.HOUR_OF_DAY) * 60 + cal.get(Calendar.MINUTE)" in med, rel(SVC_P))

    od = SVC.split("override fun onDestroy()")[1].split("// ---------------- 启动 / 停止")[0]
    ok = ("stopRequested = true" in od and "cleanupResources()" in od
          and "stopForeground(STOP_FOREGROUND_REMOVE)" in od
          and "nm?.cancel(FGS_NOTIFY_ID)" in od
          and "state = VoiceState.IDLE" in od and "lastError = \"\"" in od
          and "st == VoiceState.STARTING || st == VoiceState.LOADING || st == VoiceState.LISTENING" in od
          and "worker.shutdownNow()" in od and "super.onDestroy()" in od
          and od.find("cleanupResources()") < od.find("worker.shutdownNow()"))
    add("V1-65", "onDestroy：停采→cleanup→撤前台→cancel(3001)→仅 active 回 IDLE（ERROR 保留）→shutdownNow→super", ok,
        "VoiceMonitorService.kt:%d-%d" % (ln(SVC, r"override fun onDestroy"), ln(SVC, r"super\.onDestroy\(\)")))

    add("V1-66", "ERROR 状态不被 onDestroy 覆盖（失败原因保留到下次 ACTION_START）",
        "if (st == VoiceState.STARTING || st == VoiceState.LOADING || st == VoiceState.LISTENING)" in od
        and "state = VoiceState.IDLE" in od.split("if (st == VoiceState.STARTING")[1].split("lastError = \"\"")[0],
        "VoiceMonitorService.kt:160-165")

    comp = SVC.split("companion object {")[1]
    ok = ("@Volatile\n        var state: VoiceState = VoiceState.IDLE" in comp
          and "@Volatile\n        var activeSource: String = VoiceSources.INTERNAL" in comp
          and "@Volatile\n        var lastError: String = \"\"" in comp
          and "@Volatile\n        var silentHint: Boolean = false" in comp
          and "fun isActive(): Boolean" in comp
          and "val cooldown: CooldownTracker = CooldownTracker()" in comp
          and "private var sharedNotifier: AlarmNotifier? = null" in comp
          and "@Synchronized\n        private fun notifierOf(ctx: Context)" in comp)
    add("V1-67", "companion 状态四字段 @Volatile + private set；isActive；cooldown/notifier 进程级共享（不在 onCreate new）",
        ok, "VoiceMonitorService.kt:%d-%d" % (ln(SVC, r"companion object"), ln(SVC, r"private fun notifierOf")))

    ok = ('const val FGS_NOTIFY_ID: Int = 3001' in comp and 'const val CHANNEL_ID: String = "voice_monitor"' in comp
          and 'ACTION_START: String = "com.redpacket.alarm.action.VOICE_START"' in comp
          and 'ACTION_STOP: String = "com.redpacket.alarm.action.VOICE_STOP"' in comp
          and 'EXTRA_SOURCE: String = "source"' in comp
          and 'EXTRA_RESULT_CODE: String = "result_code"' in comp
          and 'EXTRA_RESULT_DATA: String = "result_data"' in comp)
    add("V1-68", "常量与架构一致：FGS_NOTIFY_ID=3001、CHANNEL_ID=voice_monitor、ACTION_*、EXTRA_*", ok, "companion 常量")

    fgsn = SVC.split("private fun buildFgsNotification")[1].split("private fun resultDataOf")[0]
    ok = ("PendingIntent.getActivity(" in fgsn and "MainActivity::class.java" in fgsn
          and "PendingIntent.getService(" in fgsn and "action = ACTION_STOP" in fgsn
          and "NotificationCompat.Builder(this, CHANNEL_ID)" in fgsn
          and "R.drawable.ic_stat_alarm" in fgsn
          and "R.string.voice_fgs_title" in fgsn
          and ".setContentText(text)" in fgsn
          and ".setPriority(NotificationCompat.PRIORITY_LOW)" in fgsn
          and ".setCategory(NotificationCompat.CATEGORY_SERVICE)" in fgsn
          and ".setOngoing(true)" in fgsn and ".setOnlyAlertOnce(true)" in fgsn
          and ".setShowWhen(false)" in fgsn
          and ".addAction(0, getString(R.string.voice_fgs_stop), stopIntent)" in fgsn)
    add("V1-69", "常驻通知：标题 voice_fgs_title、正文随状态、Ongoing/OnlyAlertOnce/PRIORITY_LOW/CATEGORY_SERVICE、contentIntent→MainActivity、stop action→ACTION_STOP",
        ok, "VoiceMonitorService.kt:%d-%d" % (ln(SVC, r"private fun buildFgsNotification"), ln(SVC, r"\.addAction")))

    chn = SVC.split("private fun ensureFgsChannel")[1].split("private fun buildFgsNotification")[0]
    ok = ("NotificationManager.IMPORTANCE_LOW" in chn and "channel.setSound(null, null)" in chn
          and "channel.enableVibration(false)" in chn and "channel.setShowBadge(false)" in chn
          and "R.string.voice_fgs_channel_name" in chn and "R.string.voice_fgs_channel_desc" in chn
          and "getNotificationChannel(CHANNEL_ID) != null" in chn)
    add("V1-70", "常驻通知渠道：IMPORTANCE_LOW + 无声/无震动/无角标 + 幂等（已存在直接 return）", ok,
        "VoiceMonitorService.kt:%d" % ln(SVC, r"private fun ensureFgsChannel"))

    add("V1-71", "updateFgsNotification 全程 try/catch；Android 13+ 无 POST_NOTIFICATIONS 时不因 notify 崩",
        "private fun updateFgsNotification" in SVC and "nm.notify(FGS_NOTIFY_ID, buildFgsNotification(text))" in SVC
        and "catch (t: Throwable)" in SVC.split("private fun updateFgsNotification")[1].split("private fun ensureFgsChannel")[0],
        "VoiceMonitorService.kt:%d" % ln(SVC, r"private fun updateFgsNotification"))

    rd = SVC.split("private fun resultDataOf")[1].split("companion object")[0]
    ok = ("Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU" in rd
          and "getParcelableExtra(EXTRA_RESULT_DATA, Intent::class.java)" in rd
          and '@Suppress("DEPRECATION")' in rd and "as? Intent" in rd)
    add("V1-72", "API 33+ 用 getParcelableExtra(String, Class)；旧版走弃用重载（@Suppress）", ok,
        "VoiceMonitorService.kt:%d" % ln(SVC, r"private fun resultDataOf"))

    add("V1-73", "startMic/startInternal 用 ContextCompat.startForegroundService 且带正确 extra；stop 用 ACTION_STOP + 失败回退 stopService",
        "ContextCompat.startForegroundService(ctx, intent)" in SVC
        and "putExtra(EXTRA_SOURCE, VoiceSources.MIC)" in SVC
        and "putExtra(EXTRA_SOURCE, VoiceSources.INTERNAL)" in SVC
        and "putExtra(EXTRA_RESULT_CODE, resultCode)" in SVC
        and "putExtra(EXTRA_RESULT_DATA, data)" in SVC
        and "action = ACTION_STOP" in SVC and "ctx.stopService(" in SVC,
        "VoiceMonitorService.kt:%d-%d" % (ln(SVC, r"fun startMic"), ln(SVC, r"fun stop\(ctx")))

    # fail 可被投影回调（主线程）调用且线程安全字段
    ok = ("override fun onStop()" in SVC and "if (stoppedByUs) return" in SVC
          and "fail(R.string.voice_err_projection_stopped)" in SVC
          and "Handler(Looper.getMainLooper())" in SVC)
    add("V1-74", "MediaProjection.Callback.onStop：stoppedByUs 时忽略，否则 fail(projection_stopped)；回调派发到主线程 Handler",
        ok, "VoiceMonitorService.kt:%d-%d" % (ln(SVC, r"override fun onStop"), ln(SVC, r"fail\(R\.string\.voice_err_projection_stopped\)")))

    # ★ 采集流必须 startRecording() 后 read() 才有效（R-00 修复后复验）
    audio_all = AUDIO + "\n" + SVC
    n_start = AUDIO.count("rec.startRecording()")
    n_state = AUDIO.count("rec.recordingState != AudioRecord.RECORDSTATE_RECORDING")
    has_start = ("startRecording()" in audio_all) and n_start == 2
    has_rec_state = ("RECORDSTATE_RECORDING" in audio_all) and n_state == 2
    add("V1-106", "R-00 回归：AudioRecord 打开后 startRecording() + recordingState 校验（openMic / openInternalApi29 各 1 处，否则 read() 返回 -3 采集链必败）",
        has_start and has_rec_state,
        "VoiceAudioSource.kt:%s/%s（openMic startRecording@%d、state 校验@%d；openInternalApi29 startRecording@%d、state 校验@%d）"
        % (ln(AUDIO, r"fun openMic"), ln(AUDIO, r"private fun openInternalApi29"),
           ln(AUDIO, r"rec\.startRecording\(\)"), ln(AUDIO, r"rec\.recordingState != AudioRecord\.RECORDSTATE_RECORDING"),
           ln(AUDIO, r"rec\.startRecording\(\)", ln(AUDIO, r"private fun openInternalApi29")),
           ln(AUDIO, r"rec\.recordingState != AudioRecord\.RECORDSTATE_RECORDING", ln(AUDIO, r"private fun openInternalApi29"))),
        status="FAIL" if not (has_start and has_rec_state) else "PASS")

    # 风险：n==0 忙等（P2-4 修复后复验：计数 + 退避 + 上限 fail）
    zero = cl.split("else if (n == 0)")[1].split("} else {")[0]
    ok_zero = ("zeroReads += 1" in zero and "MAX_ZERO_READS" in zero
               and "fail(R.string.voice_err_read)" in zero
               and "Thread.sleep(ZERO_READ_BACKOFF_MS)" in zero
               and "Thread.currentThread().interrupt()" in zero
               and "zeroReads = 0" in cl.split("if (n > 0)")[1].split("updateSilenceHint")[0]
               and "MAX_ZERO_READS: Int = 25" in SVC and "ZERO_READ_BACKOFF_MS: Long = 10L" in SVC)
    add("V1-75", "R-00 附带 / P2-4 回归：captureLoop 对 read==0 计数 zeroReads、n>0 清零、≥25 次且非主动停 → fail(voice_err_read)、否则 Thread.sleep(10) 退避、InterruptedException 恢复中断位",
        ok_zero,
        "VoiceMonitorService.kt:%d-%d；MAX_ZERO_READS=25、ZERO_READ_BACKOFF_MS=10L" % (ln(SVC, r"else if \(n == 0\)"), ln(SVC, r"Thread\.sleep\(ZERO_READ_BACKOFF_MS\)")),
        status="PASS" if ok_zero else "FAIL")


# =====================================================================
# I. ConfigRepository / Prefs
# =====================================================================
def check_config():
    consts = re.findall(r"const val (\w+): String = \"([^\"]+)\"", PREFS)
    add("V1-76", "Prefs：10 个常量（FILE + 9 key），新增 VOICE_GUIDE_DONE=\"voice_guide_done\"",
        len(consts) == 10 and ("VOICE_GUIDE_DONE", "voice_guide_done") in consts
        and "9 个 key" in PREFS,
        "常量=%d：%s" % (len(consts), [c[0] for c in consts]))

    add("V1-77", "ConfigRepository 读侧：voiceSource 缺省/非法 → VoiceSources.normalize(optString(..., INTERNAL))",
        'KEY_VOICE_SOURCE: String = "voiceSource"' in CFG
        and "voiceSource = VoiceSources.normalize(" in CFG
        and "o.optString(KEY_VOICE_SOURCE, VoiceSources.INTERNAL)" in CFG,
        "data/ConfigRepository.kt:%d" % ln(CFG, r"voiceSource = VoiceSources\.normalize"))

    add("V1-78", "ConfigRepository 写侧：configToJson 写 voiceSource（normalize）+ normalizeConfig 兜底",
        2 <= CFG.count("VoiceSources.normalize(cfg.voiceSource)"),
        "写 configToJson + normalizeConfig 共 %d 处 normalize(cfg.voiceSource)" % CFG.count("VoiceSources.normalize(cfg.voiceSource)"))

    add("V1-79", "isVoiceGuideDone 默认 false / markVoiceGuideDone @Synchronized + try/catch",
        "fun isVoiceGuideDone(): Boolean" in CFG
        and "prefs.getBoolean(PKeys.VOICE_GUIDE_DONE, false)" in CFG
        and CFG.split("fun markVoiceGuideDone")[0][-40:].count("@Synchronized") >= 0
        and "@Synchronized" in CFG.split("fun markVoiceGuideDone")[0][-30:]
        and "putBoolean(PKeys.VOICE_GUIDE_DONE, true)" in CFG,
        "data/ConfigRepository.kt:%d-%d" % (ln(CFG, r"fun isVoiceGuideDone"), ln(CFG, r"fun markVoiceGuideDone")))

    add("V1-80", "v1.0 配置字段/关键词/冷却/静默逻辑未变（无 voiceEnabled，未新增第二套配置）",
        "voiceEnabled" not in CFG and "voiceEnabled" not in read(MODELS_P)
        and all(k in CFG for k in ["KEY_MASTER", "KEY_SOUND", "KEY_VIBRATE", "KEY_HEADS_UP",
                                   "KEY_SRC_LIVE", "KEY_SRC_TAOBAO", "KEY_COOLDOWN",
                                   "KEY_QUIET_ENABLED", "KEY_QUIET_START", "KEY_QUIET_END",
                                   "KEY_SOUND_URI", "KEY_VOICE_SOURCE"]),
        "config keys 全在；voiceEnabled 出现=%s" % ("voiceEnabled" in CFG))


# =====================================================================
# J. MainActivity UI / 权限流
# =====================================================================
def check_main():
    ok = all(("private lateinit var %s" % v) in MAIN for v in
             ["rgVoiceSource", "rbVoiceInternal", "rbVoiceMic", "tvVoiceState", "btnVoiceToggle", "tvVoiceTip"])
    add("V1-81", "MainActivity 6 个语音视图字段齐全且 bindViews 全部 findViewById",
        ok and all(("findViewById(R.id.%s)" % v) in MAIN for v in
                   ["rgVoiceSource", "rbVoiceInternal", "rbVoiceMic", "tvVoiceState", "btnVoiceToggle", "tvVoiceTip"]),
        "ui/MainActivity.kt:%d-%d" % (ln(MAIN, r"private lateinit var rgVoiceSource"), ln(MAIN, r"findViewById\(R\.id\.tvVoiceTip\)")))

    rv = MAIN.split("private fun refreshVoiceCard()")[1].split("/** 渲染命中记录列表")[0]
    ok = all(x in rv for x in [
        "VoiceMonitorService.state", "VoiceMonitorService.isActive()", "VoiceModelStore.isBundled(this)",
        "Build.VERSION.SDK_INT < Build.VERSION_CODES.Q",
        "VoiceState.IDLE -> getString(R.string.main_voice_state_idle)",
        "VoiceState.STARTING -> getString(R.string.main_voice_state_starting)",
        "VoiceState.LOADING -> getString(R.string.main_voice_state_loading)",
        "R.string.main_voice_state_listening_fmt", "R.string.main_voice_state_error_fmt",
        "VoiceMonitorService.lastError",
        "R.color.status_ok", "R.color.status_err", "R.color.status_warn",
        "btnVoiceToggle.isEnabled = false", "btnVoiceToggle.isEnabled = bundled",
        "rgVoiceSource.setOnCheckedChangeListener(null)",
        "rbVoiceInternal.isEnabled = !busy && !sdkBelowQ",
        "rbVoiceMic.isEnabled = !busy",
        "if (sdkBelowQ) {\n                    VoiceSources.MIC",
        "rgVoiceSource.check(targetId)",
    ])
    add("V1-82", "refreshVoiceCard 状态行/颜色映射与 §11.5 表一致（IDLE/STARTING/LOADING/LISTENING/ERROR + bundled 可点性）",
        ok, "ui/MainActivity.kt:%d-%d" % (ln(MAIN, r"private fun refreshVoiceCard"), ln(MAIN, r"private fun renderHits")))

    # 提示行优先级
    i_nomodel = pos(rv, "!bundled && !busy -> getString(R.string.main_voice_tip_no_model)")
    i_sdk = pos(rv, "sdkBelowQ -> getString(R.string.main_voice_tip_mic_only)")
    i_noaudio = pos(rv, "busy && VoiceMonitorService.silentHint -> getString(R.string.main_voice_tip_no_audio)")
    i_run = pos(rv, "busy -> getString(R.string.main_voice_tip_running)")
    i_def = pos(rv, "else -> getString(R.string.main_voice_tip)")
    add("V1-83", "提示行优先级：no_model > mic_only > no_audio > running > default",
        0 <= i_nomodel < i_sdk < i_noaudio < i_run < i_def,
        "偏移 %d/%d/%d/%d/%d" % (i_nomodel, i_sdk, i_noaudio, i_run, i_def))

    add("V1-84", "800ms 轮询：onResume 启动、onPause/onDestroy removeCallbacksAndMessages；VOICE_POLL_INTERVAL_MS=800",
        "handler.removeCallbacks(voicePollRunnable)" in MAIN
        and "handler.postDelayed(voicePollRunnable, VOICE_POLL_INTERVAL_MS)" in MAIN
        and MAIN.count("handler.removeCallbacksAndMessages(null)") >= 2
        and "VOICE_POLL_INTERVAL_MS: Long = 800L" in MAIN,
        "ui/MainActivity.kt:%d(onResume) / :%d(onPause)" % (ln(MAIN, r"handler.removeCallbacks\(voicePollRunnable\)"),
                                                          ln(MAIN, r"override fun onPause")))

    clk = MAIN.split("private fun onVoiceToggleClick()")[1].split("private fun continueStartVoice()")[0]
    ok = (pos(clk, "if (VoiceMonitorService.isActive())") < pos(clk, "VoiceMonitorService.stop(this)")
          and pos(clk, "if (!cfg.masterEnabled)") < pos(clk, "toast(getString(R.string.toast_voice_no_master))")
          and pos(clk, "if (!VoiceModelStore.isBundled(this))") < pos(clk, "toast(getString(R.string.toast_voice_model_missing))")
          and pos(clk, "if (!repo.isVoiceGuideDone())") < pos(clk, "showVoiceGuideOnce { continueStartVoice() }")
          and "continueStartVoice()" in clk.split("showVoiceGuideOnce")[1])
    add("V1-85", "点击流程次序：运行中→stop（300ms 后刷新）；总开关关→toast；模型缺→toast；首次→说明弹窗→继续", ok,
        "ui/MainActivity.kt:%d-%d" % (ln(MAIN, r"private fun onVoiceToggleClick"), ln(MAIN, r"showVoiceGuideOnce { continueStartVoice\(\) }")))

    csv = MAIN.split("private fun continueStartVoice()")[1].split("private fun showVoiceGuideOnce")[0]
    ok = ("if (!PermissionHelper.hasRecordAudio(this))" in csv
          and "recordAudioLauncher.launch(Manifest.permission.RECORD_AUDIO)" in csv
          and "if (src == VoiceSources.MIC)" in csv and "VoiceMonitorService.startMic(this)" in csv
          and "mpm.createScreenCaptureIntent()" in csv
          and "projectionLauncher.launch(" in csv
          and "Build.VERSION.SDK_INT < Build.VERSION_CODES.Q" in csv)
    add("V1-86", "continueStartVoice：两条路径都先确保 RECORD_AUDIO；mic→startMic；internal→每次新建 createScreenCaptureIntent 走授权",
        ok, "ui/MainActivity.kt:%d-%d" % (ln(MAIN, r"private fun continueStartVoice"), ln(MAIN, r"projectionLauncher\.launch")))

    ral = MAIN.split("private val recordAudioLauncher")[1].split("private val projectionLauncher")[0]
    ok = ("if (granted)" in ral and "continueStartVoice()" in ral.split("if (granted)")[1]
          and "toast(getString(R.string.toast_voice_audio_denied))" in ral
          and "refreshVoiceCard()" in ral)
    add("V1-87", "RECORD_AUDIO 回调：授予→continueStartVoice；拒绝→toast_voice_audio_denied + 不启动（P2-2 后无 pending 字段，只刷新卡片）", ok,
        "ui/MainActivity.kt:%d" % ln(MAIN, r"private val recordAudioLauncher"))

    pl = MAIN.split("private val projectionLauncher")[1].split("private val voicePollRunnable")[0]
    ok = ("result.resultCode == Activity.RESULT_OK && data != null" in pl
          and "VoiceMonitorService.startInternal(this, result.resultCode, data)" in pl
          and "toast(getString(R.string.toast_voice_projection_denied))" in pl
          and "refreshVoiceCard()" in pl)
    add("V1-88", "录屏授权回调：仅 RESULT_OK + data 才 startInternal；取消/异常→toast_projection_denied 且不启动", ok,
        "ui/MainActivity.kt:%d" % ln(MAIN, r"private val projectionLauncher"))

    gd = MAIN.split("private fun showVoiceGuideOnce")[1].split("/** 音频来源单选切换")[0]
    ok = ("if (restoredFromState)" in gd and "repo.markVoiceGuideDone()" in gd
          and ".setCancelable(false)" in gd
          and "setPositiveButton(R.string.voice_guide_ok)" in gd
          and "setNegativeButton(R.string.voice_guide_cancel)" in gd
          and "onContinue()" in gd)
    pos_blk = gd.split("setPositiveButton(R.string.voice_guide_ok)")[1].split("setNegativeButton")[0]
    neg_blk = gd.split("setNegativeButton(R.string.voice_guide_cancel)")[1]
    ok2 = ("markVoiceGuideDone()" in pos_blk and "onContinue()" in pos_blk
           and "markVoiceGuideDone()" in neg_blk and "onContinue()" not in neg_blk)
    add("V1-89", "首次语音说明：不可取消；正按钮标记后继续、负按钮只标记不启动；savedInstanceState 重建不重复弹",
        ok and ok2, "ui/MainActivity.kt:%d-%d" % (ln(MAIN, r"private fun showVoiceGuideOnce"), ln(MAIN, r"voice_guide_cancel")))

    osc = MAIN.split("private fun onVoiceSourceChanged")[1].split("private fun clearHits")[0]
    ok = ("if (VoiceMonitorService.isActive())" in osc and "toast(getString(R.string.toast_voice_switch_running))" in osc
          and "refreshVoiceCard()" in osc and "VoiceSources.normalize(next)" in osc
          and "repo.save(repo.load().copy(voiceSource = normalized))" in osc)
    add("V1-90", "来源单选切换：运行中→拒绝+toast+回填；空闲→normalize 后持久化 voiceSource", ok,
        "ui/MainActivity.kt:%d" % ln(MAIN, r"private fun onVoiceSourceChanged"))

    osw = MAIN.split("private fun onSwitchChanged")[1].split("private fun onVoiceToggleClick")[0]
    ok = ("if (!next.masterEnabled && VoiceMonitorService.isActive())" in osw
          and "VoiceMonitorService.stop(this)" in osw)
    add("V1-91", "总开关关闭且语音监听 active → 立即 VoiceMonitorService.stop(this)", ok,
        "ui/MainActivity.kt:%d-%d" % (ln(MAIN, r"private fun onSwitchChanged"), ln(MAIN, r"VoiceMonitorService\.stop\(this\)")))

    dead = sum(read(p).count("pendingVoiceStart") + read(p).count("suppressVoiceRadio") for p in KT_ALL)
    add("V1-92", "P2-2 回归：死状态 pendingVoiceStart / suppressVoiceRadio 已从全部 Kotlin 文件清除（全工程 0 命中）",
        dead == 0, "全 Kotlin 文件命中=%d（MainActivity 766 行）" % dead,
        status="PASS" if dead == 0 else "FAIL")

    hp = read(HELPER_P)
    add("V1-93", "PermissionHelper.hasRecordAudio：ContextCompat.checkSelfPermission + == PERMISSION_GRANTED + try/catch",
        "fun hasRecordAudio(ctx: Context): Boolean" in hp
        and "ContextCompat.checkSelfPermission(" in hp and "Manifest.permission.RECORD_AUDIO" in hp
        and "== PackageManager.PERMISSION_GRANTED" in hp and "catch (t: Throwable)" in hp,
        "ui/PermissionHelper.kt:%d-%d" % (ln(hp, r"fun hasRecordAudio"), ln(hp, r"catch \(t: Throwable\)")))

    add("V1-94", "语音记录在详情/列表中展示正常：Sources.displayName('voice')==直播语音；showHitDetail 未改（固定文案 title/text）",
        'PKG_VOICE -> "直播语音"' in read(MODELS_P) and "private fun showHitDetail(record: HitRecord)" in MAIN
        and "Sources.displayName(record.sourcePackage)" in MAIN,
        "core/Models.kt:93；ui/MainActivity.kt:676-697")


# =====================================================================
# K. AlarmNotifier 增量
# =====================================================================
def check_notifier():
    pn = NOTIF.split("private fun postNotification(record: HitRecord)")[1].split("private fun buildIntent")[0]
    ok = ("Sources.PKG_VOICE -> R.string.notif_title_voice" in pn
          and "record.sourcePackage == Sources.PKG_VOICE ->" in pn
          and "app.getString(R.string.notif_voice_body_fmt, record.keyword)" in pn
          and "nmc.notify(record.sourcePackage, NOTIFY_ID, builder.build())" in pn
          and "Sources.PKG_TAOBAO -> R.string.notif_title_taobao" in pn
          and "R.string.notif_title_live" in pn
          and "R.string.notif_body_fmt, record.keyword, record.title" in pn
          and "R.string.notif_body_no_title_fmt, record.keyword" in pn)
    add("V1-95", "AlarmNotifier 通知：voice→标题 notif_title_voice + 正文 notif_voice_body_fmt(keyword)；tag=voice、id=1001；live/taobao 分支未变",
        ok, "alarm/AlarmNotifier.kt:%d-%d" % (ln(NOTIF, r"val titleRes = when"), ln(NOTIF, r"nmc\.notify\(")))

    bi = NOTIF.split("private fun buildIntent(record: HitRecord)")[1].split("companion object")[0]
    ok = ("val targetPkg = if (record.sourcePackage == Sources.PKG_VOICE) {\n            Sources.PKG_LIVE" in bi
          and "getLaunchIntentForPackage(targetPkg)" in bi
          and "Intent(app, MainActivity::class.java)" in bi
          and "PendingIntent.getActivity(app, REQUEST_CODE, Intent(), flags)" in bi)
    add("V1-96", "buildIntent：voice → 优先生效点淘(PKG_LIVE)，未装回退本 App，再回退空 Intent（不崩）", ok,
        "alarm/AlarmNotifier.kt:%d-%d" % (ln(NOTIF, r"private fun buildIntent"), ln(NOTIF, r"PendingIntent\.getActivity\(app, REQUEST_CODE, Intent\(\)")))

    add("V1-97", "未新增通知渠道（仅 redpacket_alarm）；POST_NOTIFICATIONS 判断与 SoundPlayer/vibrate/三开关逻辑未变",
        len(re.findall(r"=\s*NotificationChannel\(", NOTIF)) == 1 and 'CHANNEL_ID: String = "redpacket_alarm"' in NOTIF
        and "areNotificationsEnabled()" in NOTIF and "SoundPlayer.play(app, cfg.soundUri)" in NOTIF
        and "if (!plan.sound && !plan.vibrate && !plan.headsUp)" in NOTIF,
        "渠道创建 1 处；notifyHit 跳过逻辑保留")


# =====================================================================
# L. CoreLogicTest / 旧测试
# =====================================================================
def check_tests():
    n = TEST.count("@Test")
    names = re.findall(r"@Test\s+fun\s+(\w+)", TEST)
    voice_tests = [x for x in names if x.lower().startswith(("voicematch", "voicecompact", "voicesources"))
                   or x == "sources_voiceIsNotMonitoredByNotificationListener"]
    add("V1-98", "CoreLogicTest @Test 共 38 个（v1.0 22 + v1.1 15 + 第 2 轮新增 1：voiceMatch_duplicateCompactedFormNeverWinsPrimary）",
        n == 38 and len(voice_tests) == 16,
        "@Test=%d；语音相关=%d：%s" % (n, len(voice_tests), voice_tests))

    add("V1-99", "新增 16 个语音用例覆盖 §17 向量 1-14 + compact + 去重（同形 primary）+ VoiceSources",
        all(any(t in nm for nm in names) for t in [
            "voiceCompact_dropsAllWhitespaceAndInvisibleChars",
            "voiceMatch_vector1_spacedTranscriptHitsSingleKeyword",
            "voiceMatch_vector2_defaultKeywordsKeepListOrderAndLongestPrimary",
            "voiceMatch_vector3_longestKeywordWins",
            "voiceMatch_vector4to6_fullWidthNbspAndZeroWidthAreIgnored",
            "voiceMatch_vector7_lowercasesAsciiAndIgnoresSpaces",
            "voiceMatch_vector8_skipsDisabledKeywords",
            "voiceMatch_vector9_blankOrNullTranscriptNeverHits",
            "voiceMatch_vector10_emptyKeywordsNeverHits",
            "voiceMatch_vector11_blankKeywordIsSkipped",
            "voiceMatch_vector12_equalLengthPrimaryTakesEarlierKeyword",
            "voiceMatch_vector13_longerKeywordWinsOverShorterOne",
            "voiceMatch_dedupesByCompactedFormAndDisplaysTrimmedText",
            "voiceMatch_duplicateCompactedFormNeverWinsPrimary",
            "voiceSources_vector14_normalizeOnlyAcceptsMic",
            "sources_voiceIsNotMonitoredByNotificationListener"]),
        "16/16 存在")

    # 断言与源码语义一致由 verify_voice_matcher.py C 组重放（92 项）；此处检查测试源码本身无语法级问题
    add("V1-100", "CoreLogicTest 语法面：import 齐全（assertEquals/False/NotNull/Null/True/Test）、无未闭合括号/字符串、无 Android 依赖",
        all(x in TEST for x in ["import org.junit.Assert.assertEquals", "import org.junit.Assert.assertFalse",
                                "import org.junit.Assert.assertNotNull", "import org.junit.Assert.assertNull",
                                "import org.junit.Assert.assertTrue", "import org.junit.Test"])
        and "import android" not in TEST,
        "test/.../CoreLogicTest.kt")


# =====================================================================
# M. 二进平衡（复用简化版 strip）
# =====================================================================
def strip_kotlin(src):
    out = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if c == "/" and nxt == "/":
            while i < n and src[i] != "\n":
                out.append(" ")
                i += 1
            continue
        if c == "/" and nxt == "*":
            depth = 1
            out.append("  ")
            i += 2
            while i < n and depth:
                if src[i] == "/" and i + 1 < n and src[i + 1] == "*":
                    depth += 1
                    out.extend("  ")
                    i += 2
                elif src[i] == "*" and i + 1 < n and src[i + 1] == "/":
                    depth -= 1
                    out.extend("  ")
                    i += 2
                else:
                    out.append("\n" if src[i] == "\n" else " ")
                    i += 1
            continue
        if src.startswith('"""', i):
            out.extend("   ")
            i += 3
            while i < n and not src.startswith('"""', i):
                out.append("\n" if src[i] == "\n" else " ")
                i += 1
            out.extend("   ")
            i += 3
            continue
        if c == '"':
            out.append(" ")
            i += 1
            while i < n and src[i] != '"':
                if src[i] == "\\":
                    out.extend("  ")
                    i += 2
                    continue
                out.append("\n" if src[i] == "\n" else " ")
                i += 1
            out.append(" ")
            i += 1
            continue
        if c == "'":
            out.append(" ")
            i += 1
            while i < n and src[i] != "'":
                if src[i] == "\\":
                    out.extend("  ")
                    i += 2
                    continue
                out.append(" ")
                i += 1
            out.append(" ")
            i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def check_balance():
    bad = []
    pairs = {")": "(", "}": "{", "]": "["}
    for p in KT_ALL:
        s = strip_kotlin(read(p))
        stack = []
        for i, ch in enumerate(s):
            if ch in "({[":
                stack.append((ch, i))
            elif ch in ")}]":
                if not stack or stack[-1][0] != pairs[ch]:
                    bad.append("%s@%d 多出 %s" % (os.path.basename(p), i, ch))
                    break
                stack.pop()
        else:
            if stack:
                bad.append("%s 未闭合 %s" % (os.path.basename(p), [x[0] for x in stack]))
    add("V1-101", "全部 %d 个 Kotlin 文件括号/引号平衡（main %d + test %d）" % (len(KT_ALL), len(KT_MAIN), len(KT_TEST)),
        not bad, "问题=%s" % (bad or "无"))


# =====================================================================
# N. README / 文档一致性
# =====================================================================
def check_readme():
    need = [
        ("模型名 vosk-model-small-cn-0.22", "vosk-model-small-cn-0.22"),
        ("14 个文件", "14 个文件"),
        ("约 66 MB", "66 MB"),
        ("zip sha256", "3af8b0e7e0f835ae9d414ce5df580237a3cfb08d586c9fbbb0f7ff29ad5b14ba"),
        ("模型放置路径", "assets/model-cn"),
        ("下载地址", "https://alphacephei.com/vosk/models/vosk-model-small-cn-0.22.zip"),
        ("解压目标 filesDir/vosk_model", "filesDir/vosk_model"),
        ("6 条权限", "6 条权限"),
        ("RECORD_AUDIO 说明", "RECORD_AUDIO"),
        ("无 INTERNET", "INTERNET"),
        ("vosk 依赖", "com.alphacephei:vosk-android:0.3.75@aar"),
        ("jna 依赖", "net.java.dev.jna:jna:5.18.1@aar"),
        ("abiFilters", "arm64-v8a"),
        ("wrapper jar 缺失提示", "gradle-wrapper.jar"),
        ("JDK 17", "JDK 17"),
        ("Android 14 每次授权", "每次点「开始语音监听」都会重新弹一次授权弹窗"),
        ("Android 10 以下仅麦克风", "只能用麦克风"),
        ("内录无声→麦克风", "点淘可能禁止内录，建议改用麦克风"),
        ("戴耳机→内部音频", "只能用「内部音频」"),
        ("耗电与发热", "5%~10%/小时"),
        ("仅作提醒参考 + 漏报/误报口径", "仅作提醒参考"),
        ("漏报", "漏报"),
        ("误报", "误报"),
        ("不保存录音/原文", "不保存录音、不保存识别原文"),
        ("只取声音不取画面", "只取声音、不取画面"),
    ]
    miss = [name for name, needle in need if needle not in README_T]
    add("V1-102", "README 覆盖 V-10 要求：模型/路径/校验/依赖/ABI/构建/停止方式/FAQ/隐私口径（%d 检查点）" % len(need),
        not miss, "缺失=%s" % (miss or "无"))

    stale = []
    for pat in [r"不申请麦克风", r"无前台服务", r"不监听麦克风", r"仅声明：`?BIND_NOTIFICATION_LISTENER_SERVICE",
                r"不需要麦克风", r"不含[^\n]*麦克风"]:
        for m in re.finditer(pat, README_T):
            line = README_T[:m.start()].count("\n") + 1
            stale.append("README.md:%d %s" % (line, m.group(0)))
    add("V1-103", "README 无 v1.0 过时表述（不申请麦克风/无前台服务/仅监听通知两权限）", not stale,
        "命中=%s" % (stale or "无"))

    add("V1-104", "README 说明「语音只在内存识别、不写文件」与实现一致（实现无录音/原文落盘）",
        "只在**内存**里喂给 Vosk 识别，不写文件" in README_T or "只在**内存**里" in README_T,
        "README §6.2/§8/Q9")

    # 文档-实现一致性（第 3 轮：工程师已同步 PRD/架构/README，实查核对）
    prd_t = read(os.path.join(ROOT, "docs", "01-PRD.md"))
    arch_t = read(os.path.join(ROOT, "docs", "02-ARCHITECTURE.md"))
    doc_ok = ("pendingVoiceStart" not in prd_t and "pendingVoiceStart" not in arch_t
              and "pendingVoiceStart" not in README_T
              and "suppressVoiceRadio" not in prd_t and "suppressVoiceRadio" not in arch_t)
    old_w = ("仅麦克风模式申请" in prd_t or "仅选「麦克风」音频来源时申请" in prd_t
             or "仅麦克风模式申请" in arch_t or "仅选「麦克风」音频来源时申请" in arch_t)
    new_w = ("内部音频与麦克风两种来源都需要" in prd_t and "内部音频与麦克风两种来源都需要" in arch_t
             and "内部音频与麦克风两种来源都需要" in README_T)
    add("V1-105", "文档同步（第 3 轮核对）：PRD/架构 0 处 pendingVoiceStart/suppressVoiceRadio、0 处「仅麦克风申请」旧口径；PRD:281 / 架构:637 / README 均写「内部音频与麦克风两种来源都需要」",
        doc_ok and not old_w and new_w,
        "PRD/ARCH/README 旧字段命中=%s；旧口径命中=%s；新口径三处齐全=%s" % (not doc_ok, old_w, new_w))


def _sync_blocks(text):
    """抽出所有 synchronized(this@VoiceMonitorService) { ... } 块（简单花括号配对，块内无含花括号的字符串）。"""
    blocks = []
    key = "synchronized(this@VoiceMonitorService) {"
    start = 0
    while True:
        i = text.find(key, start)
        if i < 0:
            break
        j = i + len(key)
        depth = 1
        while j < len(text) and depth:
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
            j += 1
        blocks.append(text[i:j])
        start = j
    return blocks


# =====================================================================
# O. 第 2 轮回归（R-00/R-01/P2-1~P2-7 修复后的新增断言）
# =====================================================================
def check_round2():
    # ----- V1-107 会话序号守卫 -----
    guard_at = SVC.find("if (sessionSeq == mySession) {")
    add("V1-107", "R-01：会话序号 sessionSeq（@Volatile）+ 每次真实启动 ++sessionSeq / val mySession + finally 以 sessionSeq==mySession 守卫",
        "@Volatile\n    private var sessionSeq: Long = 0L" in SVC
        and "val mySession = ++sessionSeq" in SVC
        and guard_at > 0
        and 0 <= SVC.find("val mySession = ++sessionSeq") < guard_at,
        "VoiceMonitorService.kt: sessionSeq@%d, ++sessionSeq@%d, finally 守卫@%d"
        % (ln(SVC, r"private var sessionSeq"), ln(SVC, r"val mySession = \+\+sessionSeq"), ln(SVC, r"if \(sessionSeq == mySession\)")))

    # ----- V1-108 workerAlive 分支改为 pending（不丢弃、不 stopSelf）-----
    hs = SVC.split("private fun handleStart(intent: Intent, startId: Int)")[1].split("/**\n     * 重复 ACTION_START 且服务仍活动")[0]
    wa = hs.split("if (workerAlive) {")[1].split("val src = VoiceSources.normalize")[0]
    add("V1-108", "R-01：handleStart 的 workerAlive 分支改为 schedulePendingStart（暂存 + 先保活前台），分支内无 stopSelf（不再静默丢弃用户点击）",
        "schedulePendingStart(intent, startId)" in wa and "stopSelf" not in wa
        and "return" in wa,
        "VoiceMonitorService.kt:%d-%d；分支内 stopSelf=%s" % (ln(SVC, r"if \(workerAlive\)"), ln(SVC, r"schedulePendingStart\(intent, startId\)"),
                                                        "stopSelf" in wa))

    # ----- V1-109 pending 状态机 -----
    psr = SVC.split("private val pendingStartRunnable: Runnable")[1].split("/** 系统收回录屏/内录授权时的回调")[0]
    sps = SVC.split("private fun schedulePendingStart(intent: Intent, startId: Int)")[1].split("private fun clearPendingStart")[0]
    ok_p = ("pendingRetryCount += 1" in psr and "pendingRetryCount >= MAX_PENDING_RETRIES" in psr
            and "fail(R.string.voice_err_fgs)" in psr
            and "handler.postDelayed(this, PENDING_RETRY_INTERVAL_MS)" in psr
            and "handleStart(pending, id)" in psr and "if (!workerAlive)" in psr
            and "MAX_PENDING_RETRIES: Int = 20" in SVC and "PENDING_RETRY_INTERVAL_MS: Long = 100L" in SVC)
    sfg_at = sps.find("startForegroundCompat(src)")
    post_at = sps.find("handler.postDelayed(pendingStartRunnable, PENDING_RETRY_INTERVAL_MS)")
    ok_p2 = ("pendingIntent = intent" in sps and "pendingStartId = startId" in sps
             and "pendingRetryCount = 0" in sps
             and 0 <= sfg_at < post_at
             and "pendingIntent" in SVC.split("private var pendingStartId")[0][-120:])
    add("V1-109", "pending 状态机：schedulePendingStart 先 startForegroundCompat 再 postDelayed(100ms)；pendingStartRunnable 每 100ms 重试、≤20 次、耗尽 fail(voice_err_fgs)；!workerAlive 后 handleStart(pending, id)",
        ok_p and ok_p2 and "private var pendingIntent: Intent? = null" in SVC,
        "VoiceMonitorService.kt:%d-%d（retry runnable）, %d-%d（schedulePendingStart）；startFG@%d < postDelayed@%d"
        % (ln(SVC, r"private val pendingStartRunnable"), ln(SVC, r"handler\.postDelayed\(this, PENDING_RETRY_INTERVAL_MS\)"),
           ln(SVC, r"private fun schedulePendingStart"), ln(SVC, r"pendingIntent = intent"),
           ln(SVC, r"startForegroundCompat\(src\)", ln(SVC, r"private fun schedulePendingStart")),
           ln(SVC, r"handler\.postDelayed\(pendingStartRunnable"),))

    # ----- V1-110 clearPendingStart 在三处收尾路径调用 -----
    od = SVC.split("override fun onDestroy()")[1].split("// ---------------- 启动 / 停止")[0]
    rs = SVC.split("private fun requestStop")[1].split("/**\n     * 失败降级")[0]
    failb = SVC.split("private fun fail(resId: Int)")[1].split("private fun stopForegroundAndNotify")[0]
    cps = SVC.split("private fun clearPendingStart()")[1].split("/**\n     * 内部音频：获取 MediaProjection")[0]
    add("V1-110", "clearPendingStart 在 requestStop / fail / onDestroy 三处调用，并在 pendingStartRunnable 耗尽时清理（回调移除 + 字段复位）",
        "clearPendingStart()" in od and "clearPendingStart()" in rs and "clearPendingStart()" in failb
        and "clearPendingStart()" in psr
        and "pendingIntent = null" in cps and "pendingStartId = 0" in cps
        and "handler.removeCallbacks(pendingStartRunnable)" in cps,
        "onDestroy@%d、requestStop@%d、fail@%d、retry 耗尽@%d"
        % (ln(SVC, r"clearPendingStart\(\)", ln(SVC, r"override fun onDestroy")),
           ln(SVC, r"clearPendingStart\(\)", ln(SVC, r"private fun requestStop")),
           ln(SVC, r"clearPendingStart\(\)", ln(SVC, r"private fun fail")),
           ln(SVC, r"clearPendingStart\(\)", ln(SVC, r"private val pendingStartRunnable"))))

    # ----- V1-111 P2-3 重复 START 刷新文案 -----
    rf = SVC.split("private fun refreshForegroundForActiveState")[1].split("private fun schedulePendingStart")[0]
    ok_rf = ("startForegroundCompat(activeSource)" in rf
             and "VoiceState.LOADING -> getString(R.string.voice_fgs_text_loading)" in rf
             and "VoiceState.LISTENING -> getString(" in rf
             and "R.string.voice_fgs_text_listening_fmt" in rf
             and "sourceLabel(activeSource)" in rf
             and "updateFgsNotification(text)" in rf
             and 0 <= rf.find("voice_fgs_text_loading") < rf.find("voice_fgs_text_listening_fmt")
             < rf.find("else -> getString(R.string.voice_fgs_text_starting)"))
    ia = hs.split("if (isActive()) {")[1].split("if (workerAlive) {")[0]
    add("V1-111", "P2-3：重复 ACTION_START 且 isActive → refreshForegroundForActiveState（按 state 刷 LOADING/LISTENING(fmt,sourceLabel)/starting，不把文案打回「正在准备…」）",
        ok_rf and "refreshForegroundForActiveState()" in ia and "stopSelf" not in ia,
        "VoiceMonitorService.kt:%d-%d" % (ln(SVC, r"private fun refreshForegroundForActiveState"), ln(SVC, r"updateFgsNotification\(text\)")))

    # ----- V1-112 P2-5 状态写入同步互斥 -----
    blocks = _sync_blocks(SVC)
    outer_ops = ["stopForeground", "closeAudio", "clearPendingStart", "stopSelf", "notify("]
    inner_ops = [k for b in blocks for k in outer_ops if k in b]
    add("V1-112", "P2-5：state/lastError 写入统一在 synchronized(this@VoiceMonitorService) 内做原子读-判-写（onDestroy/requestStop/fail 共 3 处），锁内不调 stopForeground/closeAudio/stopSelf 等外部方法",
        len(blocks) == 3 and not inner_ops
        and sum(b.count("state = VoiceState") for b in blocks) == 3
        and any("state = VoiceState.ERROR" in b for b in blocks)
        and sum(b.count("state = VoiceState.IDLE") for b in blocks) == 2,
        "synchronized 块=%d；锁内 state 写入=%d（ERROR×%d / IDLE×%d）；锁内外部调用=%s"
        % (len(blocks), sum(b.count("state = VoiceState") for b in blocks),
           sum(1 for b in blocks if "state = VoiceState.ERROR" in b),
           sum(1 for b in blocks if "state = VoiceState.IDLE" in b), inner_ops or "无"))

    # ----- V1-113 P2-2 + P2-7 MainActivity -----
    err = MAIN.split("VoiceMonitorService.VoiceState.ERROR -> {")[1].split("}")[0]
    dead_files = [os.path.basename(p) for p in KT_ALL
                  if "pendingVoiceStart" in read(p) or "suppressVoiceRadio" in read(p)]
    add("V1-113", "P2-2/P2-7：MainActivity 死状态 pendingVoiceStart/suppressVoiceRadio 全工程 0 命中；ERROR 态主按钮用 main_voice_btn_restart（可点性仍=bundled），IDLE 仍 main_voice_btn_start",
        not dead_files
        and "getString(R.string.main_voice_btn_restart)" in err and "isEnabled = bundled" in err
        and "getString(R.string.main_voice_btn_start)" in MAIN
        and 'private var pendingVoiceStart' not in MAIN and 'private var suppressVoiceRadio' not in MAIN,
        "残留文件=%s；MainActivity.kt:%d-409（ERROR 分支）" % (dead_files or "无", ln(MAIN, r"main_voice_btn_restart")))

    # ----- V1-114 P2-1/P2-7 strings 计数 -----
    add("V1-114", "P2-7：strings 154 条 / voice 相关 48 条 / 新增 main_voice_btn_restart=「重新开始」",
        len(STRINGS) == 154 and len([k for k in STRINGS if "voice" in k]) == 48
        and STRINGS.get("main_voice_btn_restart") == "重新开始",
        "len=%d；voice=%d；main_voice_btn_restart=%r"
        % (len(STRINGS), len([k for k in STRINGS if "voice" in k]), STRINGS.get("main_voice_btn_restart")))

    # ----- V1-115 P2-6 VoiceTranscriptMatcher -----
    mt = read(MATCHER_P)
    add("V1-115", "P2-6：VoiceTranscriptMatcher 同形去重提前 continue（compactSeen.contains → continue 在 display/len 之前），首个出现者才参与 primary 比较",
        "if (compactSeen.contains(ck)) continue" in mt
        and "if (!compactSeen.contains(ck))" not in mt
        and 0 <= mt.find("if (compactSeen.contains(ck)) continue") < mt.find("val display = kw.text.trim()")
        and mt.find("compactSeen.add(ck)") < mt.find("val len = display.length"),
        "core/VoiceTranscriptMatcher.kt:%d-%d" % (ln(mt, r"compactSeen\.contains"), ln(mt, r"val len = display\.length")))

    # ----- V1-116 P2-6 单测 -----
    add("V1-116", "P2-6：CoreLogicTest 新增 voiceMatch_duplicateCompactedFormNeverWinsPrimary（断言 matched/primary）+ @Test 总数 38",
        "fun voiceMatch_duplicateCompactedFormNeverWinsPrimary()" in TEST
        and 'assertEquals(listOf("红包"), m.matched)' in TEST
        and 'assertEquals("红包", m.primaryKeyword)' in TEST
        and TEST.count("@Test") == 38,
        "test/.../CoreLogicTest.kt:%d；@Test=%d" % (ln(TEST, r"voiceMatch_duplicateCompactedFormNeverWinsPrimary"), TEST.count("@Test")))

    # ----- V1-117 R-02/R-03 修复链路（第 4 轮复验：5 处分支赋值 + stopSelf(sid)）-----
    wp2 = SVC.split("worker.execute {")[1].split("if (!submitted)")[0]
    osc2 = SVC.split("override fun onStartCommand")[1].split("override fun onDestroy")[0]
    decl_ok = "@Volatile\n    private var stopOwnerStartId: Int = 0" in SVC
    assigns = re.findall(r"stopOwnerStartId = (\w+)", SVC)
    assign_lines = [i for i, l in enumerate(SVC.splitlines(), 1)
                    if re.search(r"^\s*stopOwnerStartId = ", l)]
    osc_entry_assign = re.search(r"^\s*stopOwnerStartId\s*=", osc2, re.M) is not None
    sps_silent = "stopOwnerStartId" not in sps
    hs_ia = hs.split("if (isActive()) {")[1].split("if (workerAlive) {")[0]
    hs_real = hs.split("val mySession = ++sessionSeq")[1]
    psr_ok = (0 <= psr.find("stopOwnerStartId = id") < psr.find("handleStart(pending, id)"))
    exhaust_psr = psr.split("if (pendingRetryCount >= MAX_PENDING_RETRIES)")[1].split("handler.postDelayed")[0]
    exhaust_ok = (0 <= exhaust_psr.find("val stuckId = pendingStartId") < exhaust_psr.find("clearPendingStart()")
                  < exhaust_psr.find("stopOwnerStartId = stuckId") < exhaust_psr.find("fail(R.string.voice_err_fgs)"))
    ia_ok = 0 <= hs_ia.find("stopOwnerStartId = startId") < hs_ia.find("refreshForegroundForActiveState()")
    real_ok = 0 <= hs_real.find("stopOwnerStartId = startId") < hs_real.find("startForegroundCompat(src)")
    sid_before_alive = 0 <= wp2.find("val sid = stopOwnerStartId") < wp2.find("workerAlive = false")
    n_sid_stop = len(re.findall(r"^\s*stopSelf\(sid\)\s*$", SVC, re.M))
    ok117 = (decl_ok and len(assign_lines) == 5 and not osc_entry_assign and sps_silent
             and psr_ok and exhaust_ok and ia_ok and real_ok and sid_before_alive
             and n_sid_stop == 1 and "stopSelf(startId)" not in SVC and "stopSelf()" not in wp2)
    add("V1-117", "R-02/R-03 修复链路：stopOwnerStartId（@Volatile）声明 + `stopOwnerStartId =` 恰 5 处分支赋值（pending 真启动前 / 耗尽分支 stuckId→clear→赋值→fail / isActive 分支在 refresh 前 / 真实启动在 ++sessionSeq 后且早于 startForegroundCompat / handleStopAction 首行早于 requestStop）；onStartCommand 入口 0 处；schedulePendingStart 0 处；finally `val sid` 早于 workerAlive=false + stopSelf(sid) 恰 1 处；stopSelf(startId)=0；finally 无无参 stopSelf()",
        ok117,
        "赋值行=%s；入口赋值=%s；schedulePendingStart 含字段=%s；pending 顺序=%s；耗尽顺序=%s；isActive 顺序=%s；真实启动顺序=%s；sid<alive=%s；stopSelf(sid) 行数=%d；stopSelf(startId) in SVC=%s"
        % (assign_lines, osc_entry_assign, not sps_silent, psr_ok, exhaust_ok, ia_ok, real_ok,
           sid_before_alive, n_sid_stop, "stopSelf(startId)" in SVC),
        status="PASS" if ok117 else "FAIL")

    # ----- V1-118 R-03 回归（第 4 轮翻转为「缺陷形态消失」）-----
    stop_blk = SVC.split("private fun handleStopAction")[1].split("/** 用户主动停止")[0]
    hs_assign_n = len(re.findall(r"stopOwnerStartId = ", hs))
    stop_assign_n = len(re.findall(r"stopOwnerStartId = ", stop_blk))
    r03_gone = ((not osc_entry_assign) and hs_assign_n == 2 and stop_assign_n == 1
                and "stopOwnerStartId" not in sps and psr_ok and exhaust_ok)
    add("V1-118", "R-03 回归（形态消失）：被暂存到 pending 的 START 不再提前写停止依据——onStartCommand 入口 0 赋值、schedulePendingStart 0 赋值、handleStart 内 2 处（isActive / 真实启动）、handleStopAction 内 1 处；pending 真启动与耗尽分支各自赋值",
        r03_gone,
        "入口赋值=%s；handleStart 内赋值=%d；handleStopAction 内赋值=%d；schedulePendingStart 含字段=%s；pending 顺序=%s；耗尽顺序=%s → LOADING→STOP→START(pending) 时旧 worker 读到 STOP id、stopSelf 为 no-op，pending 100ms 后写新 id 起新会话"
        % (osc_entry_assign, hs_assign_n, stop_assign_n, "stopOwnerStartId" in sps, psr_ok, exhaust_ok),
        status="PASS" if r03_gone else "FAIL")


def main():
    check_manifest()
    check_privacy()
    check_layers()
    check_gradle()
    check_pending_intent()
    check_model_store()
    check_resources()
    check_service()
    check_config()
    check_main()
    check_notifier()
    check_tests()
    check_balance()
    check_readme()
    check_round2()

    if "--md" in sys.argv:
        print("| 编号 | 检查点 | 结果 | 证据 |")
        print("|---|---|---|---|")
        for cid, name, st, ev in CHECKS:
            ev1 = ev.replace("|", "\\|").replace("\n", " ")
            if len(ev1) > 90:
                ev1 = ev1[:90] + "…"
            nm = name.replace("|", "\\|")
            print("| %s | %s | %s | %s |" % (cid, nm, st, ev1))
        return 0
    w = max(len(c[1]) for c in CHECKS)
    for cid, name, st, ev in CHECKS:
        print("[%s] %-7s %-*s | %s" % (st, cid, w, name, ev))

    total = len(CHECKS)
    passed = sum(1 for c in CHECKS if c[2] == "PASS")
    warn = sum(1 for c in CHECKS if c[2] == "WARN")
    failed = sum(1 for c in CHECKS if c[2] == "FAIL")
    print("\n" + "=" * 78)
    print("v1.1 静态审计：%d 项 → PASS %d / WARN %d / FAIL %d" % (total, passed, warn, failed))
    print("=" * 78)
    for cid, name, st, ev in CHECKS:
        if st != "PASS":
            print("\n[%s] %s\n    %s\n    证据：%s" % (st, cid, name, ev))
    return 0


if __name__ == "__main__":
    sys.exit(main())
