# 红包提醒（RedPacketAlarm）v1.1

> 一个纯粹「只听声音、只响提醒」的本地 Android 小工具：当手机收到**点淘 / 手机淘宝**的直播红包类通知，**或者**主播在直播里喊出「抢红包」时，用**响铃 + 震动 + 高优先级通知**把你叫回直播间。
>
> **本 App 只做提醒，不会自动抢红包。** 它不点击、不跳转、不模拟任何操作，点通知也只会帮你打开 App，剩下的要你自己来。

- 包名：`com.redpacket.alarm`　应用名：`红包提醒`　最低系统：Android 8.0（API 26）
- 工程目录：`AndroidApp/`（标准 Android Studio 工程，Kotlin + XML View + Material 3）
- 版本：**v1.1**（`versionCode = 2`）。v1.1 新增「直播语音提醒」：本地离线语音识别（Vosk 中文小模型），**不联网**
- 第三方依赖只有两个**离线**库：`com.alphacephei:vosk-android:0.3.75` + `net.java.dev.jna:jna:5.18.1`（无统计 / 无崩溃上报 / 无网络 SDK）

---

## 1. 它做什么 / 不做什么

**功能（v1.0 P0 + P1 + v1.1 语音提醒 全量）**

| 能力 | 说明 |
| --- | --- |
| 通知使用权引导 | 首页状态卡实时显示「通知使用权 已授权/未授权」「监听服务 运行中/未运行」，一键跳系统「通知使用权」设置页 |
| 监听来源开关 | 默认监听 `com.taobao.live`（点淘）与 `com.taobao.taobao`（手机淘宝），可分别开关；其余包名的通知一律忽略 |
| 关键词匹配 | 默认 10 个词（红包 / 开抢 / 抢红包 / 预约 / 红包雨 / 口令红包 / 倒计时 / 到账 / 开奖 / 福袋），可增删、可启用停用，匹配「标题 + 正文」，忽略大小写与首尾空格 |
| 提醒三开关 | 提示音 / 震动 / 悬浮通知（高优先级）各自独立，改了立即生效，无需保存 |
| 冷却去重 | 同一来源 + 同一命中词，冷却期内（默认 15 秒，5~120 秒可调）只提醒一次 |
| 命中记录 | 最近 50 条（时间 / 来源 / 标题 / 正文 / 命中词 / 触发的提醒方式），可点开看详情、可清空，超 50 条自动淘汰最旧 |
| 总开关 | 关闭后不响铃、不震动、不弹通知、不写记录（语音监听会立即停止） |
| 夜间静默（P1） | 默认 23:00–08:00，可改时间；静默期内只写记录，不响铃不震动不弹通知 |
| 提醒音选择（P1） | 从系统通知音里选一个，选完立即生效 |
| 点击通知跳转（P1） | 点提醒通知直接打开点淘 / 手机淘宝（按来源包名 `getLaunchIntentForPackage`，失败回退本 App） |
| 关键词测试器（P1） | 输入一段文案，实时高亮命中了哪些词，并告诉你「会触发哪种提醒」 |
| **直播语音提醒（v1.1）** | 首页「直播语音提醒」卡片手动开启：用**离线**语音识别听手机正在播放的声音，命中**同一套关键词**后走**同一条**提醒链路（提示音 / 震动 / 高优先级通知 / 冷却 / 静默 / 命中记录） |
| 隐私页 | 「关于与隐私」列明权限清单与能力边界 |

**它明确不做（硬边界）**

- ❌ 不做无障碍服务、不读屏、不采集屏幕内容（不截图、不做 OCR、不采集也不保存屏幕画面）；内部音频模式虽经系统授权弹窗（附带录屏授权语义），但代码**只取声音、不取画面**，音频不落盘
- ❌ 不保存、不回放、不导出音频；不保存识别原文（不提供转写历史）
- ❌ 不自动点击、不自动跳转、不模拟操作、不做自动化抢红包
- ❌ 不抓包、不调淘宝任何接口、不读 Cookie、不逆向
- ❌ **Manifest 里没有 `INTERNET` / `ACCESS_NETWORK_STATE` / `RECEIVE_BOOT_COMPLETED`**，全工程 0 个网络 API；不做开机自启、不在后台自动开启语音监听、不做唤醒词常驻监听
- ❌ 不云同步、不登录注册、不采集上传

**Manifest 实际声明了这 6 条权限**：`VIBRATE`、`POST_NOTIFICATIONS`（Android 13+ 发通知）、`RECORD_AUDIO`（内部音频与麦克风两种来源都需要，仅在开启语音监听时运行时申请）、`FOREGROUND_SERVICE`、`FOREGROUND_SERVICE_MICROPHONE`、`FOREGROUND_SERVICE_MEDIA_PROJECTION`（后两条 Android 14+ 前台服务类型必需），以及监听服务上的 `BIND_NOTIFICATION_LISTENER_SERVICE`（按系统要求作为 service 属性声明，不在 `uses-permission` 里）。

---

## 2. 直播语音提醒（v1.1 新功能）

### 2.1 它怎么工作

1. 你在首页「直播语音提醒」卡片点 **开始语音监听**（必须**手动**开启，不会自动开）。
2. App 校验总开关 → 校验模型在包里 → 首次弹一次说明 → 按选择的**音频来源**申请权限（麦克风权限 / 系统录屏-音频捕获授权）。
3. 启动一个**前台服务**（常驻通知「直播语音监听中」+「停止」按钮），在后台线程解包模型、加载 Vosk 中文小模型、开音频流。
4. 采到的音频在**内存里**流式识别（16kHz 单声道 16bit），识别文本先删掉所有空白（Vosk 中文输出词间带空格，如「抢 红 包」）再走**同一份关键词列表**匹配。
5. 命中 → 冷却（「语音来源 + 最长命中词」，默认 15 秒）→ 静默时段裁决 → 写入命中记录（来源显示「直播语音」）→ 走与通知完全相同的提醒（提示音 / 震动 / 高优先级通知，标题「红包提醒 · 直播语音」，正文「主播语音提到「抢红包」」）。
6. 点「停止」/ 点常驻通知的「停止」/ 系统状态栏结束投屏内录 / 关闭总开关 / 出错 → **立即停止**并释放音频与识别引擎、移除常驻通知。

> ⚠️ 仅作提醒参考：识别有秒级延迟，背景音乐大 / 口音重 / 语速快时可能漏报，「红包」这类短词更容易误报。觉得吵就删减关键词。

### 2.2 两种音频来源

| 来源 | 系统要求 | 原理 | 适用 | 注意 |
| --- | --- | --- | --- | --- |
| **内部音频**（默认） | Android 10（API 29）及以上 | `MediaProjection` + `AudioPlaybackCapture` 捕获本机媒体播放声 | 外放或**戴耳机**都可用，最准确 | 每次开始都要你确认系统授权弹窗；Android 14+ 为单次授权（每次开始都要重新授权）；直播 App 若禁止内录则捕获为静音 |
| **麦克风** | Android 8（API 26）及以上 | `AudioRecord` 拾取手机**外放**的声音 | Android 10 以下**唯一**可选；内录无声时的兜底 | 需要 `RECORD_AUDIO`；**戴耳机或环境嘈杂时基本无效** |

- 来源选择会记住上一次（存 `config_json` 的 `voiceSource`），重启 App 后保留。
- 监听运行中来源单选会置灰，要先点「停止」才能切换。
- Android 10 以下「内部音频」不可选，自动强制麦克风。

### 2.3 首次使用步骤

1. 打开 App → 在首页找到「直播语音提醒（离线识别）」卡片（在「监听来源」下面、「关键词」上面）。
2. 选音频来源（默认「内部音频」；Android 10 以下只能选「麦克风」）。
3. 点 **开始语音监听** → 第一次会弹一次说明（为何要授权 / 音频只在本机内存识别 / 如何停止），点「我知道了，继续」。
4. 按系统弹窗授权：首次会先申请**麦克风权限**（内部音频的音频捕获也需要它）；内部音频模式随后弹出系统**录屏 / 音频捕获**授权（只取声音、不取画面）。
5. 状态行变成「状态：正在监听直播语音（内部音频）」，通知栏出现「直播语音监听中」常驻通知；打开点淘看直播即可。

### 2.4 如何停止

- 首页语音卡 → **停止**；
- 或点通知栏常驻通知里的 **停止**；
- 或从系统状态栏的投屏/内录开关点「停止」（会提示「录屏或音频捕获授权已结束」）；
- 或把首页 **总开关** 关掉；
- 或出现任何错误会自动停止并给出中文原因。

> 停止后状态行回「状态：已停止」，常驻通知与系统状态栏的内录标识都会消失。失败原因会保留在状态行，直到你下次开始；**出错时主按钮会变成「重新开始」**，点它即按上次选择的来源重新走一遍授权与启动。

### 2.5 离线模型说明

- 模型放在 `AndroidApp/app/src/main/assets/model-cn/` 下（Vosk 中文小模型 `vosk-model-small-cn-0.22`）。本机工程与 CI 构建出的 APK 里都包含它；**Git 仓库不提交这 66MB 二进制**，克隆后执行一次 `bash scripts/fetch_model.sh` 即可自动下载、校验并解压到位（GitHub Actions 构建时也会自动执行该脚本）：
  - 共 **14 个文件**、约 **66 MB**，目录结构：`am/`、`conf/`、`graph/`、`ivector/`、`README`；
  - 打包文件 sha256（用于核对仓库里的模型没被替换/损坏）：
    `3af8b0e7e0f835ae9d414ce5df580237a3cfb08d586c9fbbb0f7ff29ad5b14ba`
  - 校验示例（在 `AndroidApp/` 下）：`find app/src/main/assets/model-cn -type f | wc -l` 应为 14；`du -sh app/src/main/assets/model-cn` 应约 66M。
- 首次开启语音监听时，App 会把 `assets/model-cn/**` 解压到应用私有目录 `filesDir/vosk_model/`（只解压一次；成功后才写 `.unpacked_v1` 标记）。**不会**使用外部存储，也**不依赖**模型目录里的 `uuid` 文件（所以没用 `StorageService`）。
- 若模型缺失（有人误删了 assets），界面会显示「未找到语音模型」并禁用开始按钮，**其余功能完全不受影响**。
- 如何重新获取模型（例如误删或想升级模型）：
  1. 下载 `https://alphacephei.com/vosk/models/vosk-model-small-cn-0.22.zip`；
  2. 解压，把 `vosk-model-small-cn-0.22/` 里的 `am/`、`conf/`、`graph/`、`ivector/`、`README` 直接放到 `AndroidApp/app/src/main/assets/model-cn/` 下（即路径是 `assets/model-cn/am/...`，**不要再套一层** `vosk-model-small-cn-0.22/`）；
  3. 重新安装 App（模型是打包进 APK 的，改 assets 必须重装）。

---

## 3. 工程结构

```
AndroidApp/
├─ settings.gradle.kts / build.gradle.kts / gradle.properties
├─ gradle/wrapper/gradle-wrapper.properties        （wrapper jar 见「构建步骤」第 2 步）
├─ app/
│   ├─ build.gradle.kts / proguard-rules.pro
│   └─ src/
│       ├─ main/
│       │   ├─ AndroidManifest.xml
│       │   ├─ assets/model-cn/                    （Vosk 中文小模型，14 文件 / 66MB）
│       │   ├─ java/com/redpacket/alarm/
│       │   │   ├─ core/     Models.kt · KeywordEngine.kt · CooldownTracker.kt · QuietHours.kt
│       │   │   │            AlarmPolicy.kt · VoiceTranscriptMatcher.kt
│       │   │   ├─ data/     Prefs.kt · ConfigRepository.kt · HitLogRepository.kt
│       │   │   ├─ alarm/    AlarmNotifier.kt · SoundPlayer.kt
│       │   │   ├─ voice/    VoiceModelStore.kt · VoiceAudioSource.kt · VoskEngine.kt
│       │   │   ├─ service/  RedPacketListenerService.kt · VoiceMonitorService.kt
│       │   │   ├─ ui/       MainActivity.kt · KeywordsActivity.kt · AdvancedActivity.kt · AboutActivity.kt
│       │   │   │            · HitAdapter.kt · KeywordAdapter.kt · PermissionHelper.kt
│       │   │   └─ util/     L.kt
│       │   └─ res/
│       │       ├─ layout/     activity_main · activity_keywords · activity_advanced · activity_about · item_hit · item_keyword
│       │       ├─ values/     strings.xml · colors.xml · themes.xml
│       │       ├─ drawable/   ic_launcher_foreground.xml · ic_stat_alarm.xml
│       │       └─ mipmap-anydpi-v26/  ic_launcher.xml · ic_launcher_round.xml
│       └─ test/java/com/redpacket/alarm/core/CoreLogicTest.kt   （core 纯逻辑单测，可选）
```

分层与依赖是严格单向的：`ui/ → data|alarm|service|voice → core/`。
**`core/` 里没有任何 `import android.*`**，是纯 Kotlin 逻辑（关键词匹配 / 语音文本压缩匹配 / 冷却 / 静默时段 / 动作裁决），可以脱离 Android 单独跑单测。

版本矩阵：AGP 8.5.2 / Gradle 8.7 / Kotlin 1.9.24 / JDK 17 / compileSdk 34 / targetSdk 34 / minSdk 26，
依赖：`core-ktx 1.13.1`、`appcompat 1.7.0`、`material 1.12.0`、`recyclerview 1.3.2`、`com.alphacephei:vosk-android:0.3.75@aar`、`net.java.dev.jna:jna:5.18.1@aar`（测试用 junit 4.13.2）。

---

## 4. 构建步骤

1. **装好 Android Studio**（Koala 2024.1 或更新），确认 `Settings → Build Tools → Gradle` 用的 JDK 是 **17**（Studio 自带 JBR 17 即可，不用再装）。
2. **打开工程**：`File → Open`，选 `AndroidApp/` 这个目录（不是选里面的 `app/`）。
   - ⚠️ 仓库里**故意没有伪造 `gradle/wrapper/gradle-wrapper.jar`**（二进制，不能手写）。直接用 Android Studio 打开工程时会自动补齐 wrapper；如果你更习惯命令行，也可以在本工程目录执行一次：
     ```bash
     gradle wrapper --gradle-version 8.7
     ```
     或者从任意一个已有 Android 工程里把 `gradle/wrapper/gradle-wrapper.jar` 和 `gradlew`、`gradlew.bat` 复制过来。
3. **等 Gradle Sync 完成**（首次会下载 AGP 8.5.2、Kotlin 1.9.24、Gradle 8.7、4 个 AndroidX 依赖，**以及 v1.1 新增的 `vosk-android:0.3.75` 与 `jna:5.18.1`**，均来自 Maven Central，需联网 —— 注意这是**构建期**联网，App 运行期不联网）。
   - 新增依赖在 `app/build.gradle.kts`：
     ```kotlin
     implementation("com.alphacephei:vosk-android:0.3.75@aar")
     implementation("net.java.dev.jna:jna:5.18.1@aar")
     ```
   - `defaultConfig` 里加了 ABI 过滤：`abiFilters` 只保留 `arm64-v8a`、`armeabi-v7a`（Vosk 原生库只有 arm 版本；**x86 模拟器能装能开，但语音链路会初始化失败**，其余功能正常）。
   - **APK 体积会明显增大**：66MB 模型 + Vosk/JNA 原生库，debug APK 约 100MB+，属正常现象。
4. 手机开「USB 调试」连上（推荐真机，arm64），点 **Run ▶**（`app` 配置）即可安装运行。

想跑核心逻辑单测（可选）：`./gradlew testDebugUnitTest`，或在 Studio 里右键 `CoreLogicTest.kt` → Run（含 v1.1 的语音文本匹配向量）。

> 包里没有任何 png：启动图标是纯 XML 的 Adaptive Icon（`mipmap-anydpi-v26` + Vector 前景），通知小图标是单色 Vector。minSdk 26 下这样已覆盖全部机型（v1.1 新增的常驻通知复用同一个 `ic_stat_alarm`）。

---

## 5. 首次使用 4 步（通知监听）

> 首次启动会先弹一个**一次性说明对话框**（说明它只听通知不抢红包 / 需要通知使用权 / Android 13+ 要允许通知 / 可选开直播语音提醒），点「去开启权限」会直接跳到系统通知使用权列表，点「稍后」也能在首页状态卡再进；这个对话框只弹一次。

1. **开通知使用权**：打开 App → 首页状态卡点「去开启权限」→ 在系统「通知使用权」列表里找到「红包提醒」并打开 → 返回 App，状态卡应变绿（「运行中」）。若显示「未运行」，点「重新开启监听」，等 1 秒会自动复检。
2. **Android 13+ 允许通知**：首次进入 App 会弹通知权限申请（`POST_NOTIFICATIONS`），**必须点允许**，否则命中时只能响铃震动、弹不出通知（语音监听的常驻通知也会看不到）。
3. **确认点淘 / 手机淘宝的通知没被关掉**：系统设置 → 应用 → 点淘（或手机淘宝）→ 通知管理，确保「允许通知」和对应通知渠道开着。如果这两个 App 的通知本身被系统拦了，本 App 自然也收不到。
4. **防杀后台**：系统设置 → 应用 → 红包提醒 → 电池 → 选「不限制 / 允许后台运行」，并在厂商的「自启动管理」里允许本 App 自启动。**关掉电池优化后监听服务才不会被频繁解绑**（这一步只影响稳定性，不影响隐私）。

---

## 6. 怎么自测（不用等真正的红包）

**6.1 通知链路（v1.0）**

1. 打开 **高级设置 → 关键词测试器**，输入一段真实感文案，比如：
   `【直播间】口令红包来了，倒计时 3 秒，手慢无`
2. 点「测试」。命中的词会被高亮，下面会写：
   - `命中 N 个关键词：…`
   - `主要命中词：口令红包`（命中词里最长的那个，也是冷却用的 key）
   - `将触发：提示音 + 震动 + 悬浮通知`（受三个开关与静默时段影响；静默时段内会提示「只记录，不提醒」）
3. 想验证整条链路：用另一台手机给你发一条包含关键词的短信 / 通知？—— 注意本 App **只监听点淘与手机淘宝**，其他包名一律忽略。所以真正验证时，只能靠这两个 App 自己的推送（比如预约一个直播红包），或者等它们推运营活动通知。

**6.2 语音链路（v1.1）—— 3 步自测法**

1. 首页「直播语音提醒」卡 → 选「内部音频」→ 点 **开始语音监听** → 按提示授权（首次先麦克风权限，再系统录屏/音频捕获弹窗）。
2. 等状态行变成「状态：正在监听直播语音（内部音频）」，然后**用另一台手机 / 音箱在手机边上播放一段读出「抢红包」的中文语音**（或随便播一个中文直播/视频，里面有主播喊「抢红包」「红包雨」「口令红包」）。
3. 预期：几秒内响起提示音 + 震动 + 弹出「红包提醒 · 直播语音 / 主播语音提到「抢红包」」，首页「最近命中记录」新增一条来源为「直播语音」的记录；点「停止」后常驻通知消失、状态回「已停止」。

> 自测用的语音最好**清晰、连续、外放音量够大**；「红包」两个字短，容易和别的词混淆，先用「抢红包 / 口令红包 / 红包雨」这种长词验证。为了不打扰，可先把冷却秒数调到 15（默认）或更大。

---

## 7. 常见问题（FAQ）

**Q1：命中了我为什么什么都没听见？**
按顺序排查：① 首页总开关是否打开；② 「提醒方式」里的提示音/震动开关；③ 是否处于夜间静默时段（高级设置里能看到起止时间，静默期只写记录不提醒）；④ 冷却期内（默认 15 秒）同一来源同一命中词只响一次（**语音命中的 key 是「语音来源 + 最长命中词」**，与通知命中互不干扰）；⑤ 关键词是否被停用。

**Q2：语音监听了，但一直没反应 / 提示「长时间未捕获到声音」？**
- 内部音频模式长时间（约 12 秒）全是静音 → 卡片提示行会变成「长时间未捕获到声音：点淘可能禁止内录，建议改用麦克风」。**这是已知降级路径**：直播 App 若声明了 `FLAG_SECURE` 或走了被排除的音频路径，系统就不会把声音给到 AudioPlaybackCapture。
- 处理：点「停止」→ 来源改选 **麦克风** → 重新开始（需要外放声音够大）。
- 另外确认手机媒体音量不是静音、没有开勿扰模式屏蔽系统声音。

**Q3：戴耳机时怎么用？**
**只能用「内部音频」。** 麦克风模式下手机没有外放声音，麦克风拾不到直播声，基本无效（界面上也这么写着）。内部音频捕获的是系统播放流，戴耳机一样能识别。

**Q4：Android 14 上为什么每次开始都要重新授权录屏？**
Android 14 起系统把 MediaProjection 授权改成**单次有效**（一次授权只能用一次 / 到期即失效），App 无法绕过。所以每次点「开始语音监听」都会重新弹一次授权弹窗；如果授权期间或运行中被系统回收，会提示「录屏或音频捕获授权已结束：请重新点『开始语音监听』并重新授权」。

**Q5：Android 10 以下能用吗？**
能，但**只能用麦克风**。「内部音频」需要 Android 10（API 29）的 AudioPlaybackCapture，低于 10 时该选项会置灰并提示；App 会自动强制走麦克风。

**Q6：耗电和发热？**
语音监听是**高功耗路径**：持续采集 + 实时识别。中端机预估约 5%~10%/小时，同时会有可感知的发热（待真机标定）。**不用时请立刻点「停止」**——本 App 只在你手动开启期间运行，停止后释放音频与识别引擎，不做开机自启/后台常驻/唤醒词监听。

**Q7：识别准不准？会不会误报漏报？**
Vosk 中文小模型是**离线小模型**，对直播口播的召回有限：背景音乐大、口音重、语速快时漏报明显；「红包」这类两个字短词更容易误报（说到「包红包」「红包券」也会命中）。缓解办法：把容易误报的短词停用，只留「抢红包」「口令红包」「红包雨」等更具体的词；**界面与本文档都写明「仅作提醒参考」**。识别有秒级延迟（典型 ≤2 秒，不含冷却），听到提醒时红包可能已经开始了几秒。

**Q8：怎么确认模型确实在包里？**
两种办法：① 仓库里 `AndroidApp/app/src/main/assets/model-cn/` 应有 14 个文件、约 66MB（sha256 见 §2.5）；② 装好后首页语音卡若显示「未找到语音模型」并禁用开始按钮，就是模型不在包里（重新按 §2.5 放置并重装）。也可以看 APK 里的 `assets/model-cn/` 目录。

**Q9：语音识别会录音、上传吗？**
不会。音频只在**内存**里喂给 Vosk 识别，不写文件、不回放、不导出，也**不保存识别原文**；命中记录只存「时间 / 来源=直播语音 / 音频来源（内部音频或麦克风）/ 命中词 / 触发的提醒动作」。App 没有 `INTERNET` 权限，没有任何网络代码。

**Q10：点了通知，只打开 App，没直接进点淘？**
说明 `getLaunchIntentForPackage("com.taobao.live")` 拿不到启动 Intent（比如该 App 被卸载/被停用）。此时会回退打开本 App。装了点淘 / 手机淘宝后正常会直接跳到对方 App；**语音命中的提醒通知优先打开点淘**。

**Q11：状态卡一直显示「未运行」（黄）？**
小米 / 华为 / OPPO / vivo 会杀后台进程并解绑监听服务。处理：应用详情页 → 电池 → 不限制；允许自启动 / 后台运行；多任务里给本 App 加锁。再回到 App 点「重新开启监听」。

**Q12：通知不弹（但响铃震动正常）？**
Android 13+ 没给 `POST_NOTIFICATIONS` 权限，通知会被系统静默丢弃。去系统设置 → 应用 → 红包提醒 → 通知，打开总开关。另外 Android 12+ 悬浮通知由系统「通知 → 悬浮通知」总开关控制，需用户自己允许。

**Q13：想换关键词 / 觉得太吵？**
首页 → 「关键词」→ 管理：加词、删词、把某个词停用（停用后不再触发）。删错了可以点 Snackbar 的「撤销」。「恢复默认关键词」会重置成默认 10 个词（有二次确认）。**语音提醒与通知监听共用这一份关键词列表**。

**Q14：冷却时长怎么改？**
高级设置 → 冷却秒数，输入 5~120 之间的数字后点「应用」；超出范围会自动钳制到 5 或 120 并提示。语音命中与通知命中共用这个秒数。

**Q15：在别的 ROM 上高优先级通知不弹横幅？**
极少数 ROM 对「渠道静默 + 手动播放声音」的组合处理不一致。可以先把「提醒方式」里的震动保持打开——本 App 的震动是代码主动执行（`Vibrator`/`VibratorManager`），与渠道属性无关。

**Q16：数据存在哪？会被上传吗？**
全部存在本机 `SharedPreferences`（文件名 `redpacket_alarm_prefs`，`MODE_PRIVATE`）与私有目录 `filesDir/vosk_model/`（仅模型文件），`android:allowBackup="false"` 不参与云备份。没有网络代码，也没有统计 SDK，没有任何上传路径。

---

## 8. 隐私声明（v1.1 更新）

- **不联网**：Manifest 里没有 `INTERNET` / `ACCESS_NETWORK_STATE`，全工程 0 个网络 API。
- **语音只在内存中离线识别**：不保存录音、不保存识别原文、不上传；不提供转写历史，也不回放。
- **只取声音、不取画面**：内部音频模式经系统「录屏/音频捕获」弹窗授权（Android 系统把媒体播放音频捕获归在 MediaProjection 授权里），但代码只创建音频采集（`AudioPlaybackCaptureConfiguration`），**不创建 VirtualDisplay、不取任何屏幕画面、不截图、不做 OCR**。
- **权限最小化**：只有 §1 列的 6 条权限 + 通知监听服务绑定；不申请 `INTERNET` / `ACCESS_NETWORK_STATE` / `RECEIVE_BOOT_COMPLETED` / `SYSTEM_ALERT_WINDOW` / `BIND_ACCESSIBILITY_SERVICE` / `WRITE_EXTERNAL_STORAGE`。
- **只提醒，不操作**：通知命中与语音命中都只响铃 / 震动 / 弹通知 / 写记录，不自动点击、不自动抢红包、不自动跳直播间。
- **数据只在本机**：配置与命中记录在 `SharedPreferences`（命中记录只存时间 / 来源 / 命中词 / 标题正文或固定文案 / 动作 token），模型在 `filesDir/vosk_model/`，`allowBackup=false` 不参与云备份。
- **可控**：语音监听必须**手动开启**、前台服务常驻通知可一键停止、不使用时会释放音频与识别引擎与模型内存。

---

## 9. 声明

**本 App 只做提醒，不会自动抢红包。** 它做且只做两件事：① 把你手机已经收到的、来自点淘 / 手机淘宝的通知读一遍；② 在你手动开启语音监听期间，把你手机正在播放的声音在内存里离线识别一遍。命中你设置的关键词就响铃、震动、弹一条提醒通知。它不点击、不跳转、不模拟手势、不读屏、不截图、不录画面、不联网、不上传任何数据。所有配置与记录只保存在你自己的手机里。

---

## 10. GitHub 自动构建与下载 APK（不用自己装 Android Studio）

- 仓库：<https://github.com/Royal230741811/redpacket-alarm>
- 每次推送 `main` 分支（或在 Actions 页面手动触发 `Build APK`）都会在 GitHub 云端自动完成：安装 JDK 17 + Android SDK 34 + Gradle 8.7 → 下载并校验 Vosk 中文模型 → 跑核心单测（`testDebugUnitTest`，38 个用例）→ 构建 debug APK → 发布到 Releases。
- 直接下载试用（手机浏览器打开即可）：
  - 最新版直链：<https://github.com/Royal230741811/redpacket-alarm/releases/latest/download/HongBaoTixing-v1.1.apk>
  - Releases 页面：<https://github.com/Royal230741811/redpacket-alarm/releases>
- Actions 页面还能下载每次构建的 Artifact（需登录 GitHub）：<https://github.com/Royal230741811/redpacket-alarm/actions>
- 说明：自动构建的 APK 统一使用**固定调试签名**（首次构建生成 keystore 后由 Actions 缓存复用，并用 `apksigner` 重签校验），后续版本可直接覆盖安装；如系统仍提示签名不一致，卸载旧版再装新版。模型不提交进 Git，由 `scripts/fetch_model.sh` 在构建前下载（地址：`https://alphacephei.com/vosk/models/vosk-model-small-cn-0.22.zip`，sha256 见 §2.5）。
