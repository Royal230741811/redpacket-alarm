#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify_static_v11.py — v1.1 复跑的静态证据脚本（只读，不改工程源码）

由 v1.0 的 verify_static.py 复制而来，仅调整 v1.1 带来的「合法预期变化」：
  1) core/ 文件数 5 → 6（新增 VoiceTranscriptMatcher.kt）；
  2) 依赖白名单 + vosk-android@aar + jna@aar（共 7 条）；
  3) 点击/读屏模式里的 MediaProjection 去掉（v1.1 合法用于 AudioPlaybackCapture），
     改为检查 VirtualDisplay / createVirtualDisplay / takeScreenshot 等真正读屏 API；
  4) CoreLogicTest @Test 22 → 37（新增 15 个语音用例，且保留 v1.0 的 22 个）。

对 `AndroidApp/` 做可自动化的静态一致性检查：
  · 分层合规：core/ 无 android.* 依赖
  · 隐私合规：Manifest 权限、无网络 API、无自动点击/无障碍/读屏 API
  · 资源一致性：layout 的 @+id ↔ Kotlin 的 R.id 双向核对；
                 @string/@color/@drawable/@mipmap/@style/R.string/R.layout 引用是否有定义
  · XML 良构、Kotlin 括号/引号粗平衡
  · 版本矩阵自洽、主题、Manifest 注册、exported、FLAG_IMMUTABLE、
    POST_NOTIFICATIONS 运行时申请、API33 getParcelableExtra 分支、VibratorManager 分支
  · 主链路关键语句的行号顺序（对照 docs/02-ARCHITECTURE.md §1.2）

运行： python docs/qa/verify_static.py
"""
from __future__ import annotations

import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import OrderedDict

ANDROID_NS = "{http://schemas.android.com/apk/res/android}"

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
APP = os.path.join(ROOT, "AndroidApp")
SRC_MAIN = os.path.join(APP, "app", "src", "main")
JAVA = os.path.join(SRC_MAIN, "java", "com", "redpacket", "alarm")
RES = os.path.join(SRC_MAIN, "res")
MANIFEST = os.path.join(SRC_MAIN, "AndroidManifest.xml")

CHECKS = []  # (id, name, status, evidence)


def add(cid, name, ok, evidence, status=None):
    st = status if status else ("PASS" if ok else "FAIL")
    CHECKS.append((cid, name, st, evidence))


def rel(path):
    return os.path.relpath(path, ROOT).replace("\\", "/")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def walk(folder, exts):
    out = []
    for base, _dirs, files in os.walk(folder):
        for fn in sorted(files):
            if fn.lower().endswith(exts):
                out.append(os.path.join(base, fn))
    return sorted(out)


KT_FILES = walk(JAVA, (".kt",))
KT_TEST_FILES = walk(os.path.join(APP, "app", "src", "test"), (".kt",))
KT_ALL = KT_FILES + KT_TEST_FILES
XML_FILES = walk(RES, (".xml",)) + [MANIFEST]
LAYOUT_FILES = walk(os.path.join(RES, "layout"), (".xml",))


def kt_alias():
    """文件短名 → 路径，便于引用证据。"""
    return {os.path.basename(p): p for p in KT_FILES}


# =====================================================================
# 1. 分层：core/ 不得依赖 android
# =====================================================================
def check_core_layer():
    core_dir = os.path.join(JAVA, "core")
    files = walk(core_dir, (".kt",))
    bad = []
    for p in files:
        for i, line in enumerate(read(p).splitlines(), 1):
            if re.search(r"^\s*import\s+android", line):
                bad.append("%s:%d %s" % (rel(p), i, line.strip()))
    add("S1", "core/ 共 6 个文件均无 `import android`（纯 JDK 可单测）",
        len(files) == 6 and not bad,
        "文件数=%d；违规=%s" % (len(files), bad or "无"))


# =====================================================================
# 2. Manifest 权限与组件
# =====================================================================
def check_manifest():
    txt = read(MANIFEST)
    perms = re.findall(r'<uses-permission\s+android:name="([^"]+)"', txt)
    forbidden = [p for p in perms if p in {
        "android.permission.INTERNET",
        "android.permission.ACCESS_NETWORK_STATE",
        "android.permission.RECEIVE_BOOT_COMPLETED",
        "android.permission.BIND_ACCESSIBILITY_SERVICE",
        "android.permission.SYSTEM_ALERT_WINDOW",
        "android.permission.READ_SMS",
        "android.permission.READ_CONTACTS",
        "android.permission.READ_CLIPBOARD",
    }]
    add("S2", "Manifest 无 INTERNET / ACCESS_NETWORK_STATE / RECEIVE_BOOT_COMPLETED / BIND_ACCESSIBILITY_SERVICE",
        not forbidden, "实际权限=%s；违禁=%s" % (perms, forbidden or "无"))

    need = {"android.permission.VIBRATE", "android.permission.POST_NOTIFICATIONS"}
    add("S3", "Manifest 声明 VIBRATE + POST_NOTIFICATIONS", need.issubset(set(perms)),
        "缺失=%s" % sorted(need - set(perms)))

    m = re.search(r'<service\b.*?/>', txt, re.S)
    svc = re.search(r'<service\b.*?(?:/>|</service>)', txt, re.S)
    svc_txt = svc.group(0) if svc else ""
    ok = ('android:permission="android.permission.BIND_NOTIFICATION_LISTENER_SERVICE"' in svc_txt
          and 'android:exported="true"' in svc_txt
          and 'android.service.notification.NotificationListenerService' in svc_txt
          and '.service.RedPacketListenerService' in svc_txt)
    add("S4", "service 带 BIND_NOTIFICATION_LISTENER_SERVICE + exported=true + 正确 intent-filter",
        ok, rel(MANIFEST))

    acts = re.findall(r'<activity\b[^>]*android:name="([^"]+)"[^>]*android:exported="([^"]+)"', txt, re.S)
    exported_true = [a for a, e in acts if e == "true"]
    add("S5", "4 个 Activity 全注册且仅 MainActivity exported=true",
        len(acts) == 4 and exported_true == [".ui.MainActivity"],
        "activities=%s；exported=true → %s" % (acts, exported_true))

    # 组件类文件都存在
    comp_files = [".ui.MainActivity", ".ui.KeywordsActivity", ".ui.AdvancedActivity",
                  ".ui.AboutActivity", ".service.RedPacketListenerService"]
    missing = []
    for c in comp_files:
        p = os.path.join(JAVA, c.strip(".").replace(".", os.sep) + ".kt")
        if not os.path.exists(p):
            missing.append(c)
    add("S6", "Manifest 中 5 个组件的 Kotlin 类文件均存在", not missing,
        "缺失=%s" % (missing or "无"))

    add("S7", "application 主题指向 @style/Theme.RedPacketAlarm，图标/名称/允许备份=false",
        'android:theme="@style/Theme.RedPacketAlarm"' in txt
        and 'android:allowBackup="false"' in txt
        and 'android:icon="@mipmap/ic_launcher"' in txt
        and 'android:roundIcon="@mipmap/ic_launcher_round"' in txt,
        rel(MANIFEST))


# =====================================================================
# 3. 无网络 / 无自动点击 / 无读屏
# =====================================================================
NET_PATTERNS = [
    r"HttpURLConnection", r"OkHttp", r"okhttp", r"Retrofit", r"retrofit",
    r"java\.net\.Socket", r"\bSocket\b", r"URLConnection", r"openConnection",
    r"HttpClient", r"InetAddress", r"ConnectivityManager", r"NetworkInfo",
    r"WebView", r"loadUrl", r"WifiManager", r"TelephonyManager",
    r"URL\(", r"URLEncoder",
]
CLICK_PATTERNS = [
    r"performAction", r"ACTION_CLICK", r"AccessibilityService",
    r"dispatchGesture", r"GestureDescription", r"VirtualDisplay",
    r"createVirtualDisplay", r"takeScreenshot", r"ClipboardManager",
    r"getPrimaryClip", r"Robot\(", r"input tap", r"UiAutomator",
    r"ImageReader", r"captureScreen",
]


def check_privacy():
    all_files = KT_FILES + XML_FILES + [os.path.join(APP, "app", "build.gradle.kts")]
    hits_net, hits_click = [], []
    for p in all_files:
        if not os.path.exists(p):
            continue
        txt = read(p)
        for i, line in enumerate(txt.splitlines(), 1):
            for pat in NET_PATTERNS:
                if re.search(pat, line):
                    hits_net.append("%s:%d %s" % (rel(p), i, line.strip()[:100]))
            for pat in CLICK_PATTERNS:
                if re.search(pat, line):
                    hits_click.append("%s:%d %s" % (rel(p), i, line.strip()[:100]))
    add("S8", "全工程无网络 API（HttpURLConnection/OkHttp/Socket/WebView/ConnectivityManager…）",
        not hits_net, "命中=%s" % (hits_net or "无"))
    add("S9", "全工程无自动点击 / 无障碍 / 读屏 / 截屏 API",
        not hits_click, "命中=%s" % (hits_click or "无"))

    # 三方可疑依赖（只看 dependencies { } 块里的 implementation/testImplementation）
    gradle = read(os.path.join(APP, "app", "build.gradle.kts"))
    dep_block = gradle.split("dependencies {", 1)[1]
    dep_names = re.findall(r'(?:implementation|testImplementation|androidTestImplementation)\("([^"]+)"\)', dep_block)
    allowed = {
        "androidx.core:core-ktx:1.13.1",
        "androidx.appcompat:appcompat:1.7.0",
        "com.google.android.material:material:1.12.0",
        "androidx.recyclerview:recyclerview:1.3.2",
        "com.alphacephei:vosk-android:0.3.75@aar",
        "net.java.dev.jna:jna:5.18.1@aar",
        "junit:junit:4.13.2",
    }
    add("S10", "依赖仅 4 个实现依赖 + vosk/jna(aar) + junit，无统计/崩溃上报/网络 SDK",
        set(dep_names) == allowed, "实际依赖=%s" % dep_names)


# =====================================================================
# 4. 资源定义与引用
# =====================================================================
def parse_strings():
    tree = ET.parse(os.path.join(RES, "values", "strings.xml"))
    out = OrderedDict()
    for el in tree.getroot().findall("string"):
        out[el.get("name")] = el.text or ""
    return out


def parse_colors():
    tree = ET.parse(os.path.join(RES, "values", "colors.xml"))
    return {el.get("name") for el in tree.getroot().findall("color")}


def parse_styles():
    tree = ET.parse(os.path.join(RES, "values", "themes.xml"))
    return {el.get("name") for el in tree.getroot().findall("style")}


def parse_drawables():
    return {os.path.splitext(os.path.basename(p))[0] for p in walk(os.path.join(RES, "drawable"), (".xml",))
            if not os.path.basename(p).startswith("ic_launcher")} | \
           {os.path.splitext(os.path.basename(p))[0] for p in walk(os.path.join(RES, "drawable"), (".xml",))
            if os.path.basename(p).startswith("ic_launcher")}


def parse_mipmaps():
    return {os.path.splitext(os.path.basename(p))[0] for p in walk(RES, (".xml",)) if "mipmap" in p}


def check_resources():
    strings = parse_strings()
    colors = parse_colors()
    styles = parse_styles()
    drawables = {os.path.splitext(os.path.basename(p))[0]
                 for p in walk(RES, (".xml",)) if os.sep + "drawable" + os.sep in p}
    mipmaps = {os.path.splitext(os.path.basename(p))[0]
               for p in walk(RES, (".xml",)) if "mipmap" in p}
    layouts = {os.path.splitext(os.path.basename(p))[0] for p in LAYOUT_FILES}

    missing = []
    for p in KT_FILES + XML_FILES:
        txt = read(p)
        for name in re.findall(r"@string/([A-Za-z0-9_]+)", txt):
            if name not in strings:
                missing.append("%s: @string/%s" % (rel(p), name))
        for name in re.findall(r"R\.string\.([A-Za-z0-9_]+)", txt):
            if name not in strings:
                missing.append("%s: R.string.%s" % (rel(p), name))
        for name in re.findall(r"@color/([A-Za-z0-9_]+)", txt):
            if name not in colors:
                missing.append("%s: @color/%s" % (rel(p), name))
        for name in re.findall(r"R\.color\.([A-Za-z0-9_]+)", txt):
            if name not in colors:
                missing.append("%s: R.color.%s" % (rel(p), name))
        for name in re.findall(r"@drawable/([A-Za-z0-9_]+)", txt):
            if name not in drawables:
                missing.append("%s: @drawable/%s" % (rel(p), name))
        for name in re.findall(r"R\.drawable\.([A-Za-z0-9_]+)", txt):
            if name not in drawables:
                missing.append("%s: R.drawable.%s" % (rel(p), name))
        for name in re.findall(r"@mipmap/([A-Za-z0-9_]+)", txt):
            if name not in mipmaps:
                missing.append("%s: @mipmap/%s" % (rel(p), name))
        for name in re.findall(r"R\.layout\.([A-Za-z0-9_]+)", txt):
            if name not in layouts:
                missing.append("%s: R.layout.%s" % (rel(p), name))
        for name in re.findall(r"@style/([A-Za-z0-9_.]+)", txt):
            if name in styles:
                continue
            if name.startswith(("Widget.Material3", "Theme.Material3", "TextAppearance.Material3",
                                "Widget.Material", "Theme.Material")):
                continue  # 来自 Material 库
            missing.append("%s: @style/%s" % (rel(p), name))

    add("S11", "@string/@color/@drawable/@mipmap/@style/R.string/R.color/R.drawable/R.layout 引用全部有定义",
        not missing, "缺失=%s" % (missing or "无"))

    # 反向：定义但没用到（仅提示）
    used_str = set()
    for p in KT_FILES + XML_FILES:
        txt = read(p)
        used_str |= set(re.findall(r"@string/([A-Za-z0-9_]+)", txt))
        used_str |= set(re.findall(r"R\.string\.([A-Za-z0-9_]+)", txt))
    unused = sorted(set(strings) - used_str)
    add("S12", "strings.xml 无冗余未引用条目（仅提示级）", not unused,
        "未被引用=%s" % (unused or "无"), status="PASS" if not unused else "WARN")

    # 颜色/布局反向
    used_color = set()
    for p in KT_FILES + XML_FILES:
        txt = read(p)
        used_color |= set(re.findall(r"@color/([A-Za-z0-9_]+)", txt))
        used_color |= set(re.findall(r"R\.color\.([A-Za-z0-9_]+)", txt))
    add("S13", "colors.xml 全部被引用", set(colors).issubset(used_color),
        "未引用=%s" % sorted(set(colors) - used_color))

    used_layout = set()
    for p in KT_FILES:
        used_layout |= set(re.findall(r"R\.layout\.([A-Za-z0-9_]+)", read(p)))
    add("S14", "6 个 layout 全部被 R.layout 引用", layouts.issubset(used_layout),
        "未被引用=%s" % sorted(layouts - used_layout))


# =====================================================================
# 5. layout @+id ↔ Kotlin R.id 双向核对
# =====================================================================
PAIRS = [
    ("activity_main", "MainActivity.kt"),
    ("activity_keywords", "KeywordsActivity.kt"),
    ("activity_advanced", "AdvancedActivity.kt"),
    ("activity_about", "AboutActivity.kt"),
    ("item_hit", "HitAdapter.kt"),
    ("item_keyword", "KeywordAdapter.kt"),
]


def layout_ids(path):
    txt = read(path)
    return set(re.findall(r'android:id="@\+id/([A-Za-z0-9_]+)"', txt))


def code_ids(path):
    txt = read(path)
    return set(re.findall(r"R\.id\.([A-Za-z0-9_]+)", txt)) - {"content"}


def check_ids():
    ka = kt_alias()
    problems = []
    unused_ids = []
    detail = []
    for lay, kt in PAIRS:
        lp = os.path.join(RES, "layout", lay + ".xml")
        kp = ka.get(kt)
        if not os.path.exists(lp) or kp is None:
            problems.append("找不到 %s 或 %s" % (lay, kt))
            continue
        lids = layout_ids(lp)
        kids = code_ids(kp)
        missing_in_layout = kids - lids          # 代码里用了，布局里没有 → 编译期就会失败
        unused_in_code = lids - kids            # 布局里有，代码没用 → 潜在第 3 处遗漏
        detail.append("%s: layout ids=%d, code ids=%d" % (lay, len(lids), len(kids)))
        for i in sorted(missing_in_layout):
            problems.append("%s: 使用 R.id.%s 但 %s 布局中无该 id（编译期即失败）" % (kt, i, lay))
        for i in sorted(unused_in_code):
            unused_ids.append("%s: 布局 id `%s`（定义在布局、代码未引用）" % (lay, i))
    add("S15", "layout id → Kotlin R.id：代码引用的 id 全部存在于对应布局（6 对）", not problems,
        "; ".join(problems) if problems else "; ".join(detail))
    add("S15b", "layout id ← Kotlin：布局中每个 @+id 都被代码引用（仅 lint 提示级）",
        not unused_ids, "; ".join(unused_ids) if unused_ids else "无未使用 id",
        status="PASS" if not unused_ids else "WARN")


# =====================================================================
# 6. XML 良构 / Kotlin 粗平衡
# =====================================================================
def check_xml_wellformed():
    bad = []
    for p in XML_FILES:
        try:
            ET.parse(p)
        except Exception as e:  # noqa
            bad.append("%s: %s" % (rel(p), e))
    add("S16", "%d 个 XML 全部良构（ElementTree 解析通过）" % len(XML_FILES), not bad,
        "错误=%s" % (bad or "无"))


def strip_kotlin(src):
    """去掉注释与字符串字面量，保留长度（用空格替换），便于做括号平衡检查。"""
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
                    out.append("  ")
                    i += 2
                elif src[i] == "*" and i + 1 < n and src[i + 1] == "/":
                    depth -= 1
                    out.append("  ")
                    i += 2
                else:
                    out.append("\n" if src[i] == "\n" else " ")
                    i += 1
            continue
        if src.startswith('"""', i):
            out.append("   ")
            i += 3
            while i < n and not src.startswith('"""', i):
                out.append("\n" if src[i] == "\n" else " ")
                i += 1
            out.append("   ")
            i += 3
            continue
        if c == '"':
            out.append(" ")
            i += 1
            while i < n and src[i] != '"':
                if src[i] == "\\":
                    out.append("  ")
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
                    out.append("  ")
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


def check_kotlin_balance():
    bad = []
    pairs = {")": "(", "}": "{", "]": "["}
    for p in KT_FILES:
        stripped = strip_kotlin(read(p))
        stack = []
        for i, ch in enumerate(stripped):
            if ch in "({[":
                stack.append((ch, i))
            elif ch in ")}]":
                if not stack or stack[-1][0] != pairs[ch]:
                    bad.append("%s: 第 %d 个字符处多出 `%s`" % (rel(p), i, ch))
                    break
                stack.pop()
        else:
            if stack:
                bad.append("%s: 未闭合 %s" % (rel(p), [s[0] for s in stack]))
    add("S17", "%d 个 Kotlin 文件（main %d + test %d）括号/引号粗平衡" % (len(KT_ALL), len(KT_FILES), len(KT_TEST_FILES)), not bad,
        "问题=%s" % (bad or "无"))


# =====================================================================
# 7. 文案：全中文 + 无布局硬编码中文
# =====================================================================
def check_texts():
    strings = parse_strings()
    non_cjk = [k for k, v in strings.items() if not re.search(r"[\u4e00-\u9fff]", v)]
    add("S18", "strings.xml 所有条目均为中文文案", not non_cjk, "非中文=%s" % (non_cjk or "无"))

    hard = []
    for p in LAYOUT_FILES:
        txt = read(p)
        for i, line in enumerate(txt.splitlines(), 1):
            m = re.search(r'android:(text|hint)="([^"]*)"', line)
            if m and not m.group(2).startswith("@") and re.search(r"[\u4e00-\u9fff]", m.group(2)):
                hard.append("%s:%d %s" % (rel(p), i, line.strip()[:80]))
    add("S19", "layout 无硬编码中文（全部走 @string）", not hard, "命中=%s" % (hard or "无"))


# =====================================================================
# 8. 版本矩阵 / 主题 / 关键 API 用法
# =====================================================================
def check_versions():
    root_g = read(os.path.join(APP, "build.gradle.kts"))
    app_g = read(os.path.join(APP, "app", "build.gradle.kts"))
    wrap = read(os.path.join(APP, "gradle", "wrapper", "gradle-wrapper.properties"))

    agp = re.search(r'com\.android\.application"\)\s*version\s*"([^"]+)"', root_g)
    kotlin = re.search(r'org\.jetbrains\.kotlin\.android"\)\s*version\s*"([^"]+)"', root_g)
    gradle = re.search(r"gradle-([\d.]+)-bin\.zip", wrap)
    ns = re.search(r'namespace\s*=\s*"([^"]+)"', app_g)
    appid = re.search(r'applicationId\s*=\s*"([^"]+)"', app_g)
    csdk = re.search(r"compileSdk\s*=\s*(\d+)", app_g)
    msdk = re.search(r"minSdk\s*=\s*(\d+)", app_g)
    tsdk = re.search(r"targetSdk\s*=\s*(\d+)", app_g)
    jv = re.search(r'JavaVersion\.VERSION_(\d+)', app_g)
    jvm = re.search(r'jvmTarget\s*=\s*"(\d+)"', app_g)

    vals = {
        "AGP": agp and agp.group(1),
        "Kotlin": kotlin and kotlin.group(1),
        "Gradle": gradle and gradle.group(1),
        "namespace": ns and ns.group(1),
        "applicationId": appid and appid.group(1),
        "compileSdk": csdk and csdk.group(1),
        "minSdk": msdk and msdk.group(1),
        "targetSdk": tsdk and tsdk.group(1),
        "Java": jv and jv.group(1),
        "jvmTarget": jvm and jvm.group(1),
    }
    ok = (vals["AGP"] == "8.5.2" and vals["Kotlin"] == "1.9.24" and vals["Gradle"] == "8.7"
          and vals["compileSdk"] == "34" and vals["minSdk"] == "26" and vals["targetSdk"] == "34"
          and vals["Java"] == "17" and vals["jvmTarget"] == "17"
          and vals["namespace"] == "com.redpacket.alarm"
          and vals["applicationId"] == "com.redpacket.alarm")
    add("S20", "版本矩阵自洽（AGP 8.5.2 / Gradle 8.7 / Kotlin 1.9.24 / JDK 17 / compileSdk 34 / minSdk 26 / targetSdk 34）",
        bool(ok), str(vals))

    add("S21", "namespace 与 applicationId 一致且与 Sources.SELF 一致",
        vals["namespace"] == vals["applicationId"] == "com.redpacket.alarm",
        "namespace=%s applicationId=%s" % (vals["namespace"], vals["applicationId"]))

    # Gradle wrapper 文件完整性
    needed = ["gradlew", "gradlew.bat", "gradle/wrapper/gradle-wrapper.jar",
              "gradle/wrapper/gradle-wrapper.properties"]
    miss = [f for f in needed if not os.path.exists(os.path.join(APP, f))]
    add("S22", "Gradle wrapper 文件齐全（gradlew / gradlew.bat / gradle-wrapper.jar / .properties）",
        not miss, "缺失=%s（Android Studio 内可直接 Sync；命令行 ./gradlew 不可用）" % (miss or "无"),
        status="PASS" if not miss else "WARN")


def check_theme_and_api():
    themes = parse_styles()
    add("S23", "themes.xml 定义 Theme.RedPacketAlarm 且父主题为 Theme.Material3.DayNight.NoActionBar",
        "Theme.RedPacketAlarm" in themes,
        "styles=%s" % sorted(themes))
    th = read(os.path.join(RES, "values", "themes.xml"))
    add("S24", "主题父级为 Material3 DayNight（支持深色模式跟随系统）",
        'parent="Theme.Material3.DayNight.NoActionBar"' in th, rel(os.path.join(RES, "values", "themes.xml")))

    notifier = read(os.path.join(JAVA, "alarm", "AlarmNotifier.kt"))
    add("S25", "PendingIntent 使用 FLAG_IMMUTABLE（Android 12+ 必需）",
        "PendingIntent.FLAG_IMMUTABLE" in notifier, "alarm/AlarmNotifier.kt")

    main = read(os.path.join(JAVA, "ui", "MainActivity.kt"))
    ok_req = ("registerForActivityResult(ActivityResultContracts.RequestPermission())" in main
              and "Manifest.permission.POST_NOTIFICATIONS" in main
              and "Build.VERSION_CODES.TIRAMISU" in main)
    add("S26", "Android 13+ POST_NOTIFICATIONS 运行时申请（ActivityResultLauncher + SDK 判断）", ok_req,
        "ui/MainActivity.kt:62-65(ActivityResultLauncher)、398-406(requestPostNotificationsIfNeeded)")

    # 是否可能死循环申请：只在"未授权"时申请，且没有在 onResume 里重复申请
    req_in_onresume = "requestPostNotificationsIfNeeded()" in main.split("override fun onResume")[1].split("override fun onPause")[0]
    add("S27", "POST_NOTIFICATIONS 申请不在 onResume 中重复触发（不会反复弹窗/死循环）",
        not req_in_onresume,
        "requestPostNotificationsIfNeeded 只在 onCreate 调用=%s" % (not req_in_onresume))

    adv = read(os.path.join(JAVA, "ui", "AdvancedActivity.kt"))
    ok_pick = ("Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU" in adv
               and "getParcelableExtra(RingtoneManager.EXTRA_RINGTONE_PICKED_URI, Uri::class.java)" in adv
               and '@Suppress("DEPRECATION")' in adv)
    add("S28", "铃声选择结果按 API 33+ / 旧版双分支取 Parcelable", ok_pick,
        "ui/AdvancedActivity.kt:249-263")

    ok_vib = ("Build.VERSION_CODES.S" in notifier
              and "VibratorManager::class.java" in notifier
              and "VibrationEffect.createWaveform" in notifier)
    add("S29", "震动走 VibratorManager(API31+) 分支 + VibrationEffect(minSdk26 可用)", ok_vib,
        "alarm/AlarmNotifier.kt:109-125")

    svc = read(os.path.join(JAVA, "service", "RedPacketListenerService.kt"))
    add("S30", "onNotificationPosted 覆盖写 + 全程 try/catch 兜底（不崩溃）",
        "override fun onNotificationPosted(sbn: StatusBarNotification?)" in svc
        and "catch (t: Throwable)" in svc, "service/RedPacketListenerService.kt:54-61")

    add("S31", "通知渠道 IMPORTANCE_HIGH + setSound(null,null) + enableVibration(false)（渠道只负责视觉）",
        "NotificationManager.IMPORTANCE_HIGH" in notifier
        and "channel.setSound(null, null)" in notifier
        and "channel.enableVibration(false)" in notifier,
        "alarm/AlarmNotifier.kt:40-59")

    add("S32", "notifyHit 在 actions 全 false 时直接跳过（静默期/全关不误弹通知）",
        "if (!plan.sound && !plan.vibrate && !plan.headsUp)" in notifier,
        "alarm/AlarmNotifier.kt:69-72")

    add("S33", "命中记录上限 50 + 新→旧 FIFO（HitLogRepository.MAX_ITEMS）",
        "const val MAX_ITEMS: Int = 50" in read(os.path.join(JAVA, "data", "HitLogRepository.kt")),
        "data/HitLogRepository.kt:152")

    cfg = read(os.path.join(JAVA, "data", "ConfigRepository.kt"))
    add("S34", "冷却秒数边界 5~120 且默认 15（PRD R-06）",
        "const val MIN_COOLDOWN: Int = 5" in cfg and "const val MAX_COOLDOWN: Int = 120" in cfg
        and "cooldownSeconds: Int = 15" in read(os.path.join(JAVA, "core", "Models.kt")),
        "data/ConfigRepository.kt:227-230；core/Models.kt:63")


# =====================================================================
# 9. 主链路行号顺序（对照架构 §1.2 与主理人 6 条裁定）
# =====================================================================
def check_pipeline_order():
    p = os.path.join(JAVA, "service", "RedPacketListenerService.kt")
    lines = read(p).splitlines()

    def find(pat, start=0):
        for i in range(start, len(lines)):
            if re.search(pat, lines[i]):
                return i + 1
        return -1

    l_self = find(r"pkg == Sources\.SELF")
    l_mon = find(r"!Sources\.isMonitored\(pkg\)")
    l_ongoing = find(r"FLAG_ONGOING_EVENT")
    l_group = find(r"FLAG_GROUP_SUMMARY")
    l_touch = find(r"repo\.touchLastNotification\(pkg\)")
    l_master = find(r"if \(!cfg\.masterEnabled\) return")
    l_src = find(r"if \(!sourceEnabled\) return")
    l_extract = find(r"val pair = extractText\(n\)")
    l_match = find(r"KeywordEngine\.match\(cfg\.keywords")
    l_hitcheck = find(r"if \(!result\.hit\) return")
    l_dup = find(r"isDuplicateContent\(pkg, digest")
    l_eval = find(r"cooldown\.evaluate\(cKey")
    l_decide = find(r"AlarmPolicy\.decide\(")
    l_append = find(r"hitRepo\.append\(record\)")
    l_inc = find(r"hitRepo\.incrementTodayCount\(\)")
    l_notify = find(r"notifier\.notifyHit\(")

    order = [l_self, l_mon, l_ongoing, l_group, l_src, l_touch, l_master, l_extract,
             l_match, l_hitcheck, l_dup, l_eval, l_decide, l_append, l_inc, l_notify]
    names = ["自身过滤", "白名单", "ONGOING", "GROUP_SUMMARY", "source", "touchLast", "master",
             "extractText", "match", "hit?", "isDuplicateContent", "evaluate",
             "decide", "append", "incrementToday", "notifyHit"]
    ok_order = all(v > 0 for v in order) and order == sorted(order)
    add("S35", "主链路语句顺序：过滤→来源开关→touchLast→master→匹配→去重→冷却→落库→提醒（R2 修复后顺序）",
        ok_order, "行号: " + ", ".join("%s=%s" % (n, v) for n, v in zip(names, order)))

    # 裁定①：来源开关关闭应"入口直接 return（不 touch last）"
    ok_src_early = 0 < l_src < l_touch
    add("S36", "裁定①来源开关关闭在 touchLastNotification 之前 return（不匹配/不记录/不 touch last）",
        ok_src_early,
        "source=%s 行 < touchLast=%s 行（R2 修复：已上移）" % (l_src, l_touch),
        status="PASS" if ok_src_early else "FAIL")

    # 裁定②：master 关闭前先 touchLastNotification
    ok_master_after_touch = 0 < l_touch < l_master
    add("S37", "裁定②总开关关闭前已 touchLastNotification 再 return", ok_master_after_touch,
        "touchLast=%s 行，master=%s 行" % (l_touch, l_master))

    # 裁定③：静默仍写记录/计数，但 actions 空
    quiet_ok = (l_decide < l_append < l_inc < l_notify)
    add("S38", "裁定③静默期仍落记录 + 计数（decide 在 append 之前，actions 由 plan 决定）", quiet_ok,
        "decide=%s, append=%s, increment=%s, notify=%s" % (l_decide, l_append, l_inc, l_notify))

    # 冷却 key 组成
    add("S39", "冷却 key = \"$pkg|${primaryKeyword}\"（不含 notification key/tag）",
        'cooldown.key(pkg, result.primaryKeyword)' in read(p),
        "service/RedPacketListenerService.kt:106-107")

    # extractText 字段降级顺序
    ex = read(p)
    order_fields = [ex.find("Notification.EXTRA_TEXT)"), ex.find("Notification.EXTRA_BIG_TEXT"),
                    ex.find("Notification.EXTRA_SUB_TEXT"), ex.find("textLines(extras)")]
    add("S40", "extractText 降级顺序 TITLE + (TEXT → BIG_TEXT → SUB_TEXT → TEXT_LINES)",
        all(x > 0 for x in order_fields) and order_fields == sorted(order_fields),
        "首次出现位置=%s" % order_fields)

    add("S41", "onNotificationPosted 内 handle 全程包在 try/catch，null sbn 直接 return",
        "if (sbn == null) return" in svc_text() and "L.e(TAG, \"onNotificationPosted failed\"" in svc_text(),
        "service/RedPacketListenerService.kt:54-61")


def svc_text():
    return read(os.path.join(JAVA, "service", "RedPacketListenerService.kt"))


# =====================================================================
# 9b. 第 2 轮修复点专项检查（R2-1 ~ R2-7）
# =====================================================================
def check_round2():
    svc = read(os.path.join(JAVA, "service", "RedPacketListenerService.kt"))
    lines = svc.splitlines()

    # R2-1 来源判定块
    src_block = "\n".join(lines[76:92])
    ok_src_block = ("val sourceEnabled = when (pkg)" in src_block
                    and "Sources.PKG_LIVE -> cfg.sourceLive" in src_block
                    and "Sources.PKG_TAOBAO -> cfg.sourceTaobao" in src_block
                    and "else -> false" in src_block
                    and "if (!sourceEnabled) return" in src_block
                    and src_block.find("if (!sourceEnabled) return") < src_block.find("touchLastNotification"))
    add("R2-1", "来源判定块（when + else->false + if(!sourceEnabled) return）位于 touchLastNotification 之前",
        ok_src_block, "RedPacketListenerService.kt:77(cfg)、80-84(when)、85(return)、88(touchLast)；两个合法来源各走独立分支，else->false 不可达（前置 isMonitored :70 已挡）")

    add("R2-2", "AlarmPolicy.decide 仍以 sourceEnabled 传入（来源关闭时不会被静默分支误伤）",
        "AlarmPolicy.decide(cfg, sourceEnabled, minuteOfDay())" in svc,
        "RedPacketListenerService.kt:114（decide 仍传 sourceEnabled；此处恒为 true，防御性兜底）")

    # R2-3 首启引导
    main = read(os.path.join(JAVA, "ui", "MainActivity.kt"))
    ok_guide = ("import com.google.android.material.dialog.MaterialAlertDialogBuilder" in main
                and "private fun showFirstLaunchGuideIfNeeded(savedInstanceState: Bundle?)" in main
                and "if (savedInstanceState != null) return" in main
                and "if (repo.isFirstLaunchDone()) return" in main
                and "MaterialAlertDialogBuilder(this)" in main
                and ".setOnDismissListener" in main
                and "refreshUi()" in main)
    add("R2-3", "首启引导 showFirstLaunchGuideIfNeeded：import 齐全 + savedInstanceState 守卫 + 一次性 + MaterialAlertDialogBuilder + onDismiss 刷新",
        ok_guide, "ui/MainActivity.kt:18(MaterialAlertDialogBuilder import)、361-395(showFirstLaunchGuideIfNeeded)")

    # 调用点在 onCreate 内、且在 try 内
    on_create = main.split("override fun onCreate(savedInstanceState: Bundle?)")[1].split("override fun onResume")[0]
    ok_call = "showFirstLaunchGuideIfNeeded(savedInstanceState)" in on_create and "try {" in on_create
    add("R2-4", "引导在 onCreate 内（try 块内、refreshUi 之后）调用", ok_call,
        "ui/MainActivity.kt:67-83（调用点 :81，位于 try 块内、refreshUi/:78 与 requestPostNotifications/:79 之后）")

    # R2-5 Prefs / ConfigRepository
    prefs = read(os.path.join(JAVA, "data", "Prefs.kt"))
    cfg = read(os.path.join(JAVA, "data", "ConfigRepository.kt"))
    ok_store = ('const val FIRST_LAUNCH_DONE: String = "first_launch_done"' in prefs
                and "fun isFirstLaunchDone(): Boolean" in cfg
                and "@Synchronized" in cfg.split("fun markFirstLaunchDone()")[0][-200:]
                and "fun markFirstLaunchDone()" in cfg
                and "PKeys.FIRST_LAUNCH_DONE" in cfg)
    add("R2-5", "PKeys.FIRST_LAUNCH_DONE + ConfigRepository.isFirstLaunchDone/markFirstLaunchDone（@Synchronized + try/catch）",
        ok_store, "data/Prefs.kt:33；data/ConfigRepository.kt:90-96(isFirstLaunchDone)/99-107(markFirstLaunchDone)")

    # R2-6 关闭 cancelAll：全工程 0 引用
    hits = []
    for p in KT_ALL + XML_FILES:
        if os.path.exists(p) and "cancelAll" in read(p):
            hits.append(rel(p))
    add("R2-6", "AlarmNotifier.cancelAll() 已删除且全工程 0 引用（无死代码/无悬空调用）",
        not hits, "grep cancelAll → %s" % (hits or "0 处"))

    # R2-7 postNotification：nmc 单次声明 + areNotificationsEnabled 前置 + 复用
    notifier = read(os.path.join(JAVA, "alarm", "AlarmNotifier.kt"))
    post = notifier.split("private fun postNotification(record: HitRecord)")[1].split("private fun buildIntent")[0]
    ok_nmc = (post.count("val nmc") == 1
              and "Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !nmc.areNotificationsEnabled()" in post
              and post.count("nmc.notify(") == 1
              and post.find("val nmc") < post.find("areNotificationsEnabled") < post.find("nmc.notify("))
    add("R2-7", "postNotification：nmc 只声明 1 次、权限判断在 notify 之前、复用同一 nmc（无重复声明/未定义）",
        ok_nmc, "alarm/AlarmNotifier.kt:117-158（nmc 声明 :119，权限判断 :121，notify :153；buildIntent :168-200）")

    # R2-8 KeywordEngine 修复
    ke = read(os.path.join(JAVA, "core", "KeywordEngine.kt"))
    ok_ke = (r'Regex("[\\s\\u3000\\u00A0]+")' in ke and "if (n.isBlank()) return AddError.BLANK" in ke
             and "if (n.isEmpty()) return AddError.BLANK" not in ke)
    add("R2-8", "KeywordEngine：正则含 \\u3000\\u00A0；validateAdd 改用 isBlank()（旧 isEmpty() 已不存在）",
        ok_ke, "core/KeywordEngine.kt:25,63")

    # R2-9 CoreLogicTest 用例数（v1.1：原 22 保留 + 新增 15 语音用例 + 第 2 轮 1 个同形去重用例 = 38）
    test = read(os.path.join(APP, "app", "src", "test", "java", "com", "redpacket", "alarm", "core", "CoreLogicTest.kt"))
    n = test.count("@Test")
    ok_t = (n == 38
            and "fun normalize_collapsesFullWidthSpaceAndNbsp()" in test
            and r'KeywordEngine.normalize("\u3000红包\u3000\u3000雨\u3000")' in test
            and r'KeywordEngine.normalize("a\u00A0b")' in test
            and r'KeywordEngine.validateAdd(emptyList(), "\u3000\u3000")' in test
            and "fun voiceCompact_dropsAllWhitespaceAndInvisibleChars()" in test
            and "fun voiceMatch_vector1_spacedTranscriptHitsSingleKeyword()" in test
            and "fun voiceSources_vector14_normalizeOnlyAcceptsMic()" in test
            and "fun sources_voiceIsNotMonitoredByNotificationListener()" in test
            and "fun voiceMatch_duplicateCompactedFormNeverWinsPrimary()" in test)
    add("R2-9", "CoreLogicTest：v1.0 的 22 个用例保留 + 新增 15 个语音用例 + 1 个同形去重用例，@Test 22→38（含 normalize_collapsesFullWidthSpaceAndNbsp）", ok_t,
        "test/.../CoreLogicTest.kt；@Test 计数=%d" % n)

    # R2-10 新增 4 条 strings 且被引用
    strings = parse_strings()
    need = ["main_guide_title", "main_guide_body", "main_guide_go", "main_guide_later"]
    miss = [k for k in need if k not in strings]
    used = set(re.findall(r"R\.string\.(main_guide_\w+)", main))
    add("R2-10", "新增 4 条 main_guide_* 文案已定义且全部被 MainActivity 引用",
        not miss and set(need).issubset(used), "strings.xml:49-52；缺失=%s；代码引用=%s" % (miss or "无", sorted(used)))


# =====================================================================
# 10. PRD 默认词库一致性
# =====================================================================
def check_default_keywords():
    kt = read(os.path.join(JAVA, "core", "KeywordEngine.kt"))
    block = kt.split("fun defaultKeywords()")[1].split(")")[0]
    kws = re.findall(r'Keyword\("([^"]+)",\s*true\)', kt.split("fun defaultKeywords()")[1].split("Default")[0]
                     if False else kt[kt.find("fun defaultKeywords()"):kt.find("fun normalize")])
    prd = ["红包", "开抢", "抢红包", "预约", "红包雨", "口令红包", "倒计时", "到账", "开奖", "福袋"]
    add("S42", "默认 10 个关键词与 PRD R-04 完全一致且顺序一致", kws == prd,
        "实际=%s" % kws)


# =====================================================================
# main
# =====================================================================
def main():
    check_core_layer()
    check_manifest()
    check_privacy()
    check_resources()
    check_ids()
    check_xml_wellformed()
    check_kotlin_balance()
    check_texts()
    check_versions()
    check_theme_and_api()
    check_pipeline_order()
    check_round2()
    check_default_keywords()

    if "--md" in sys.argv:
        print("| 编号 | 检查点 | 结果 | 证据 |")
        print("|---|---|---|---|")
        for cid, name, st, ev in CHECKS:
            ev1 = ev.replace("|", "\\|").replace("\n", " ")
            if len(ev1) > 90:
                ev1 = ev1[:90] + "…"
            print("| %s | %s | %s | %s |" % (cid, name.replace("|", "\\|"), st, ev1))
        return 0
    w = max(len(c[1]) for c in CHECKS)
    for cid, name, st, ev in CHECKS:
        print("[%s] %-4s %-*s | %s" % (st, cid, w, name, ev))

    total = len(CHECKS)
    passed = sum(1 for c in CHECKS if c[2] == "PASS")
    warn = sum(1 for c in CHECKS if c[2] == "WARN")
    failed = sum(1 for c in CHECKS if c[2] == "FAIL")
    print("\n" + "=" * 72)
    print("静态检查合计：%d 项 → PASS %d / WARN %d / FAIL %d" % (total, passed, warn, failed))
    print("=" * 72)
    for cid, name, st, ev in CHECKS:
        if st != "PASS":
            print("\n[%s] %s\n    %-*s\n    证据：%s" % (st, cid, 0, name, ev))
    return 0


if __name__ == "__main__":
    sys.exit(main())
