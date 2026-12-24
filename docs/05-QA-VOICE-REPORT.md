# QA 独立验证报告 — 红包提醒 v1.1「直播语音提醒」

| 项 | 内容 |
|---|---|
| 被验证对象 | `AndroidApp/`（v1.1，59 文件；`versionCode=2` / `versionName="1.1"`） |
| 需求依据 | `docs/01-PRD.md` v1.1 §7（V-01~V-10）；`docs/02-ARCHITECTURE.md` v1.1 §10~§18；`docs/voice-sequence.mermaid` |
| 验证人 | software-qa-engineer（独立、怀疑式复核；未改任何工程源码/assets） |
| 验证日期 | 本次会话 |
| 环境限制 | 本机 **无 JDK / Gradle / Android SDK / Kotlin 编译器**：无法真编译、无法跑 `testDebugUnitTest`、无真机。采用「逐文件读码 + Python 3.13 静态审计 + 逐行 Python 逻辑镜像」 |
| 新增脚本 | `docs/qa/verify_voice_matcher.py`、`docs/qa/verify_voice_static.py`、`docs/qa/verify_static_v11.py`（旧脚本 `verify_static.py` 原样保留未改） |
| 报告 | `docs/05-QA-VOICE-REPORT.md`（本文件） |

---

## 1. 结论摘要

### 1.1 统计与结论

| 脚本 | 项数 | PASS | WARN | FAIL |
|---|---:|---:|---:|---:|
| `verify_core_vectors.py`（v1.0 旧脚本原样重跑，回归） | 156 | 156 | 0 | 0 |
| `verify_core_test_parity.py`（v1.0 旧脚本原样重跑，回归） | 80 断言 | 80 | 0 | 0 |
| `verify_static_v11.py`（旧静态检查 v11 适配版） | 53 | 51 | 2 | 0 |
| `verify_voice_matcher.py`（v1.1 匹配器镜像 + 单测重放） | 93 | 93 | 0 | 0 |
| `verify_voice_static.py`（v1.1 静态/生命周期/UI/文档审计） | 106 | 100 | 4 | 2 |
| **合计** | **488** | **480** | **6** | **2** |

**结论：不能判全绿，路由 → Send To Engineer（1 个 P0 功能阻断 + 1 个 P1 并发缺陷）。**
其余（v1.0 旧功能回归、Manifest/隐私红线、资源一致性、Vosk/JNA 集成、Android 14 FGS 顺序、通知/记录链、配置兼容、README/隐私口径）静态审计全部通过；`CoreLogicTest` 新增 15 个语音用例经 1:1 镜像重放 93/93 一致，测试本身未写错。

### 1.2 问题分级清单（详见 §6）

- **P0（1）R-00：** `voice/VoiceAudioSource.kt` 打开 `AudioRecord` 后**从未调用 `startRecording()`**（`openMic()` / `openInternalApi29()` 都在 `state==STATE_INITIALIZED` 校验后直接 `return rec`）；`service/VoiceMonitorService.kt:504` 直接 `rec.read(...)` → 按 Android 契约返回 `ERROR_INVALID_OPERATION(-3)` → `captureLoop` 命中 `n<0` → `fail(R.string.voice_err_read)` → 语音监听**一开始就失败退出**，V-03/V-05 功能不可用（不崩溃）。
- **P1（1）R-01：** `service/VoiceMonitorService.kt:233-246` worker `finally` 先置 `workerAlive=false / workerSubmitted=false` 再做 `cleanupResources()`+`stopSelf()`，且 `stopSelf()` 不带 `startId`、`onStartCommand` 的 `startId` 参数未使用；叠加 `handleStart` 的 `workerAlive` 分支（:188-197）直接 `stopSelf()` 丢弃新开始 → **快速「停止→再开始」** 时新会话会被旧 worker 的 `cleanupResources()`（停掉新 projection、把 `stoppedByUs` 置 true）与旧 `stopSelf()`（触发 `onDestroy` 关新资源）**静默杀掉**，或新开始被直接丢弃。
- **P2（7）**：P2-1 权限文案「仅选麦克风时申请」与实现（两条路径都先申请 RECORD_AUDIO）不一致；P2-2 `pendingVoiceStart`/`suppressVoiceRadio` 死状态；P2-3 重复 `ACTION_START` 重置常驻通知文案；P2-4 `read()` 返回 0 无退避；P2-5 `onDestroy` 状态回写与 worker `fail()` 的理论竞争；P2-6 `primaryKeyword` 在同形重复词下可能取到不在 `matched` 的带空格变体（cooldown key 分裂）；P2-7 PRD §7.4 错误态按钮文案「重新开始」与架构/实现「开始语音监听」不一致。
- **路由判定：Send To Engineer**（修 R-00 + R-01，补丁片段见 §6.2）；无需 QA 自修测试（本轮脚本初版 3 处误报已在交付前修正并复跑，见 §8.3）。
- **P0 之外的编译性风险**：无（`org.vosk.*` 签名按已核实事实核对、companion `private set` 从外类赋值、匿名对象调私有方法等均为 Kotlin 合法写法；但**真编译仍是未验证项**）。

---

## 2. 检查项清单（V1-01 ~ V1-106）

> 由 `python docs/qa/verify_voice_static.py --md` 生成（证据列已截断到 90 字符，完整证据见脚本终端输出）。

| 编号 | 检查点 | 结果 | 证据 |
|---|---|---|---|
| V1-01 | Manifest uses-permission 恰 6 条且与架构 §14 完全一致 | PASS | 实际 6 条=['android.permission.FOREGROUND_SERVICE', 'android.permission.FOREGROUND_SERVICE_ME… |
| V1-02 | 零红线权限（INTERNET/ACCESS_NETWORK_STATE/RECEIVE_BOOT_COMPLETED/BIND_ACCESSIBILITY_SERVICE/SYSTEM_ALERT_WINDOW/WRITE_EXTERNAL_STORAGE） | PASS | 违规=无 |
| V1-03 | VoiceMonitorService 声明：exported=false + foregroundServiceType=mediaProjection\|microphone + 无 intent-filter | PASS | 声明=<service android:name=".service.VoiceMonitorService" android:exported="false" android:f… |
| V1-04 | RedPacketListenerService 声明保持 v1.0（BIND_NOTIFICATION_LISTENER_SERVICE + exported=true + intent-filter） | PASS | 声明=<service android:name=".service.RedPacketListenerService" android:exported="true" andro… |
| V1-05 | RedPacketListenerService.kt 字节未改（sha256 == 580f02bf…51551） | PASS | sha256=580f02bf607d01124e2150131176f094445ea416fef28728370f1e4c65451551 |
| V1-06 | 4 个 Activity 均注册且仅 MainActivity exported=true | PASS | activities=[('.ui.MainActivity', 'true'), ('.ui.KeywordsActivity', 'false'), ('.ui.Advance… |
| V1-07 | 全工程（kt/xml/gradle）0 个网络 API（HttpURLConnection/OkHttp/Socket/WebView/URL…） | PASS | 命中=无 |
| V1-08 | 全工程 0 个自动点击/无障碍/读屏/截图/OCR/VirtualDisplay API | PASS | 命中=无 |
| V1-09 | 0 个 StorageService / externalFilesDir / 外部存储 API（模型只落 filesDir） | PASS | 命中=无 |
| V1-10 | MediaProjection 仅出现在预期 4 文件，且无 VirtualDisplay/读屏调用 | PASS | 文件=['MainActivity.kt', 'Models.kt', 'VoiceAudioSource.kt', 'VoiceMonitorService.kt']；引用数=1… |
| V1-11 | AudioPlaybackCaptureConfiguration 只在 voice/VoiceAudioSource.kt 使用 | PASS | 命中文件=['VoiceAudioSource.kt'] |
| V1-12 | MediaProjectionManager.getMediaProjection( 只在 VoiceMonitorService 调用 | PASS | 命中文件=['VoiceMonitorService.kt'] |
| V1-13 | createScreenCaptureIntent( 只在 MainActivity 调用（每次开始都新取 token，不缓存 resultData） | PASS | 命中文件=['MainActivity.kt']；Service 内调用=无（仅注释提及） |
| V1-14 | core/ 共 6 个文件全部无 import android.* | PASS | 文件=['AlarmPolicy.kt', 'CooldownTracker.kt', 'KeywordEngine.kt', 'Models.kt', 'QuietHours.k… |
| V1-15 | VoiceTranscriptMatcher 仅 import java.util.Locale（纯 JDK） | PASS | imports=['java.util.Locale'] |
| V1-16 | voice/ 恰 3 个文件（VoiceModelStore/VoiceAudioSource/VoskEngine）且仅 Android 适配层 | PASS | 文件=['VoiceAudioSource.kt', 'VoiceModelStore.kt', 'VoskEngine.kt'] |
| V1-17 | 关键文件 import 齐全（ServiceInfo/MediaProjectionManager/ContextCompat/Vosk/JSONObject/Radiogroup…） | PASS | 缺失=无 |
| V1-18 | versionCode=2 / versionName="1.1"（v1.1 增量） | PASS | versionCode=2 versionName=1.1 |
| V1-19 | abiFilters 仅 arm64-v8a / armeabi-v7a（位于 defaultConfig.ndk） | PASS | abis=['arm64-v8a', 'armeabi-v7a'] |
| V1-20 | 依赖恰为 v1.0 四个 + vosk-android@aar + jna@aar + junit，无其他新增/打包配置 | PASS | deps=['androidx.core:core-ktx:1.13.1', 'androidx.appcompat:appcompat:1.7.0', 'com.google.a… |
| V1-21 | SDK/JDK 版本未变（compileSdk 34 / targetSdk 34 / minSdk 26 / JDK17） | PASS | AndroidApp/app/build.gradle.kts |
| V1-22 | 所有 PendingIntent 的 flags 均含 FLAG_IMMUTABLE（AlarmNotifier 2001 / 服务 3003+3002） | PASS | flags 定义=[('AlarmNotifier.kt', 'val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIn… |
| V1-23 | PendingIntent 创建点共 5 处（服务 2 + 通知 3），无遗漏裸创建 | PASS | 创建次数=5；位置=['AlarmNotifier.kt:5 import android.app.PendingIntent', 'AlarmNotifier.kt:167 * … |
| V1-24 | requestCode 3003(content)/3002(stop)/2001(通知) 互不冲突且与架构一致 | PASS | SVC REQ_CONTENT=3003、REQ_STOP=3002；NOTIF REQUEST_CODE=2001 |
| V1-25 | FLAG_UPDATE_CURRENT 存在（服务与通知两端） | PASS | service=True notifier=True |
| V1-26 | 模型目标目录只取 filesDir/vosk_model（无外部存储） | PASS | VoiceModelStore.kt:39 |
| V1-27 | 标记 .unpacked_v1：存在即复用；成功后才写；失败删标记+清理半成品 | PASS | 标记=True；copy<marker：True |
| V1-28 | ensureUnpacked @Synchronized + @Throws(IOException)；isBundled 四目录判定 + 缓存 | PASS | ensureUnpacked 前注解=['    @Synchronized', '    @Throws(IOException::class)'] |
| V1-29 | 递归复制用 assets.list 遍历、无硬编码文件清单、去掉 model-cn/ 前缀 | PASS | 递归=list+subDir；dest 名=True |
| V1-30 | assets/model-cn 恰 14 个文件、65.13MB（68292271 字节）、顶层含 README/am/conf/graph/ivector 且无 uuid | PASS | count=14 total=68292271 top=['README', 'am', 'conf', 'graph', 'ivector'] |
| V1-31 | assets 清单（14 文件 / 大小）与 Vosk vosk-model-small-cn-0.22 结构一致，无异常增删 | PASS | 清单=README(82), am/final.mdl(15901896), conf/mfcc.conf(153), conf/model.conf(289), graph/Gr… |
| V1-32 | 14 个 XML 全部良构（ElementTree） | PASS | 错误=无 |
| V1-33 | strings.xml 共 153 条（新增 voice 相关 47 条），全部被引用且无重复 | PASS | 总数=153 新增=47 未引用=无 |
| V1-34 | getString 格式化实参数与 strings 占位符一致（检查 23 处带占位符调用） | PASS | 不一致=无 |
| V1-35 | strings 无裸 % / 未转义单引号（XML 已能解析，& 已转义） | PASS | 问题=无 |
| V1-36 | 布局无硬编码颜色（#RGB）且无硬编码中文文案 | PASS | 颜色=无 中文=无 |
| V1-37 | 新增 6 个 id 在布局与 MainActivity 双向存在 | PASS | 布局 voice 相关 id=['btnVoiceToggle', 'rbVoiceInternal', 'rbVoiceMic', 'rgVoiceSource', 'tvVoi… |
| V1-38 | 所有 findViewById(R.id.*) 均命中各自布局（6 对，含 MainActivity 新增 6 个） | PASS | 问题=无 |
| V1-39 | 语音卡位置在「监听来源」卡之后、「关键词入口」卡之前 | PASS | 偏移 sources=10117 < voice=12766 < keyword=15966 |
| V1-40 | 语音卡控件：RadioGroup 竖向 + 2 RadioButton + 状态/按钮/提示 + 文案引用齐全 | PASS | activity_main.xml |
| V1-41 | about_privacy/permission/boundary 与 main_guide_body 已按 PRD §7.5 改写 | PASS | 缺失=无 |
| V1-42 | 文案无 v1.0 过时表述（不含…麦克风 / 无前台服务 / 仅声明两权限） | PASS | 命中=无 |
| V1-43 | 权限文案与实际申请路径核对：实现两条路径都先确保 RECORD_AUDIO，但 about_permission_body 写「仅选『麦克风』音频来源时申请」 | WARN | 文案=「麦克风（仅选「麦克风」音频来源时申请）」；实现 MainActivity.continueStartVoice 对内部音频也先申请 → 文案不准确（P2） |
| V1-44 | 新增 47 个 voice 相关 key 全部存在（无遗漏/无拼写差异） | PASS | 缺失=无 |
| V1-45 | onStartCommand：null/未知 action → stopSelf；START/STOP 分派；异常兜底 fail+stopSelf；返回 START_NOT_STICKY | PASS | VoiceMonitorService.kt:108-114 |
| V1-46 | 未调用 super.onStartCommand（无需），无 onCreate 覆写（不在 onCreate new Executor） | PASS | super=False onCreate=False |
| V1-47 | handleStart 顺序：isActive 守卫 → workerAlive 守卫 → state=STARTING → startForeground → attachProjection → worker.execute | PASS | 偏移 isActive=11 workerAlive=294 state=929 startFG=1023 attach=1201 exec=1482 |
| V1-48 | startForegroundCompat：internal→MEDIA_PROJECTION(API29+, 3 参)；mic→MICROPHONE(API30+, 3 参)；API≤29 mic 2 参 | PASS | 类型分支与 SDK 守卫齐全（VoiceMonitorService.kt:627） |
| V1-49 | attachProjection：API<29 直接 fail；resultData null / projection null / register 异常 → fail 且 stop 清理 | PASS | VoiceMonitorService.kt:265-289 |
| V1-50 | Android 14 顺序硬要求：startForeground（:211）< getMediaProjection（:279）< worker.execute（:227 调用行） | PASS | startForegroundCompat@211, getMediaProjection@279, worker.execute@227 |
| V1-51 | worker finally：workerAlive=false → workerSubmitted=false → cleanupResources → stopSelf | PASS | 偏移 alive=258 submitted=298 cleanup=372 stopSelf=569 |
| V1-52 | 【并发风险】worker 收尾先清 workerAlive/workerSubmitted 再做 cleanupResources+stopSelf，且 stopSelf() 不带 startId → 与新的 ACTION_START 竞态 | FAIL | 实现现状：alive/ submitted 在 cleanup（可能数十~数百 ms）之前置 false；新 ACTION_START 可穿过守卫并 startForeground… |
| V1-53 | handleStopAction：requestStop + 无 worker 时本线程 cleanup+stopSelf（避免残留） | PASS | VoiceMonitorService.kt:305 |
| V1-54 | requestStop：非 ERROR 才回 IDLE 并清 lastError；ERROR 保留；stopRequested + closeAudio + 撤前台通知 | PASS | VoiceMonitorService.kt:322 |
| V1-55 | fail(res)：先置 ERROR+lastError 再收尾；worker 未投递时才本线程 cleanup+stopSelf（幂等） | PASS | VoiceMonitorService.kt:341 |
| V1-56 | cleanupResources @Synchronized 幂等：closeAudio → engine.close → stoppedByUs=true(先) → unregister → projection.stop | PASS | 顺序 stoppedByUs@cu=441 < stop@cu=677 |
| V1-57 | closeAudio @Synchronized：先取走 record 再 stop+release（可打断阻塞 read，幂等） | PASS | VoiceMonitorService.kt:390 |
| V1-58 | captureLoop：2048 short/块；read 阻塞；n>0 静音统计+accept+命中处理；n==0 continue；n<0 且非主动停止 → fail(read) | PASS | VoiceMonitorService.kt:500-524 |
| V1-59 | 静音统计仅内部音频：\|采样\|<300 整块静音累计；≥192000(12s@16k) → silentHint；非静音/麦克风清零 | PASS | 阈值 SILENCE_THRESHOLD=300、SILENT_SAMPLES_THRESHOLD=192000（VoiceMonitorService.kt:536） |
| V1-60 | handleHypothesis 顺序：压缩/去重 → masterEnabled 拦截 → match → 冷却 voice\|primary → decide(cfg,true) → append → count → notifyHit | PASS | VoiceMonitorService.kt:565-598 |
| V1-61 | 命中记录字段：sourcePackage=voice、title/text 固定文案、keyword=primary、actions=actionsOf(plan)、冷却用 cfg.cooldownSeconds | PASS | VoiceMonitorService.kt:586-598 |
| V1-62 | 日志不打印识别原文（服务/引擎无 L.* 含 text/partial/result）；记录 text 为固定文案 | PASS | 命中=无；hit 日志仅 kw=primaryKeyword |
| V1-63 | 命中处理不使用任何文件/prefs 写识别原文（仅 hitRepo.append(record) 固定文案） | PASS | VoiceMonitorService.kt:595 |
| V1-64 | AlarmPolicy 用当前分钟（Calendar.HOUR_OF_DAY*60+MINUTE），与通知链路口径一致 | PASS | AndroidApp/app/src/main/java/com/redpacket/alarm/service/VoiceMonitorService.kt |
| V1-65 | onDestroy：停采→cleanup→撤前台→cancel(3001)→仅 active 回 IDLE（ERROR 保留）→shutdownNow→super | PASS | VoiceMonitorService.kt:140-174 |
| V1-66 | ERROR 状态不被 onDestroy 覆盖（失败原因保留到下次 ACTION_START） | PASS | VoiceMonitorService.kt:160-165 |
| V1-67 | companion 状态四字段 @Volatile + private set；isActive；cooldown/notifier 进程级共享（不在 onCreate new） | PASS | VoiceMonitorService.kt:729-796 |
| V1-68 | 常量与架构一致：FGS_NOTIFY_ID=3001、CHANNEL_ID=voice_monitor、ACTION_*、EXTRA_* | PASS | companion 常量 |
| V1-69 | 常驻通知：标题 voice_fgs_title、正文随状态、Ongoing/OnlyAlertOnce/PRIORITY_LOW/CATEGORY_SERVICE、contentIntent→MainActivity、stop action→ACTION_STOP | PASS | VoiceMonitorService.kt:681-709 |
| V1-70 | 常驻通知渠道：IMPORTANCE_LOW + 无声/无震动/无角标 + 幂等（已存在直接 return） | PASS | VoiceMonitorService.kt:661 |
| V1-71 | updateFgsNotification 全程 try/catch；Android 13+ 无 POST_NOTIFICATIONS 时不因 notify 崩 | PASS | VoiceMonitorService.kt:651 |
| V1-72 | API 33+ 用 getParcelableExtra(String, Class)；旧版走弃用重载（@Suppress） | PASS | VoiceMonitorService.kt:714 |
| V1-73 | startMic/startInternal 用 ContextCompat.startForegroundService 且带正确 extra；stop 用 ACTION_STOP + 失败回退 stopService | PASS | VoiceMonitorService.kt:805-835 |
| V1-74 | MediaProjection.Callback.onStop：stoppedByUs 时忽略，否则 fail(projection_stopped)；回调派发到主线程 Handler | PASS | VoiceMonitorService.kt:95-99 |
| V1-106 | 【P0 缺失】AudioRecord 打开后必须 startRecording()（否则 read() 返回 ERROR_INVALID_OPERATION，采集链必败） | FAIL | VoiceAudioSource.openMic / openInternalApi29 均只做构造+state 校验后直接 return；VoiceMonitorService.… |
| V1-75 | 【健壮性观察】captureLoop 对 read 返回 0 直接 continue（无退避/无连续 0 计数）→ 采集流异常持续返回 0 时可能忙等占 CPU | WARN | VoiceMonitorService.kt:519-521：n==0 立即下一轮；按 AudioRecord 文档 n==0 通常只在缓冲区=0 时出现，风险低（P2 观察） |
| V1-76 | Prefs：10 个常量（FILE + 9 key），新增 VOICE_GUIDE_DONE="voice_guide_done" | PASS | 常量=10：['FILE', 'CONFIG', 'KEYWORDS', 'HITS', 'TODAY_DATE', 'TODAY_COUNT', 'LAST_NOTIFY_AT'… |
| V1-77 | ConfigRepository 读侧：voiceSource 缺省/非法 → VoiceSources.normalize(optString(..., INTERNAL)) | PASS | data/ConfigRepository.kt:160 |
| V1-78 | ConfigRepository 写侧：configToJson 写 voiceSource（normalize）+ normalizeConfig 兜底 | PASS | 写 configToJson + normalizeConfig 共 2 处 normalize(cfg.voiceSource) |
| V1-79 | isVoiceGuideDone 默认 false / markVoiceGuideDone @Synchronized + try/catch | PASS | data/ConfigRepository.kt:111-122 |
| V1-80 | v1.0 配置字段/关键词/冷却/静默逻辑未变（无 voiceEnabled，未新增第二套配置） | PASS | config keys 全在；voiceEnabled 出现=False |
| V1-81 | MainActivity 6 个语音视图字段齐全且 bindViews 全部 findViewById | PASS | ui/MainActivity.kt:64-223 |
| V1-82 | refreshVoiceCard 状态行/颜色映射与 §11.5 表一致（IDLE/STARTING/LOADING/LISTENING/ERROR + bundled 可点性） | PASS | ui/MainActivity.kt:369-456 |
| V1-83 | 提示行优先级：no_model > mic_only > no_audio > running > default | PASS | 偏移 3349/3430/3503/3605/3672 |
| V1-84 | 800ms 轮询：onResume 启动、onPause/onDestroy removeCallbacksAndMessages；VOICE_POLL_INTERVAL_MS=800 | PASS | ui/MainActivity.kt:177(onResume) / :184(onPause) |
| V1-85 | 点击流程次序：运行中→stop（300ms 后刷新）；总开关关→toast；模型缺→toast；首次→说明弹窗→继续 | PASS | ui/MainActivity.kt:509-532 |
| V1-86 | continueStartVoice：两条路径都先确保 RECORD_AUDIO；mic→startMic；internal→每次新建 createScreenCaptureIntent 走授权 | PASS | ui/MainActivity.kt:546-573 |
| V1-87 | RECORD_AUDIO 回调：授予→继续启动；拒绝→toast_voice_audio_denied + 不启动 + pending 复位 | PASS | ui/MainActivity.kt:94 |
| V1-88 | 录屏授权回调：仅 RESULT_OK + data 才 startInternal；取消/异常→toast_projection_denied 且不启动 | PASS | ui/MainActivity.kt:110 |
| V1-89 | 首次语音说明：不可取消；正按钮标记后继续、负按钮只标记不启动；savedInstanceState 重建不重复弹 | PASS | ui/MainActivity.kt:589-617 |
| V1-90 | 来源单选切换：运行中→拒绝+toast+回填；空闲→normalize 后持久化 voiceSource | PASS | ui/MainActivity.kt:636 |
| V1-91 | 总开关关闭且语音监听 active → 立即 VoiceMonitorService.stop(this) | PASS | ui/MainActivity.kt:480-492 |
| V1-92 | 【代码气味】pendingVoiceStart 只写不读（流程靠 launcher 回调推进）；suppressVoiceRadio 只读不写（已改用摘监听器） | WARN | pendingVoiceStart：写 7 / 读 0；suppressVoiceRadio：写 0 / 读 1 → 死状态（P2，无功能影响） |
| V1-93 | PermissionHelper.hasRecordAudio：ContextCompat.checkSelfPermission + == PERMISSION_GRANTED + try/catch | PASS | ui/PermissionHelper.kt:24-31 |
| V1-94 | 语音记录在详情/列表中展示正常：Sources.displayName('voice')==直播语音；showHitDetail 未改（固定文案 title/text） | PASS | core/Models.kt:93；ui/MainActivity.kt:676-697 |
| V1-95 | AlarmNotifier 通知：voice→标题 notif_title_voice + 正文 notif_voice_body_fmt(keyword)；tag=voice、id=1001；live/taobao 分支未变 | PASS | alarm/AlarmNotifier.kt:126-159 |
| V1-96 | buildIntent：voice → 优先生效点淘(PKG_LIVE)，未装回退本 App，再回退空 Intent（不崩） | PASS | alarm/AlarmNotifier.kt:174-206 |
| V1-97 | 未新增通知渠道（仅 redpacket_alarm）；POST_NOTIFICATIONS 判断与 SoundPlayer/vibrate/三开关逻辑未变 | PASS | 渠道创建 1 处；notifyHit 跳过逻辑保留 |
| V1-98 | CoreLogicTest @Test 共 37 个（v1.0 22 + v1.1 新增 15） | PASS | @Test=37；语音相关=15：['voiceCompact_dropsAllWhitespaceAndInvisibleChars', 'voiceMatch_vector1_… |
| V1-99 | 新增 15 个语音用例覆盖 §17 向量 1-14 + compact + 去重 + VoiceSources | PASS | 15/15 存在 |
| V1-100 | CoreLogicTest 语法面：import 齐全（assertEquals/False/NotNull/Null/True/Test）、无未闭合括号/字符串、无 Android 依赖 | PASS | test/.../CoreLogicTest.kt |
| V1-101 | 全部 25 个 Kotlin 文件括号/引号平衡（main 24 + test 1） | PASS | 问题=无 |
| V1-102 | README 覆盖 V-10 要求：模型/路径/校验/依赖/ABI/构建/停止方式/FAQ/隐私口径（25 检查点） | PASS | 缺失=无 |
| V1-103 | README 无 v1.0 过时表述（不申请麦克风/无前台服务/仅监听通知两权限） | PASS | 命中=无 |
| V1-104 | README 说明「语音只在内存识别、不写文件」与实现一致（实现无录音/原文落盘） | PASS | README §6.2/§8/Q9 |
| V1-105 | 【文档一致性观察】PRD §7.5 写「RECORD_AUDIO 仅麦克风模式申请」，实现两条路径都申请（README 已如实写明「内部音频的音频捕获也需要它」） | WARN | PRD/架构 §14 与实现差异；实现为技术必需（AudioPlaybackCapture 亦需 RECORD_AUDIO），但 §about_permission_body / … |

### 2.1 旧静态脚本 v11 复跑（`verify_static_v11.py`，53 项 → 51 PASS / 2 WARN / 0 FAIL）

相对 `verify_static.py` 的**合法预期调整**（仅此 4 处，其余断言逐字保留）：

1. S1：`core/` 文件数 5 → **6**（新增 `VoiceTranscriptMatcher.kt`）；
2. S9：点击/读屏模式去掉 `MediaProjection`（v1.1 合法用于 `AudioPlaybackCapture`），改为检查 `VirtualDisplay` / `createVirtualDisplay` / `takeScreenshot` / `ImageReader` / `captureScreen`；
3. S10：依赖白名单追加 `com.alphacephei:vosk-android:0.3.75@aar`、`net.java.dev.jna:jna:5.18.1@aar`（共 7 条）；
4. R2-9：`@Test` 22 → **37**，并追加断言 4 个新语音用例名存在。

剩余 2 个 WARN 均为 v1.0 既有提示级：`tilKeyword`（布局有、代码未引用，v1.0 遗留）、`gradle-wrapper.jar/gradlew` 缺失（已在 README 写明，需 Android Studio 补齐）。

### 2.2 旧功能回归（重点）

| 回归点 | 方法 | 结果 | 证据 |
|---|---|---|---|
| `RedPacketListenerService.kt` 字节未改 | sha256 | PASS | `580f02bf607d01124e2150131176f094445ea416fef28728370f1e4c65451551` |
| 通知链路语义（过滤→来源开关→touchLast→master→匹配→去重→冷却→decide→落库→提醒） | `verify_core_vectors.py` + v11 S35~S41、R2-1~R2-8 | PASS | 156/156；S35 行号链 68<70<74<75<85<88<91<94<97<98<103<108<114<124<125<127 |
| `CoreLogicTest` v1.0 的 22 个用例断言未被改坏 | `verify_core_test_parity.py`（80 断言重放） | PASS | 80/80 一致，0 冲突 |
| `Sources.isMonitored("voice")==false`（语音记录不回流通知链路） | 镜像 + 源码 | PASS | `core/Models.kt:102`；`verify_voice_matcher.py` C 组 |
| 配置兼容：旧 `config_json` 无 `voiceSource` → `internal`；非法值 → `internal`；`save` 回读一致；其余字段不动 | 源码逐行 + `V1-77/78/80` | PASS | `data/ConfigRepository.kt:160-162 / 239 / 262-268` |
| `connect`/渠道/三开关/静默/冷却 5~120/发布上限 50 | v11 S26~S34、S38 | PASS | 见 v11 输出 |
| 4 条 about/guide 文案已按 PRD §7.5 改写，无「不含…麦克风」旧表述 | `V1-41/42` | PASS | `strings.xml:155-159,50` |

---

## 3. VoiceTranscriptMatcher 向量结果表（Python 1:1 镜像）

镜像实现要点（严格照 `core/VoiceTranscriptMatcher.kt:34-87`）：`compact` 去 7 个不可见字符 → `Regex("[\\s\\u3000\\u00A0]+").replace(..., "")` **删除全部空白**（Java 默认 `\s` 仅 ASCII 空白集合 + `\u3000` + `\u00A0`，不是 Unicode `\s`）→ `lowercase(Locale.ROOT)`；`match` 跳过 `!enabled` 与压缩后为空的关键词；`contains`；`matched` 按列表顺序、按压缩形式去重、展示 `kw.text.trim()`；`primary` 取 `display.length`（UTF-16）最长、严格大于（等长取靠前）。

| # | 输入（transcript / keywords） | 期望（PRD/架构） | Python 镜像 | 与 Kotlin 源码一致 | 符合 PRD |
|---|---|---|---|---|---|
| 1 | `"抢 红 包"` / `[抢红包]` | hit，matched=[抢红包]，primary=抢红包 | 同 | PASS | PASS |
| 2 | `"红 包 雨 来 了"` / 默认 10 词 | matched=[红包,红包雨]，primary=红包雨 | 同 | PASS | PASS |
| 3 | `"口 令 红 包 已 到 账"` / 默认词 | contains 口令红包，primary=口令红包 | 同 | PASS | PASS |
| 4 | `"\u3000抢\u3000红\u3000包\u3000"` / `[抢红包]` | 命中 | 同 | PASS | PASS |
| 5 | `"抢\u00A0红包"` / `[抢红包]` | 命中 | 同 | PASS | PASS |
| 6 | `"抢\u200B红包"` / `[抢红包]` | 命中（零宽被丢） | 同 | PASS | PASS |
| 7 | `"A B C"` / `[abc]` | 命中（小写+删空白） | 同 | PASS | PASS |
| 8 | `"红 包 开 抢 啦"` / `[红包(false),开抢(true)]` | 仅 开抢 | 同 | PASS | PASS |
| 9 | `""` / `null` / `"   "` | MatchResult(false,[],"") | 同 | PASS | PASS |
| 10 | `"抢 红 包"` / `[]` | 不命中 | 同 | PASS | PASS |
| 11 | `"随便说点什么"` / `["  ",""]` | 不命中（空关键词跳过） | 同 | PASS | PASS |
| 12 | `"红 包 开 抢"` / `[红包,开抢]` | matched=[红包,开抢]，primary=红包（等长靠前） | 同 | PASS | PASS |
| 13 | `"红包雨"` / `[红包,红包雨]` | primary=红包雨（最长） | 同 | PASS | PASS |
| 14 | `VoiceSources.normalize` | mic→mic；null/internal/INTERNAL/MIC/xx/""→internal；幂等 | 同 | PASS | PASS |
| E1 | `"抢 红 宝 包"` | compact=`抢红宝包`（**删除**而非折叠为空格） | 同 | PASS | PASS |
| E2 | `"红 包 开 抢"` / `[红包, 红 包, "  开抢  "]` | matched=[红包,开抢]；**primary=`红 包`（不在 matched 内）** | 同 | 源码行为（设计口径未覆盖重复词） | ⚠ 见 P2-6 |
| E3 | `"\u2003x"`（EM SPACE） | compact 保留 `\u2003`（不在正则） | 同 | 可接受（Vosk 不产出） | PASS（记录边界） |
| E4 | `"来 抢 红 包 啦"` / `[" 抢 红 包 "]` | 命中，matched/primary=`抢 红 包`（trim 原文） | 同 | PASS | PASS（备注：primary 带内部空格） |
| E5 | `"红包开抢"` / `[开抢,红包]` | 等长取靠前=`开抢` | 同 | PASS | PASS |
| E6 | 空/纯零宽+空白 transcript、只有停用词、关键词大小写/全角拉丁 | 全部按源码语义 | 同 | PASS | PASS |
| — | `CoreLogicTest` 新增 15 个 `@Test` 逐条断言重放 | 全部断言成立 | 93/93 PASS | 测试未写错 | PASS |

> 与 `KeywordEngine.match` 口径对照：同样是「忽略大小写/首尾空白后 `contains`、matched 列表顺序、展示 `trim()` 原文、primary 最长且等长取靠前、按规范化形式去重」；差异仅在 `compact` **删除**空白 vs `normalize` 折叠为单空格，符合架构 §11.2 约定。

---

## 4. 服务生命周期与并发审查专节（`service/VoiceMonitorService.kt` 853 行）

### 4.1 状态机（实际代码 vs 架构 §13.1）

| 迁移 | 代码位置 | 结论 |
|---|---|---|
| IDLE/ERROR → STARTING | `handleStart` :199-208（`normalize(extra)`、清 `stopRequested/stoppedByUs/lastProcessedCompact/silentHint/silentSamples/lastError`、`activeSource=src`） | 一致 |
| STARTING → startForeground 失败 → ERROR | :211-214 → `fail(voice_err_fgs)` | 一致 |
| STARTING → attachProjection 失败 → ERROR | :217-221 / :265-302 | 一致（`data==null`/`proj==null`/`registerCallback` 异常都 `fail(voice_err_projection)`，`registerCallback` 失败还 `proj.stop()` 防泄漏） |
| STARTING → LOADING → LISTENING | worker `runPipeline` :447-497（每步间检查 `stopRequested`） | 一致（但在 `read` 之前缺 `startRecording`，见 R-00） |
| LOADING → ERROR | `isBundled=false`→`voice_err_model_missing`；`ensureUnpacked` 异常→`voice_err_model_unpack`；`engine.load` 异常→`voice_err_asr_init`；开流失败/`rec==null`→`voice_err_audio_init` | 一致 |
| LISTENING → ERROR | `projection onStop`（非本方停）→`voice_err_projection_stopped`；`read<0` 且非主动停→`voice_err_read` | 一致 |
| 任意 → IDLE（用户停止） | `handleStopAction` → `requestStop`（`state != ERROR` 才回 IDLE 并清 `lastError`） | 一致 |
| ERROR 保留 | `onDestroy` :161-165 只把 `STARTING/LOADING/LISTENING` 回落 IDLE；`fail` 后 `stopRequested=true` 使 worker 退出但 state 仍 ERROR | 一致 |
| 重复 `ACTION_START`（active） | :181-187 只重发一次 `startForegroundCompat(activeSource)`，不建第二条流水线 | 一致（副作用见 P2-3） |
| 重复 `ACTION_START`（worker 尚未收尾，`workerAlive==true`） | :188-197 `stopSelf()` 并 return，**不置 state、不排队** | ⚠ 丢弃用户开始（R-01 的一部分） |

### 4.2 线程 / 锁

| 共享物 | 写方 | 读方 | 保护 | 结论 |
|---|---|---|---|---|
| `state/activeSource/lastError/silentHint` | 服务主线程、worker | Activity 主线程（800ms 轮询） | `@Volatile` + `private set` | 单字段原子，OK；`onDestroy` 读 st 后写回存在 P2-5 理论窗口 |
| `workerSubmitted/workerAlive` | 主线程（handleStart）/ worker finally | 主线程 | `@Volatile` | 标志语义存在 R-01 窗口 |
| `stopRequested/stoppedByUs/lastProcessedCompact` | 主线程、worker | 主线程、worker | `@Volatile` | 基本 OK；`stoppedByUs` 会被旧 cleanup 在新会话开始后重新置 true（R-01） |
| `record` | `installRecord`(worker) / `closeAudio`(主线程、cleanup) | `captureLoop`(worker，本地引用) | 服务锁 `@Synchronized` | 无死锁；`stop()/release()` 并发打断阻塞 `read`，属常规做法 |
| `projection` | `attachProjection`(主线程，**未加锁**) / `cleanupResources`(`@Synchronized`) | `runPipeline`(worker) | 仅 cleanup 持锁 | ⚠ 与 R-01 叠加：旧 cleanup 可能读到/清掉新 projection |
| `VoskEngine` | worker `load/accept`；主线程 `onDestroy → cleanup → close` | — | 引擎实例锁 `@Synchronized`（可重入） | 安全；`close` 最多等一次 `accept`（约百毫秒级），不会 native 崩溃 |
| `CooldownTracker` | — | — | `@Synchronized`（单例，key 前缀 `voice|`） | 与通知链互不干扰（通知 key 为 `<pkg>|kw`） |
| `AlarmNotifier` | — | — | `notifierOf(ctx)` `@Synchronized` 懒建单例（applicationContext） | 不在 `onCreate` new，无每会话 Executor 泄漏 |
| `worker` Executor | Service 实例字段，`onDestroy` `shutdownNow()` | — | — | 单实例用单线程；无 `onCreate` 覆盖；OK |

### 4.3 关键场景逐条走查

| 场景 | 走查路径 | 结论 |
|---|---|---|
| ① 正常启动（内部音频） | Activity 校验 → 权限(先 RECORD_AUDIO) → `createScreenCaptureIntent` → `startInternal` → `onStartCommand` → `handleStart`：`startForegroundCompat`(type=MEDIA_PROJECTION, API29+) → `attachProjection`（`getMediaProjection`+`registerCallback(main)`）→ `worker.execute` → `isBundled`→`ensureUnpacked`→`engine.load`→`openInternal`→`LISTENING`+改通知→`captureLoop` | 顺序全部符合 Android 14 要求；**但 `captureLoop` 首次 `read` 即因未 `startRecording()` 失败（R-00）** |
| ② 首页「停止」 | `stop()` → `ACTION_STOP` → `requestStop`(state→IDLE、`stopRequested=true`、`closeAudio` 解锁 read、`stopForeground+cancel(3001)`) → worker 跳出 → `finally` cleanup+stopSelf → `onDestroy` 兜底 | 清释放完整、幂等；无残留通知 |
| ③ 通知栏「停止」 | `PendingIntent.getService(3002, ACTION_STOP)` → 同 ②（通知 action 使用 `PendingIntent.getService`，service 已在运行，不触发后台启动限制） | 一致 |
| ④ 系统收回录屏/投屏（状态栏结束） | `MediaProjection.Callback.onStop`（主线程 Handler）→ `stoppedByUs==false` → `fail(voice_err_projection_stopped)`（ERROR 保留）→ `stopRequested`、`closeAudio`、撤前台 → worker `read` 返回错误但 `stopRequested` 为 true → 不再 `fail`，`finally` 清理+stopSelf | 一致（错误原因保留到下次开始） |
| ⑤ 模型缺失 | worker `isBundled=false` → `fail(voice_err_model_missing)` → state ERROR、撤前台 → finally cleanup+stopSelf | 一致，不影响通知监听 |
| ⑥ 解包失败/磁盘满 | `ensureUnpacked` 抛 `IOException`（已删标记与半成品目录）→ `fail(voice_err_model_unpack)` | 一致 |
| ⑦ ASR 初始化失败 | `engine.load` 抛 → 已 `close()` 半成品 → `fail(voice_err_asr_init)` | 一致 |
| ⑧ AudioRecord 初始化失败 | `openMic/openInternal` 抛 `IOException`（已 release 未初始化实例）→ `rec==null` → `fail(voice_err_audio_init)` | 一致 |
| ⑨ `read` 失败 | `n<0`（且非主动停）→ `fail(voice_err_read)` → break → finally | 一致；**当前因 R-00 每个会话都会落到这里** |
| ⑩ 加载/解包途中停止 | `requestStop` 置 `stopRequested`；worker 每步之间 `if (stopRequested) return`；`fail`/`requestStop` 只撤前台；finally cleanup+stopSelf | 一致（`assets` 复制循环本身不可中断：停止要等当前 `copyAssetTree` 返回后下一步才返回；`ensureUnpacked` 中途被打断不会写标记，下次重解——可接受，记为观察） |
| ⑪ **停止后立即开始**（R-01） | 旧 worker finally 第 1 行就 `workerAlive=false; workerSubmitted=false`，随后 cleanup（`engine.close`+`projection.stop` 可能几十~几百 ms）+`stopSelf()`。此时新 `ACTION_START`：`isActive()` 为 false → 通过 → `state=STARTING`、`startForeground`、`attachProjection`（写 shared `projection`、`stoppedByUs=false`）→ `worker.execute` 入队（单线程，排在旧任务之后）。随后旧 worker：`cleanupResources()` 把**新** `projection` 置 null 并 `stop()`、`stoppedByUs=true`；再 `stopSelf()` → 系统回调 `onDestroy()`：`stopRequested=true`、cleanup（关新引擎/新 projection）、`shutdownNow()`（新任务被丢弃或中断）、state 回 IDLE。**结果：用户点了「开始」，界面闪回「已停止」，无任何错误提示；若旧 cleanup 晚于新 `attachProjection`，新会话开流还会拿到 `projection==null` 走 `voice_err_audio_init`**。若新 `ACTION_START` 落在更早的 `workerAlive==true` 窗口，则直接走 :188-197 被丢弃并 `stopSelf()` | **FAIL（P1，R-01）**；且可通过「连点停止/开始（按钮 300ms 才刷新）」在真机触发 |
| ⑫ `onDestroy` 顺序 | `stopRequested=true` → `silentHint=false` → `cleanupResources`（closeAudio→engine.close→stoppedByUs=true→unregister→projection.stop）→ `stopForeground` → `cancel(3001)` → 仅 active 回 IDLE → `worker.shutdownNow()` → `super.onDestroy()` | 顺序正确；`cleanup` 早于 `shutdownNow`（避免线程被中断在 native）；worker 的 `finally` 再 cleanup 幂等 |
| ⑬ `fail()` 重入 | `fail` 从主线程（投影回调/onStartCommand catch）或 worker（runPipeline/captureLoop）调用；状态先写 ERROR 再收尾；`workerSubmitted` 决定清理归属；`projectionCallback` 用 `stoppedByUs` 屏蔽本方 stop | 幂等、无双 stopSelf（除 R-01 跨会话外）；`onDestroy` 与 worker `fail` 并发时有 P2-5 理论窗口 |

### 4.4 采集 / 命中链（逐行核对，除 R-00 外均通过）

- buffer：`ShortArray(VoiceAudioSource.BLOCK_SIZE)`（2048 short ≈128ms@16k）✓；`read(buf,0,buf.size)` 阻塞 ✓。
- 静音统计：仅 `voice==INTERNAL`；整块所有 `abs(sample) < 300` 才累加 `silentSamples += n`，`>=192000`（12s）置 `silentHint=true`；出现任一 `abs>=300` 即清零并 `silentHint=false`；麦克风每块重置 ✓（`V1-59`）。
- `accept` 异常吞掉不影响循环 ✓；`update.text.isNotBlank()` 才进 `handleHypothesis` ✓。
- `handleHypothesis`：`compact` 空/与 `lastProcessedCompact` 相同 → return（先更新去重值）→ `repo.load()` → `!masterEnabled` 直接 return（不匹配/不写/不提醒）→ `VoiceTranscriptMatcher.match(text, cfg.keywords)` → `!hit || primary 空` return → 冷却 `cooldown.key(PKG_VOICE, primary)` + `evaluate(cfg.cooldownSeconds*1000L)` → `AlarmPolicy.decide(cfg, true, minuteOfDay())` → `HitRecord(id=UUID, time=now, sourcePackage=voice, title=voice_record_title_fmt(来源标签), text=voice_record_text_fmt(primary), keyword=primary, actions=actionsOf(plan))` → `hitRepo.append` → `incrementTodayCount` → `notifierOf(this).notifyHit(record, plan, cfg)` ✓（`V1-60/61`）。
- 隐私：`record.text` 为固定模板（只含命中词，不含识别原文）；`lastProcessedCompact` 仅内存；无音频文件；日志只有 `kw=${m.primaryKeyword} reason=${plan.reason}`（命中词是用户配置词、非识别原文）；`VoskEngine` 不打印 json/result；无 SharedPreferences 写原文 ✓（`V1-62/63`）。
- 静默期：`AlarmPolicy` 返回全 false → 仍 `append`/`incrementTodayCount`，`actions=[]`，`notifyHit` 因三动作全 false 直接跳过 ✓。

---

## 5. PRD V-01~V-10 覆盖矩阵

| 编号 | 需求 | 判定 | 证据 / 说明 |
|---|---|---|---|
| V-01 | 首页语音卡（位置、说明、来源选择、状态行、按钮、提示行） | **PASS** | 布局卡在「监听来源」与「关键词入口」之间（偏移 10117<12766<15966）；文案含「仅作提醒参考…漏报或误报」；初始按钮 `main_voice_btn_start` |
| V-02 | 音频来源单选 + 持久化 + 运行中禁换 + Android 10 以下禁内部音频 | **PASS** | `voiceSource` 写/读经 `VoiceSources.normalize`；`onVoiceSourceChanged` 运行中 toast+回填；`sdkBelowQ` 时 `rbVoiceInternal.isEnabled=false` 并回填麦克风（`V1-82/90`） |
| V-03 | 开始/停止 + 按来源授权 + 取消不启动 + 停止释放 | **FAIL（P0 R-00）** | UI/权限/服务/停止/释放链路均 PASS（`V1-85~88`、§4.3 ②③）；但 **`AudioRecord` 未 `startRecording()`，首次 `read` 即失败**，功能实际不可用；另受 P1 R-01 影响「停止→立即开始」 |
| V-04 | 前台常驻通知（独立 `voice_monitor` 渠道、标题、来源、停止、点击回 App、IMPORTANCE_LOW 静默） | **PASS** | `V1-69/70`；渠道 `voice_monitor` `IMPORTANCE_LOW`+`setSound(null,null)`+`enableVibration(false)`+`setShowBadge(false)`，与 `redpacket_alarm` 独立；停止后 `stopForeground+cancel(3001)` |
| V-05 | 离线识别 + 同一关键词/匹配规则 + 冷却（来源+最长词）+ 静默/总开关 | **FAIL（P0 R-00 阻断）；逻辑本身 PASS** | 匹配/冷却/静默：镜像 93/93、`V1-60/61`、`Model` 语义与通知一致；但音频链路未启动（R-00）→ 端到端不可用；修复 R-00 后本项静态可判 PASS |
| V-06 | 命中记录（voice 来源、固定文案、不存原文）+ 提醒通知（标题/正文、点击优先点淘、回退本 App） | **PASS（静态）** | `V1-61/63/95/96`；记录 `sourcePackage=voice`、`title=主播语音（内部音频/麦克风）`、`text=离线识别到关键词「X」，未保存音频与识别原文`；通知 tag=`voice`/id=1001；`buildIntent` voice→`com.taobao.live`→回退本 App→空 Intent |
| V-07 | 错误处理与降级（模型缺失/解压失败/ASR 失败/AudioRecord 失败/授权收回）不崩、给建议、无残留 | **PASS（静态）** | 8 条 `voice_err_*` 均带下一步建议；每路径均 `fail`→撤前台→worker finally cleanup+stopSelf；`onDestroy` 兜底；无残留通知/FGS；通知监听链不受影响（R-00 只是转成 `voice_err_read`，不崩但有功能问题） |
| V-08 | 隐私页/首次引导更新 + 一次性语音说明 | **PASS，附 P2-1 文案偏差** | `V1-41/42/89`；4 条文案已重写、无旧「不含麦克风」；首次语音说明 `setCancelable(false)`、正/负按钮行为正确、`isVoiceGuideDone` 一次性、重建不重复弹；偏差：`about_permission_body`/`voice_guide_body` 仍写「仅麦克风模式申请麦克风权限」 |
| V-09 | 状态实时回显（准备中/加载/监听中(来源)/已停止/失败原因保留） | **PASS** | `V1-82/84`：800ms 轮询仅 resumed；状态/按钮/颜色映射与架构 §11.5 表逐格一致；ERROR 不被 onDestroy 覆盖；P2-3 重复 START 会短暂重置通知文案 |
| V-10 | README 使用说明（模型、放置、来源场景、FAQ、隐私） | **PASS** | `V1-102~104`：25 个检查点全中（14 文件/66MB/sha256 字符串/模型下载地址/放置路径/两依赖 @aar/ABI/wrapper 缺失/JDK17/Android14 每次授权/Android10 以下麦克风/内录无声→麦克风/耗电/漏报误报/只取声音不取画面）；无 v1.0 过时表述；`zip` 的 sha256 本身无法在本机复算（未验证项） |

---

## 6. 问题分级清单与修复建议

### 6.1 清单

| 编号 | 级别 | 位置 | 问题 | 证据 | 建议 |
|---|---|---|---|---|---|
| **R-00** | **P0** | `voice/VoiceAudioSource.kt:58-62`、`120-124`；`service/VoiceMonitorService.kt:504` | `AudioRecord` 构造并校验 `STATE_INITIALIZED` 后**未 `startRecording()`** 即返回；`captureLoop` 直接 `read` | `grep -rn "startRecording" AndroidApp/app/src/main/java` → 0 处；Android 契约：`AudioRecord.read` 在未 start 时返回 `ERROR_INVALID_OPERATION(-3)` → `n<0` → `fail(voice_err_read)`（`V1-106` FAIL；`V1-58` 逻辑分支证实） | 在 `openMic()` 与 `openInternalApi29()` 的 `state` 校验后、`return rec` 前加 `rec.startRecording()` + `recordingState` 校验（见 §6.2 补丁 A）；建议同步修架构 §11.3 伪代码 |
| **R-01** | **P1** | `service/VoiceMonitorService.kt:233-246`（worker finally）、`:188-197`（handleStart workerAlive 分支）、`:108`（`startId` 未使用） | 旧 worker 提前清 `workerAlive/workerSubmitted` → 新 `ACTION_START` 可穿过守卫，但旧 worker 的 `cleanupResources()`+`stopSelf()` 无会话归属，会停掉新 projection/触发 `onDestroy` 杀死新会话；另一窗口直接丢弃新开始并 `stopSelf()` | 代码走查 §4.3 ⑪；`V1-52` FAIL；`startId` 仅作形参、全部 `stopSelf()` 无参 | 引入会话序号 + `stopSelf(startId)`；worker 收尾仅在「仍是当前会话」时清理与停止；`workerAlive` 在 cleanup 之后才清；`workerAlive` 分支不再无条件丢弃（补丁 B） |
| P2-1 | P2 | `res/values/strings.xml:157`（`about_permission_body`）、`:78`（`voice_guide_body`）；PRD §7.5 | 文案写「麦克风（仅选『麦克风』音频来源时申请）」「麦克风模式会申请麦克风权限」，但实现两条路径都先申请 `RECORD_AUDIO`（`MainActivity.continueStartVoice`），README 也如实写「内部音频的音频捕获也需要它」 | `V1-43`、`V1-86`、`V1-105` | 改文案为「麦克风权限（两种来源都需要，运行时申请；麦克风模式下用于拾取外放声）」；或若坚持 PRD 口径则需改实现（不建议，AudioPlaybackCapture 亦要求 RECORD_AUDIO） |
| P2-2 | P2 | `ui/MainActivity.kt:79`、`:82`、`:637` | `pendingVoiceStart` 只写不读（7 写 0 读），`suppressVoiceRadio` 只读不写（0 写 1 读） | `V1-92` | 删除两字段或真正使用；纯清理，无功能影响 |
| P2-3 | P2 | `service/VoiceMonitorService.kt:181-186` | 重复 `ACTION_START`（active）调用 `startForegroundCompat(activeSource)`，内部用 `voice_fgs_text_starting` 构建通知 → 若发生在 `LISTENING`，常驻通知正文会退回「正在准备…」且不再自动恢复（下一次状态更新才会改） | `V1-47/48`、`buildFgsNotification` 入参 `voice_fgs_text_starting` | 重复 START 时按当前状态选择通知文本（LOADING→loading、LISTENING→listening_fmt）或直接保留现有通知（仅 `startForeground(id, existing)` 不可行时用 `updateFgsNotification`） |
| P2-4 | P2 | `service/VoiceMonitorService.kt:519-521` | `read()` 返回 0 直接 `continue`，无退避、无连续 0 计数；异常采集流持续返回 0 时可能空转耗电 | `V1-75` | 连续 N 次（如 25 次≈3s）返回 0 → `fail(voice_err_read)`；或 `Thread.sleep(10)` 防忙等 |
| P2-5 | P2 | `service/VoiceMonitorService.kt:161-165` vs `fail()` :342 | `onDestroy` 读 `state` 后回写 `IDLE/lastError=""` 与 worker `fail()` 写 ERROR 非原子；极端时序下 ERROR 被覆盖成 IDLE | 代码走查 | `onDestroy` 用 `synchronized`/CAS 或只在 `state` 仍为 active 时用 `if (state == st)` 条件回写；或由 `fail` 与 `onDestroy` 共用锁 |
| P2-6 | P2 | `core/VoiceTranscriptMatcher.kt:71-80` | 同一压缩形式但原文长度不同的重复关键词（如 `红包` 与 `红 包`）时，`matched` 只保留首个，但 `primary` 仍会比较 `display.length` → 取到 `红 包`（不在 `matched` 中，且含空格），cooldown key 分裂为 `voice|红包` 与 `voice|红 包` | `verify_voice_matcher.py` E2；`CoreLogicTest.voiceMatch_dedupes...` 未断言 primary | 低风险（UI `validateAdd` 用 `normalize` 去重，正常无法录入同形重复词）；可把 primary 的 `len` 改为按 `compact` 后长度/或仅对未重复项比较 |
| P2-7 | P2 | PRD §7.4 表 vs `main_voice_btn_start` / 架构 §11.5 | 错误态主按钮文案 PRD 写「重新开始」，实现/架构为「开始语音监听」 | 文案表核对 | 以架构为准统一 PRD，或新增 `main_voice_btn_restart`（需同步改 `V1-82` 类断言） |
| P2-8 | P2 | `service/VoiceMonitorService.kt`（`ensureUnpacked` 期间停止） | `ensureUnpacked` 内部复制循环不可中断，点「停止」需等当前复制返回；首次 66MB 复制期间停止延迟可能达数秒（UI 状态已在 `requestStop` 变 IDLE、通知已撤，worker 稍后自行停止） | 走查 | 可接受（不影响正确性）；如需即时取消可在 `copyAssetTree` 循环中检查 `stopRequested`（需把标志传入，成本较高，可选） |

### 6.2 最小修复补丁

**补丁 A（R-00，必改）** — `app/src/main/java/com/redpacket/alarm/voice/VoiceAudioSource.kt`

```kotlin
// openMic()：第 58-62 行
if (rec.state != AudioRecord.STATE_INITIALIZED) {
    releaseQuietly(rec)
    throw IOException("AudioRecord not initialized (mic)")
}
rec.startRecording()                                   // ← 新增：不 start 则 read() 返回 -3
if (rec.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
    releaseQuietly(rec)
    throw IOException("AudioRecord not recording (mic)")
}
return rec
```

```kotlin
// openInternalApi29()：第 120-124 行
if (rec.state != AudioRecord.STATE_INITIALIZED) {
    releaseQuietly(rec)
    throw IOException("AudioRecord not initialized (internal)")
}
rec.startRecording()                                   // ← 新增
if (rec.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
    releaseQuietly(rec)
    throw IOException("AudioRecord not recording (internal)")
}
return rec
```

> `AudioRecord.getRecordingState()`（Kotlin `recordingState`）与 `RECORDSTATE_RECORDING` 自 API 3 可用；`startRecording()` 抛出的 `IllegalStateException` 会被两方法已有的 `catch (t: Throwable)` 包成 `IOException`，调用方（`runPipeline`）走 `voice_err_audio_init` 降级，不崩溃。

**补丁 B（R-01，必改）** — `app/src/main/java/com/redpacket/alarm/service/VoiceMonitorService.kt`

```kotlin
// 新增实例字段（companion 不需要；实例内主线程/worker 共享）
@Volatile private var sessionSeq: Long = 0L

// onStartCommand：把 startId 传下去
ACTION_START -> handleStart(intent, startId)
// 其余 stopSelf() 保持；handleStopAction() 可不带 startId

// handleStart(intent: Intent, startId: Int)
if (isActive()) { ... return }
// 去掉「workerAlive 就 stopSelf 丢弃」的分支，改为在本会话里排队（下面 execute 在同一单线程 Executor 上自然串行）
...
val mySession = ++sessionSeq
stopRequested = false; stoppedByUs = false; ...
activeSource = src; state = VoiceState.STARTING
if (!startForegroundCompat(src)) { fail(R.string.voice_err_fgs); return }
if (src == VoiceSources.INTERNAL && !attachProjection(intent)) return
workerSubmitted = true
workerAlive = true
val submitted = try {
    worker.execute {
        try { runPipeline(src) }
        catch (t: Throwable) { L.e(TAG, "runPipeline crashed", t); fail(R.string.voice_err_asr_init) }
        finally {
            // 只有仍是「当前会话」才清理并请求停止；否则把收尾让给新会话
            if (sessionSeq == mySession) {
                try { cleanupResources() } catch (t: Throwable) { L.e(TAG, "worker cleanup failed", t) }
                workerAlive = false
                workerSubmitted = false
                try { stopSelf(startId) } catch (t: Throwable) { L.e(TAG, "worker stopSelf failed", t) }
            }
        }
    }
    true
} catch (t: Throwable) { ... }
```

> 要点：① `cleanupResources` 必须在清 `workerAlive/workerSubmitted` **之前**；② `stopSelf(startId)` 仅在「没有更新的 START 到达」时才会真正停止服务（Android `Service.stopSelf(int)` 语义），旧会话不会误杀新会话；③ 新 START 时 `attachProjection`/`startForeground` 在旧 worker 仍 drain 期间可能与之并发 —— 若仍想完全避免，可在 `workerAlive == true` 时把 `handleStart(intent, startId)` 通过 `handler.postDelayed({ handleStart(...) }, 50)` 重试（最多 N 次），但上面的 `sessionSeq + stopSelf(startId)` 已能保证「不静默丢弃、不误杀」。
> 说明：最小改动版可只加 `sessionSeq` + `stopSelf(startId)` + 调整 `workerAlive=false` 位置，并让 `handleStart` 的 `workerAlive` 分支不再 `stopSelf()`（改为 `handler.postDelayed` 重试一次），即可消除 R-01 的两个表现。

### 6.3 未发现阻断问题的部分 & 最脆弱（真机优先）3 点

- 本次除 R-00/R-01 外**未发现其它阻断问题**；资源一致性、Manifest/隐私红线、Android 14 FGS 顺序、错误降级、配置兼容、README/文案基本自洽。
- 真机优先验证：
  1. **修 R-00 后语音链路**：arm64 真机首次 `ensureUnpacked` 65MB 耗时、`Model`/`Recognizer` 初始化内存峰值与耗时（PRD 估 5~10s / <200MB），以及识别延迟与「抢红包」命中率；
  2. **点淘内录是否被禁**：内部音频是否整段静音（`silentHint` 12s 阈值是否合理、是否应可配置）；`AudioPlaybackCapture` 在本机 ROM 上对直播播放流是否有效；
  3. **Android 14 真机 FGS**：`startForeground(type=mediaProjection)` 在 `getMediaProjection` 之前是否被系统接受、每次开始重新 `createScreenCaptureIntent` 的弹窗、`RECORD_AUDIO` 在内部音频路径上的权限弹窗、以及 `onTaskRemoved`/后台被杀时通知残留情况。

---

## 7. 未验证项（明确标「未验证」）

| # | 项目 | 状态 | 原因 / 建议验证方式 |
|---|---|---|---|
| U-1 | 真编译（Kotlin/AGP 8.5.2）：`org.vosk.*` 签名、`r.result/r.partialResult` 合成属性、companion `private set` 从外类赋值、匿名对象访问私有成员、`AudioRecord.startRecording()` 等 | **未验证** | 本机无 JDK/Gradle/SDK；首次 Android Studio Sync + `assembleDebug` 必跑 |
| U-2 | Gradle Sync 拉取 `vosk-android:0.3.75@aar` / `jna:5.18.1@aar`（Maven Central 可达性、传递依赖、JNA native `.so` 与 abiFilters 匹配） | **未验证** | 需联网构建；`x86` 模拟器语音链路预期失败（README 已说明） |
| U-3 | `testDebugUnitTest` 真跑 37 个用例 | **未验证** | 无 JVM/Android 运行时；已用 Python 镜像重放 93/93 + 旧 80 断言替代（逻辑层） |
| U-4 | Vosk `Model`/`Recognizer` 真实加载、识别延迟/准确率、内存峰值、发热 | **未验证** | 需 arm64 真机；PRD 指标（≤2s、5~10%/h、<200MB）待实测 |
| U-5 | 点淘/手机淘宝是否允许 `AudioPlaybackCapture`（`FLAG_SECURE`、音频路由是否被 exclued） | **未验证** | 真机 + 点淘直播场景；走 `silentHint` 降级路径 |
| U-6 | Android 14（API 34）FGS 类型校验、单次授权 token 每次失效行为、`FOREGROUND_SERVICE_MEDIA_PROJECTION/MICROPHONE` 权限实际校验 | **未验证** | 静态审查顺序正确；需 Android 14 真机点一遍 |
| U-7 | Android 13+ 未授 `POST_NOTIFICATIONS` 时 FGS 通知不可见/`notify` 行为、Android 12+ 悬浮通知 | **未验证** | 静态有权限判断与 try/catch；需真机 |
| U-8 | 小米/华为/OPPO/vivo 后台限制、长时监听被压制、AudioRecord 被占用 | **未验证** | 需 OEM 真机长跑 |
| U-9 | `assets` 模型 zip 的 sha256 `3af8b0e7…b14ba`（README 声称） | **未验证** | 仓库只有解压后的 14 个文件（清单/大小已核对一致：68,292,271 字节）；zip 本身未入库无法复算 |
| U-10 | APK 体积（66MB 模型 + 2 个 native 库）、安装/首次解压速度、存储空间不足行为 | **未验证** | 需真机构建安装；失败路径静态走 `voice_err_model_unpack` |
| U-11 | 快速「停止→开始」在真机的实际触发概率（R-01 修复前） | **未验证（静态可证）** | 按 §4.3 ⑪ 代码路径可达；建议修复后加回归手测脚本步骤 |
| U-12 | 麦克风模式实际拾音效果（外放/耳机/噪声）与 `VOICE_RECOGNITION` 源在 OEM 上的差异 | **未验证** | 需真机 |
| U-13 | 静音阈值 300 / 12s（192000 采样）在真机上的体感与误提示率 | **未验证** | 已确认实现与架构 §11.4/§15 一致；阈值合理性需真机标定 |

---

## 8. 脚本与复现命令

### 8.1 命令

```bash
cd "C:/Users/23074/Desktop/抢红包"
python docs/qa/verify_voice_matcher.py      # 镜像 93 项（预期 93 PASS / 0 FAIL）
python docs/qa/verify_voice_static.py       # 审计 106 项（当前 100 PASS / 4 WARN / 2 FAIL）
python docs/qa/verify_static_v11.py         # 旧静态 v11 适配 53 项（51 PASS / 2 WARN / 0 FAIL）
python docs/qa/verify_core_vectors.py       # v1.0 旧向量回归 156 项（156 PASS）
python docs/qa/verify_core_test_parity.py   # v1.0 单测断言回归 80 条（80/80）
```

### 8.2 关键输出摘要

```
verify_voice_matcher.py : VoiceTranscriptMatcher 镜像：93 项 → PASS 93 / FAIL 0
verify_voice_static.py  : v1.1 静态审计：106 项 → PASS 100 / WARN 4 / FAIL 2
                          FAIL: V1-52（R-01 workerAlive/cleanup/stopSelf 竞态）
                                V1-106（R-00 AudioRecord 未 startRecording）
verify_static_v11.py    : 静态检查合计：53 项 → PASS 51 / WARN 2 / FAIL 0
verify_core_vectors.py  : 合计：156 项，PASS 156，FAIL 0
verify_core_test_parity.py：CoreLogicTest 断言重放：80 条断言，一致 80 条，冲突 0 条
```

### 8.3 脚本可信度与误报修正（自检）

- 本轮新建脚本只读工程、不写工程内文件（报告与脚本均在 `docs/`）；未改 `verify_core_vectors.py` / `verify_core_test_parity.py` / `verify_static.py`。
- 初版脚本出现过 3 类**误报**，已在交付前修正并复跑（避免把工具噪声当源码 Bug）：
  1. `V1-08/09`：把 `strings.xml` 里「不做无障碍/截图/OCR」「不申请 WRITE_EXTERNAL_STORAGE」的中文说明当成 API 命中 → 扫描范围改为 Kotlin + 布局 XML + gradle，权限用 `<uses-permission>` 解析；
  2. `V1-52`：`startId` 作为形参存在导致竞态条件判定为「已使用」→ 改为检查 `stopSelf(startId)`/`stopSelfResult` 是否真正出现；
  3. `V1-62/102`：日志正则把 `parse json failed` 的 `json` 当原文、README 关键词过严（「可能漏报或误报」实际分两句）→ 收紧为 `$变量插值`/「仅作提醒参考」。
- 结论：剩余 2 个 FAIL 均为源码问题（R-00、R-01），4 个 WARN 为 P2 观察/文案偏差，不存在「测试写错」需要 QA 自修的事项。

---

## 9. 附录：改动面与证据

### 9.1 关键文件行号索引

| 文件 | 关键行 | 说明 |
|---|---|---|
| `core/Models.kt` | 69, 87, 93, 105-115 | `AppConfig.voiceSource` 默认 internal；`PKG_VOICE="voice"`；`displayName→直播语音`；`VoiceSources.INTERNAL/MIC/normalize` |
| `core/VoiceTranscriptMatcher.kt` | 34-43, 55-87 | `compact`（删全部空白+不可见字符+lower(ROOT)）；`match`（enabled/去重/最长 primary） |
| `data/Prefs.kt` | 36 | `VOICE_GUIDE_DONE="voice_guide_done"` |
| `data/ConfigRepository.kt` | 111-128, 160-162, 239, 267, 292 | `isVoiceGuideDone/markVoiceGuideDone`；读/写/normalize `voiceSource` |
| `voice/VoiceAudioSource.kt` | 43-68, 103-130 | `openMic` / `openInternalApi29`（**缺 `startRecording()` → R-00**） |
| `voice/VoiceModelStore.kt` | 39, 45-61, 70-101, 107-132, 170-185 | `filesDir/vosk_model`、`isBundled` 4 目录、递归复制、`.unpacked_v1` 成功后才写、失败清理 |
| `voice/VoskEngine.kt` | 42-57, 65-79, 82-96 | `@Synchronized load/accept/close`；`LibVosk.setLogLevel(WARNINGS)`；`Model(path)`/`Recognizer(model,16000f)`；`acceptWaveForm`→`result/partialResult`；`close` 幂等 |
| `service/VoiceMonitorService.kt` | 140-175, 180-258, 265-302, 305-335, 341-369, 390-442, 447-529, 536-599, 627-727, 729-852 | 见 §4 全部 |
| `alarm/AlarmNotifier.kt` | 126-140, 159, 174-211 | voice 标题/正文/tag/id；`buildIntent` voice→点淘→本 App→空 Intent |
| `ui/MainActivity.kt` | 79-142, 283-318, 369-453, 480-647 | 字段/launcher/轮询/语音卡映射/点击流/权限流/引导/单选 |
| `ui/PermissionHelper.kt` | 24-35 | `hasRecordAudio`（checkSelfPermission + try/catch） |
| `res/layout/activity_main.xml` | 275-344 | 语音卡（监听来源之后、关键词之前；RadioGroup 竖向） |
| `res/values/strings.xml` | 54-105, 155-160 | 47 个语音 key + 4 条改写文案（含 P2-1 文案偏差） |
| `AndroidManifest.xml` | 15-20, 66-69 | 6 权限；VoiceMonitorService `exported=false` + `mediaProjection|microphone`；无 intent-filter |
| `app/build.gradle.kts` | 14-20, 44-54 | versionCode=2 / 1.1；abiFilters 两 ABI；vosk/jna @aar |

### 9.2 `assets/model-cn` 清单（14 文件 / 68,292,271 字节 ≈ 65.13 MiB，无 `uuid`）

| 文件 | 字节 |
|---|---:|
| `README` | 82 |
| `am/final.mdl` | 15,901,896 |
| `conf/mfcc.conf` | 153 |
| `conf/model.conf` | 289 |
| `graph/Gr.fst` | 26,082,259 |
| `graph/HCLr.fst` | 16,158,762 |
| `graph/disambig_tid.int` | 234 |
| `graph/phones/word_boundary.int` | 7,161 |
| `ivector/final.dubm` | 168,048 |
| `ivector/final.ie` | 9,927,287 |
| `ivector/final.mat` | 44,975 |
| `ivector/global_cmvn.stats` | 1,090 |
| `ivector/online_cmvn.conf` | 0 |
| `ivector/splice.conf` | 35 |

> 结构与官方 `vosk-model-small-cn-0.22` 一致（无 `uuid`，故不能使用官方 `StorageService`，代码也确实未用）；zip 整体 sha256 需真 zip 才能复核（U-9）。

### 9.3 快照哈希

- `service/RedPacketListenerService.kt` sha256 = `580f02bf607d01124e2150131176f094445ea416fef28728370f1e4c65451551`（与任务给定一致，未改）。
- 全部 25 个 Kotlin 文件括号/引号平衡通过（`V1-101`）；14 个 XML 良构（`V1-32`）。

---

**最终路由：Send To Engineer（P0 R-00 必改；P1 R-01 必改；P2 可随版本清理）。修复后建议仅回归以下 4 项即可：`verify_voice_static.py`（V1-52 / V1-106 应转 PASS）、`verify_voice_matcher.py`（93/93）、`verify_static_v11.py`（51/2/0）、真机语音链路手测（README §6.2）。**

---

## 10. 修复记录（第 1 轮）

> 由 software-engineer 应用；**本节只追加，不改动上文 QA 原文与任何脚本**。修复原则：最小改动、不动 `assets/model-cn`、`RedPacketListenerService.kt`（sha256 仍为 `580f02bf…65451551`）与 v1.0 既有逻辑。

| 项 | 级别 | 改动文件 : 行号 | 改动摘要 |
|---|---|---|---|
| **R-00** | P0 | `voice/VoiceAudioSource.kt:62-69`（`openMic`）、`:131-138`（`openInternalApi29`） | `STATE_INITIALIZED` 校验后补 `rec.startRecording()` + `rec.recordingState != RECORDSTATE_RECORDING` → `releaseQuietly` 后抛 `IOException`（`runPipeline` 走 `voice_err_audio_init`）；注释写明「未 start 时 `read()` 返回 -3」。`docs/02-ARCHITECTURE.md:391` 伪代码同步。 |
| **R-01** | P1 | `service/VoiceMonitorService.kt:97`（`sessionSeq`）、`:93`（主线程 `handler`）、`:163`（`ACTION_START -> handleStart(intent, startId)`）、`:235`（`handleStart(intent: Intent, startId: Int)`）、`:243-247`（`workerAlive` 分支改 pending，不再 `stopSelf()` 丢弃）、`:286-302`（finally：`if (sessionSeq == mySession) { cleanupResources() → workerAlive=false; workerSubmitted=false → stopSelf(startId) }`）、`:321-369`（`refreshForegroundForActiveState` / `schedulePendingStart` / `clearPendingStart` + `pendingStartRunnable` `:113-135`） | 严格串行 + 不丢弃新开始：旧 worker 收尾期间（`workerAlive==true`）新 `ACTION_START` 暂存 intent/startId → 先 `startForegroundCompat` 满足 5s 契约 → 每 100ms 重试（≤20 次），`!workerAlive` 后真正 `handleStart`；重试耗尽 `fail(voice_err_fgs)`；`requestStop`/`fail`/`onDestroy` 调 `clearPendingStart()`。`cleanupResources()` 在 `workerAlive=false` **之前**，`stopSelf(startId)` 带会话 startId（旧会话收尾不会停掉 startId 更大的新会话）。`docs/02-ARCHITECTURE.md` §11.4 语义不变。 |
| **P2-1** | P2 | `res/values/strings.xml:79`（`voice_guide_body`）、`:158`（`about_permission_body`） | 删除「仅麦克风模式申请」口径：改为「麦克风权限（RECORD_AUDIO）内部音频与麦克风两种来源都需要，只在开启语音监听时运行时申请；麦克风模式下用于拾取外放声」；6 类权限/用途与「不含 INTERNET/无障碍/悬浮窗/读屏/点击/OCR/存储」保留。 |
| **P2-2** | P2 | `ui/MainActivity.kt`（删字段 `pendingVoiceStart`、`suppressVoiceRadio` 及其 7+1 处读写；`recordAudioLauncher` / `projectionLauncher` / `continueStartVoice` / `onVoiceSourceChanged` 同步去引用） | 死状态清理，行为不变（`pendingVoiceStart` 从未参与决策；单选回填本就靠摘监听器）。`pendingVoiceStart`/`suppressVoiceRadio` 全工程现 0 命中。 |
| **P2-3** | P2 | `service/VoiceMonitorService.kt:239-241` + `:321-335`（`refreshForegroundForActiveState`） | 重复 `ACTION_START` 且 `isActive()`：改为按当前 `state` 刷常驻通知文案（LOADING→`voice_fgs_text_loading`、LISTENING→`voice_fgs_text_listening_fmt(sourceLabel)`、其余→starting），不再打回「正在准备…」。 |
| **P2-4** | P2 | `service/VoiceMonitorService.kt:623-657`（`captureLoop`：`zeroReads` 计数 + `Thread.sleep(10)`）、`:925`（`MAX_ZERO_READS = 25`） | `read()==0`：先 `zeroReads++`，≥25 次（≈3s）且非主动停 → `fail(voice_err_read)` 并 break；否则退避 10ms 后 `continue`；`n>0` 清零；`InterruptedException` 恢复中断位并 break。（变量名按指示用 `zeroReads`；QA 脚本 V1-75 的探针字符串是 `zeroCount` 且状态硬编码 `WARN`，重跑时如需翻绿请把探针改为 `zeroReads` 并去掉硬编码 WARN。） |
| **P2-5** | P2 | `service/VoiceMonitorService.kt:214-221`（`onDestroy`）、`:438-445`（`requestStop`）、`:460-469`（`fail`） | 三处状态写入（`state`/`lastError`）统一放进 `synchronized(this@VoiceMonitorService)` 做原子「读-判-写」，锁内不调用 `stopForeground` 等外部方法；`fail` 的 `ERROR/lastError` 不会再被 `onDestroy` 覆盖成 `IDLE`。 |
| **P2-6** | P2 | `core/VoiceTranscriptMatcher.kt:69-83`；`app/src/test/.../CoreLogicTest.kt:361`（新 `@Test voiceMatch_duplicateCompactedFormNeverWinsPrimary`） | 同压缩形只认列表首个：`if (compactSeen.contains(ck)) continue` 提前跳过，`len/primary` 比较只在首次出现的原始词间进行 → `[红包, 红 包]` + 「红包」⇒ `matched=["红包"]`、`primary="红包"`（冷却 key 不再分裂成 `voice|红 包`）。QA 镜像向量 E2 的 primary 由 `红 包` 变为 `红包`（`matched` 不变）。 |
| **P2-7** | P2 | `res/values/strings.xml:65`（新增 `main_voice_btn_restart` =「重新开始」，`<string>` 总数 153 → **154**）；`ui/MainActivity.kt:402-405`（ERROR 分支） | `ERROR` 态主按钮文案用 `main_voice_btn_restart`（可点性仍 `= bundled`）；`IDLE` 仍 `main_voice_btn_start`；其余状态不变。README §2.4 同步一句。 |

**修复后自检（工程侧，Python/机械）**
- `grep -n startRecording` → `voice/VoiceAudioSource.kt:64,132` 两处调用（另有 `:62,131` 注释）；`RECORDSTATE_RECORDING` 校验两处（`:65,133`）。
- `VoiceMonitorService.kt` worker finally 顺序 `cleanupResources()`(@偏移 403) < `workerAlive=false`(666) < `workerSubmitted=false`(710) < `stopSelf(startId)`(792)；`handleStart` 的 `workerAlive` 分支已无 `stopSelf`；`ACTION_START -> handleStart(intent, startId)`（`:163`）。
- `pendingVoiceStart` / `suppressVoiceRadio` 全工程 0 命中；`<string ` 计数 = 154；`CoreLogicTest` `@Test` = 38（v1.0 22 + v1.1 15 + 本轮 1）。
- `RedPacketListenerService.kt` sha256 = `580f02bf607d01124e2150131176f094445ea416fef28728370f1e4c65451551`（未改）；`assets/model-cn` 14 文件 / 68,292,271 字节（未改）；Manifest `uses-permission` 仍 6 条、零红线。
- XML 14 个良构；`R.string`/`@string` 与 `strings.xml` 双向一致（154 key、无未引用）；占位符实参数一致；`findViewById` 全部命中；24 个 Kotlin 文件括号/引号平衡；`core/` 无 `import android`。

**给 QA 重跑提示（测试脚本侧，供参考，不影响工程）**：本轮故意改变了 4 个被旧脚本锚定的写法，重跑 `verify_voice_static.py` 前需同步这些探针——
1) `V1-45` 锚点 `"ACTION_START -> handleStart(intent)"` → 现为 `handleStart(intent, startId)`；
2) `V1-47` split 锚点 `private fun handleStart(intent: Intent)` → 现为 `private fun handleStart(intent: Intent, startId: Int)`；
3) `V1-51` 断言的旧顺序（`alive → submitted → cleanup → stopSelf()`）已被本轮按 lead 裁定反转为 `cleanup → alive → submitted → stopSelf(startId)`，且 `stopSelf(startId)`、`if (sessionSeq == mySession)` 为新增；
4) `V1-44` 的 `len(keys) == 153` → 154（新增 `main_voice_btn_restart`）；`V1-43` / `V1-75` / `V1-92` 三条 WARN 的 `ok` 语义是「旧缺陷仍在」，本轮已修，可翻 PASS。


---

## 11. 第 2 轮回归（R-00 / R-01 / P2-1~P2-7 修复后复验）

> 执行者：QA「严过关」。输入：工程师 §10 修复记录（自检 IS_PASS: YES）+ 本机实跑 5 个脚本 + 独立核对硬指标。
> 本节只追加，不改动 §1~§10 与工程源码/assets；脚本改动仅限 `docs/qa/` 下本 QA 自己的脚本（期望值同步 + 新增断言，**未放宽任何断言**）。

### 11.1 结论摘要

- **5 个脚本实跑计数**：`verify_voice_matcher.py` 106/106；`verify_voice_static.py` 117 项 → **PASS 115 / WARN 1 / FAIL 1**；`verify_static_v11.py` 53 → 51/2/0；`verify_core_vectors.py` 156/156；`verify_core_test_parity.py` 80/80。合计 **512 项 → PASS 508 / WARN 3 / FAIL 1（唯一 FAIL = 新增 V1-117）**。
- **R-00 已修并复验通过**：`voice/VoiceAudioSource.kt:64/65`（openMic）、`:132/133`（openInternalApi29）各有 `rec.startRecording()` + `recordingState != RECORDSTATE_RECORDING` 校验 → `V1-106` PASS。
- **R-01 已修并复验通过**：`VoiceMonitorService.kt` 新增 `sessionSeq`（`:97/252/288`）；finally 在 `if (sessionSeq == mySession)` 内 `cleanupResources() → workerAlive=false → workerSubmitted=false → stopSelf(startId)`（`:288-301`）；`workerAlive` 分支改 `schedulePendingStart`（暂存 + 先保活，不丢弃、不 `stopSelf`，`:243-247`）；`refreshForegroundForActiveState` / `clearPendingStart` 齐备 → `V1-52` PASS。
- **P2-1~P2-7 全部复验通过**：`V1-43`（权限文案）、`V1-75`（zeroReads 退避）、`V1-92`（死状态清零）、`V1-111`（重复 START 文案）、`V1-112`（状态写入 synchronized）、`V1-113/114`（`main_voice_btn_restart`、strings 154）、`V1-115/116`（同形去重 + 新单测 @Test 38）。
- **新发现 1 项 P1（R-02，工程师自检未覆盖）**：`stopSelf(startId)` 在**正常「停止」流程**恒为 no-op（§11.6），服务实例/`onDestroy`/`worker.shutdownNow()` 不会立即发生。
- **最终路由：Send To Engineer（仅 R-02 一项 P1）**；若 lead 判定可延后到 v1.2（无用户可见失灵），本轮其余全绿、可交付。

### 11.2 5 个脚本实跑结果（第 1 轮 → 第 2 轮）

| 脚本 | 第 1 轮 | 第 2 轮实跑 | 变化说明 |
|---|---|---|---|
| `docs/qa/verify_voice_matcher.py` | 93 → 93/0 | **106 → 106/0** | 镜像同步 P2-6 语义 + 新增 13 项（B 组 +7 同形向量、C 组 +3 新单测重放、D 组 +3 源码/测试对齐） |
| `docs/qa/verify_voice_static.py` | 106 → 100/4/2 | **117 → 115/1/1** | 15 条既有断言随修复同步（5 条 WARN/FAIL 翻 PASS）+ 新增 11 条（V1-107~117） |
| `docs/qa/verify_static_v11.py` | 53 → 51/2/0 | **53 → 51/2/0** | 仅 R2-9 `@Test 37→38` + 新用例名；2 WARN 为旧有 S15b（tilKeyword）/ S22（wrapper jar 缺失） |
| `docs/qa/verify_core_vectors.py` | 156/156 | **156/156** | 未改（硬编码 1380 等为静默时段数值，非 @Test 计数） |
| `docs/qa/verify_core_test_parity.py` | 80/80 | **80/80** | 未改（重放 v1.0 的 22 个 @Test，与新用例无关） |

命令同 §8.1；`python docs/qa/verify_voice_static.py --md` 仍可导出 117 行 markdown 表。旧 `docs/qa/verify_static.py` 原样保留。

### 11.3 既有断言的期望同步（只随修复后的正确语义改，未放宽）

| 编号 | 原断言 | 现断言（证据） |
|---|---|---|
| V1-33 | strings 153 / voice 47 | **154 / 48**（新增 `main_voice_btn_restart`，仍 0 未引用） |
| V1-43 | WARN：about_permission_body 写「仅选『麦克风』音频来源时申请」 | **PASS**：旧口径消失 + `about_permission_body`/`voice_guide_body` 均含「内部音频与麦克风两种来源都需要」（`res/values/strings.xml:79/158`） |
| V1-44 | 新增 47 个 voice key | **48 个** + `main_voice_btn_restart == "重新开始"` |
| V1-45 | `ACTION_START -> handleStart(intent)` | `ACTION_START -> handleStart(intent, startId)`（`:163`） |
| V1-47 | split 锚点 `private fun handleStart(intent: Intent)` | `private fun handleStart(intent: Intent, startId: Int)`（`:235`）；顺序 isActive < workerAlive < STARTING < startFG < attachProjection < execute 不变 |
| V1-51 | `alive → submitted → cleanup → stopSelf()` | **`guard(:288) → cleanup(:290) → alive(:295) → submitted(:296) → stopSelf(startId)(:298)`** |
| V1-52 | FAIL（R-01 竞态：alive 早于 cleanup + stopSelf() 无 startId） | **PASS**：cleanup 先于放开守卫 + finally 内无无参 `stopSelf()` + `stopSelf(startId)` 存在 |
| V1-75 | WARN：`n==0` 直接 continue 忙等 | **PASS**：`zeroReads += 1` / n>0 清零 / `>= MAX_ZERO_READS(25)` 且非主动停 → `fail(voice_err_read)` / 否则 `Thread.sleep(ZERO_READ_BACKOFF_MS=10L)` / `InterruptedException` 恢复中断位（`:642-657`） |
| V1-86/87/88 | 含 `pendingVoiceStart = true/false` 断言 | 去掉该字段断言，改查回调 `refreshVoiceCard()`（P2-2 删字段后流程不变） |
| V1-92 | WARN：pendingVoiceStart 只写不读 / suppressVoiceRadio 只读不写 | **PASS**：全 25 个 Kotlin 文件 0 命中 |
| V1-98/99 | @Test 37 / 15 个语音用例 | **@Test 38 / 16 个语音用例**（+`voiceMatch_duplicateCompactedFormNeverWinsPrimary`） |
| V1-106 | FAIL：无 `startRecording()` | **PASS**：2 处调用 + 2 处 `RECORDSTATE_RECORDING` 校验（`VoiceAudioSource.kt:64/65/132/133`） |
| V1-105 | WARN：strings 沿用「仅麦克风」口径 | WARN 改写为**文档同步项**：PRD:281 / 架构:441,637 仍是旧措辞（见 §11.7） |
| `verify_static_v11.py` R2-9 | `@Test == 37` | **`@Test == 38`** + 新用例名在列 |

### 11.4 新增断言清单（11 条：V1-107 ~ V1-117，已计入 117）

| 编号 | 断言（对应 §10 修复项） | 结果 | 证据 |
|---|---|---|---|
| V1-107 | ① `sessionSeq` @Volatile + `val mySession = ++sessionSeq` + `if (sessionSeq == mySession)`（R-01） | PASS | `:97` / `:252` / `:288` |
| V1-108 | ② `workerAlive` 分支 → `schedulePendingStart(intent, startId)`，分支内无 `stopSelf`（R-01） | PASS | `:243-247` |
| V1-109 | ② pending 状态机：`startForegroundCompat(src)` 先于 `postDelayed(100ms)`；每 100ms 重试、`>= MAX_PENDING_RETRIES(20)` 耗尽 `fail(voice_err_fgs)`；`!workerAlive` → `handleStart(pending, id)` | PASS | `:113-136` / `:343-360` / `:930-932` |
| V1-110 | ② `clearPendingStart()` 在 requestStop / fail / onDestroy / 重试耗尽 4 处调用；字段复位 + 回调移除 | PASS | `:190` / `:446` / `:471` / `:127` |
| V1-111 | ③ `refreshForegroundForActiveState`：LOADING→loading、LISTENING→`listening_fmt(…sourceLabel(activeSource))`、其余→starting；isActive 分支调用它且不 `stopSelf` | PASS | `:321-336` / `:236-241` |
| V1-112 | ⑤ 3 处 `synchronized(this@VoiceMonitorService)` 原子读-判-写（onDestroy/requestStop/fail），锁内 0 外部调用，state 写入 ERROR×1 / IDLE×2 | PASS | `:214-220` / `:438-443` / `:460-468` |
| V1-113 | ⑥ 死状态 0 命中；ERROR 态按钮 `main_voice_btn_restart`（可点=bundled）；IDLE 仍 `main_voice_btn_start` | PASS | `ui/MainActivity.kt:402-409` |
| V1-114 | ⑧ strings 154 / voice 48 / `main_voice_btn_restart="重新开始"` | PASS | `strings.xml:65` |
| V1-115 | ⑦ `VoiceTranscriptMatcher`：`if (compactSeen.contains(ck)) continue` 在 `display`/`len` 之前，`compactSeen.add(ck)` 在 `len` 之前，旧 `if (!compactSeen.contains(ck))` 已不存在 | PASS | `core/VoiceTranscriptMatcher.kt:72-81` |
| V1-116 | ⑧ CoreLogicTest 含 `voiceMatch_duplicateCompactedFormNeverWinsPrimary`（断言 `matched`/`primaryKeyword`）+ `@Test == 38` | PASS | `CoreLogicTest.kt:361` |
| **V1-117** | **【R-02 新发现】`stopSelf(startId)` 仅 1 处（`:298`）；STOP / 重复 START 路径无兜底 → 正常停止后服务不销毁** | **FAIL** | §11.6 |

`verify_voice_matcher.py` 侧新增 13 项：B 组 +7（同形去重 7 条向量：matched/primary/primary∈matched/反序/首个停用/不影响更长词/完全相同重复词）、C 组 +3（新单测重放）、D 组 +3（源码顺序 / 新测试存在 / @Test=38）；E2 旧期望 `primary="红 包"`、`primary not in matched` 已改为修复后正确语义 `primary="红包"`、`primary in matched`。

### 11.5 独立核对（不依赖工程师自检的输出）

```
$ grep -c '<string ' AndroidApp/app/src/main/res/values/strings.xml      → 154
$ grep -c '@Test' .../core/CoreLogicTest.kt                              → 38
$ sha256sum .../service/RedPacketListenerService.kt                      → 580f02bf607d01124e2150131176f094445ea416fef28728370f1e4c65451551（225 行）
$ find assets/model-cn -type f | wc -l ; 字节求和                         → 14 / 68,292,271
$ grep -c uses-permission AndroidManifest.xml                            → 6（零红线）
$ grep -n VoiceMonitorService -A2 AndroidManifest.xml                    → :67-69 exported=false foregroundServiceType="mediaProjection|microphone"
$ grep -rn '^import android' core/                                       → 0（core/ 6 个文件）
$ find AndroidApp -name '*.xml' | wc -l ; find AndroidApp -name '*.kt' | wc -l → 14 / 25
$ 报告前 497 行结构核对                                                    → §1~§9 标题位置与第 1 轮一致，:497 仍为原「最终路由」行，§10 起于 :501，§11 仅追加末尾
```

- 14 个 XML 良构、25 个 Kotlin 文件括号/引号平衡：`V1-32` / `V1-101` 重跑全绿。
- 工程源码/assets 本轮 QA 未做任何修改（只改 `docs/qa/` 脚本 + 追加本节）。
- 注：报告无 git 基线，前 497 行为「结构 + 首尾锚点」核对（§1 标题 :15、§9 末 :497 内容一致），非字节级 diff。

### 11.6 新发现 R-02（P1，确定性，非竞态）

**现象**：用户点「停止」（主按钮 / 总开关关闭联动 `stop(this)` / 通知栏「停止」）后，`VoiceMonitorService` **不会被销毁**：`onDestroy` 不执行 → `worker.shutdownNow()`（`:225`）不执行；常驻通知已撤、`state=IDLE`、再次开启完全正常，**无用户可见失灵**，但服务实例 + 单线程 Executor 滞留到系统回收（App 进后台数分钟后被系统停止并回调 `onDestroy`）。

**根因**（`service/VoiceMonitorService.kt`，均为本轮 §10 修复引入）：
1. `stopSelf(int startId)` 契约：**仅当 `startId` == 最近一次 `onStartCommand` 收到的 startId** 才停止（否则 no-op；AOSP `ActiveServices.stopServiceTokenLocked` 里 `if (r.getLastStartId() != startId) return false`）。
2. 本轮把 worker finally 改为 `stopSelf(startId)`（`:298`，**会话的** startId）。而「停止」本身是一条新的 `onStartCommand`：`handleStopAction → requestStop`（`:419-453` / `:436-453`）**没有 stopSelf**，且 `if (!workerSubmitted)` 分支（`:421`）在真实运行中为 false 被跳过 → 最新 startId 变为 STOP 的 N+1。
3. 于是 worker 收尾的 `stopSelf(N)` 恒 no-op（latest=N+1）→ 服务停在「非前台已启动」状态。
4. 同源分支：
   - 重复 `ACTION_START` 且 `isActive()` → `:236-242` 直接 return（无 stopSelf）→ latest 被顶到 N+1 → 会话正常结束/失败时 `stopSelf(N)` 也 no-op；
   - 旧 worker 收尾期间新 START 进 pending 后又被 `requestStop` 清掉（`:446`）→ 同上；
   - pending 重试耗尽 `fail(voice_err_fgs)`（`:125-129`）时 `workerSubmitted` 仍为 true，`fail` 的第 3 段（`:478`）跳过 `stopSelf()`，旧 worker 的 `stopSelf(old)` 同样 no-op。
5. 现状：全文件仅 1 处 `stopSelf(startId)`（`:298`）；无参 `stopSelf()` 只剩 `:159`（null intent）/`:167`（未知 action）/`:178`（onStartCommand 异常）/`:428`（STOP 且未提交 worker）/`:485`（fail 且未提交 worker）。

**影响**：仅资源释放被推迟（Service 对象 + `Executors.newSingleThreadExecutor()` 线程常驻；`onDestroy` 的 `stopForeground`/`cancel(3001)` 为幂等重复、无副作用）；不崩溃、不漏通知、不影响后续任何「开始 / 停止 / 切换 / 冷却 / 落库」路径。

**最小补丁**（加 1 个字段 + 赋值 + finally 读值位置；不改 pending 语义、不动 `stopSelf(int)` 契约）：

```kotlin
// 字段（主线程写、worker 读）：记录「当前应由哪个 startId 负责真正停服」
@Volatile
private var stopOwnerStartId: Int = 0

// onStartCommand(intent, flags, startId) 进入 try 的第一行：
stopOwnerStartId = startId          // ACTION_START / ACTION_STOP / 未知 action 统一归最新一条命令负责

// pendingStartRunnable 里真正启动会话前（该 startId 不经过 onStartCommand）：
//   stopOwnerStartId = id
//   handleStart(pending, id)

// worker finally（仍在 if (sessionSeq == mySession) 内），必须在放开 workerAlive 之前读：
val sid = stopOwnerStartId          // 此刻 workerAlive 仍为 true，不可能已有新会话开始
try { cleanupResources() } catch (t: Throwable) { L.e(TAG, "worker cleanup failed", t) }
workerAlive = false
workerSubmitted = false
try { stopSelf(sid) } catch (t: Throwable) { L.e(TAG, "worker stopSelf failed", t) }
```

- **不能用无参 `stopSelf()` 兜底**：`workerAlive=false` 之后 pending 可立即启动新会话，无参 `stopSelf()` 会误杀新会话（等于复活 R-01）。
- **不建议改成 `if (!stopSelfResult(startId)) stopSelf()`**：同样要判「是否已有新会话」，逻辑等价多一次竞态判断；上面「放开守卫前读 sid」的写法天然无窗口。
- 为什么 `sid` 读在 cleanup **之前/之间**均可、但必须在 `workerAlive=false` **之前**：读早了若有 pending START（startId=N+1，尚未建会话）会把 sid 读成 N+1 → `stopSelf(N+1)` 反而停掉即将启动的 pending 会话。所以 `stopOwnerStartId` 只在「终态命令」（STOP / 重复 START / 真正新建会话）赋值，`schedulePendingStart` **不**赋值。

**验证方式（本轮无法执行，标注未验证）**：真机「开始 → 停止」后 `adb shell dumpsys activity services | grep -i VoiceMonitorService` 应无残留；或 instrumentation 记录 `stopSelf(int)` 实参。

### 11.7 残留 WARN / OBS（不阻断交付）

- **V1-105（WARN，文档）**：`docs/01-PRD.md:281` / `docs/02-ARCHITECTURE.md:637` 仍写「RECORD_AUDIO 仅麦克风模式申请」、架构 `:441` 仍写 `pendingVoiceStart=true` 流程；实现 / strings / README 已统一为「两种来源都需要」。P2 文档同步项。
- **OBS-1（`:295-296` 极窄交错）**：worker finally 的 `workerAlive=false` 与 `workerSubmitted=false` 是相邻两条写；若主线程恰在这两条之间启动新会话（会先写 `workerSubmitted=true` 再 `execute`），旧 worker 的 `workerSubmitted=false` 会把新会话标志抹掉 → 之后新会话 `fail()` 会走 `!workerSubmitted` 分支在本线程 cleanup+stopSelf。窗口为同一线程相邻指令（ns 级，需 main 端恰在此时被 Handler 唤醒），实际不可复现；彻底消除：两条写并入一个 `synchronized` 或调换语义（先 submitted 后 alive 并由 pending 守卫）。
- **OBS-2（`:99-106` / `:363-372`）**：`pendingIntent` / `pendingStartId` / `pendingRetryCount` 无 `@Volatile`，主线程写、worker 线程 `fail() → clearPendingStart()` 也会清（跨线程可见性靠 Handler/volatile 栅栏兜底）。建议加 `@Volatile`。
- **OBS-3（`:581-584` / `:590-593` / `:604-610` 对 `:214-220`）**：`runPipeline` 的 catch 里 `fail()` 未先判 `stopRequested`（`:569/:574/:586/:595/:613` 有前置检查，但 catch 内无）→ 系统回收（onDestroy）之后 worker 仍可能把 `state` 回写成 `ERROR`（反向覆盖）。概率极低；建议 catch 内 `if (stopRequested) return`。
- **OBS-4（`:349` 对 `:726`）**：`schedulePendingStart` 立即写 `activeSource = src`，旧会话收尾期间若命中，`voice_record_title_fmt` 会带新来源标签（仅显示文案；冷却 key 用 `m.primaryKeyword` 不受影响）。建议 `activeSource` 赋值挪到 `handleStart` 真实启动处。
- **OBS-5（`:323-332`）**：`refreshForegroundForActiveState` 先 `startForegroundCompat`（发一条 starting 通知）再 `updateFgsNotification(text)`，重复 START 时有一次文案闪现；`setOnlyAlertOnce(true)` 下无声音打扰，可接受。

### 11.8 未验证项（第 2 轮仍标注「未验证」）

1. **真机语音链路**：`startRecording()` 是否真成功、`read()` 是否返回 >0（特别是内录被 App 禁用时）、`recordingState` 是否确为 `RECORDSTATE_RECORDING`。
2. **Vosk 可编译性**：`vosk-android:0.3.75@aar` + `jna:5.18.1@aar` 能否解析；`r.result` / `r.partialResult` 合成属性、`LibVosk.setLogLevel`、`Model(String)`、`Recognizer(Model, 16000f)`、`acceptWaveForm(short[], int)` 与 AAR 签名是否一致（本机无 JDK/Gradle/SDK，无法编译）。
3. **Android 14 投影授权**：`startForeground(…, MEDIA_PROJECTION)` 先于 `getMediaProjection` 的强制校验、每次新 token 是否每次都弹窗、`FOREGROUND_SERVICE_MICROPHONE` 的 while-in-use 约束。
4. **R-02 真机复现与修复验证**（`dumpsys activity services` 或 instrumentation）。
5. **pending 重试时序**（20×100ms ≈ 2s、`fail(voice_err_fgs)` 文案、是否真能规避 `ForegroundServiceDidNotStartInTimeException`）。
6. 沿用 §7 的其余未验证项（OEM 后台限制、模型解包耗时/内存/发热、`silentHint` 12s 阈值、真实识别延迟与漏报/误报率等）。

### 11.9 最终路由

- **Send To Engineer（仅 1 项 P1：R-02）**。R-00 / R-01 / P2-1~P2-7 全部复验通过；`verify_voice_static.py` 117 → PASS 115 / WARN 1 / FAIL 1（FAIL = V1-117）；5 脚本合计 512 → PASS 508 / WARN 3 / FAIL 1。
- 修 R-02 后预期：`verify_voice_static.py` → **117 → PASS 116 / WARN 1 / FAIL 0**（V1-117 转 PASS），其余 4 个脚本计数不变（106/106、53→51/2/0、156/156、80/80）。
- 若 lead 判定 R-02 可延后（无用户可见影响，仅服务销毁/线程回收被推迟到系统回收），本轮其余**可交付**；交付说明请写明该已知项。

---

## 12. 修复记录（第 2 轮：R-02 + 文档同步）

> 由 software-engineer 应用；**本节只追加，不改动 §1~§11 既有内容**，不改 `assets/model-cn`、`RedPacketListenerService.kt`（sha256 仍 `580f02bf607d01124e2150131176f094445ea416fef28728370f1e4c65451551`）与 v1.0 既有逻辑。

### 12.1 R-02 根因（一句话）

`stopSelf(startId)` 的契约是「仅当入参 == 最近一次 `onStartCommand` 的 startId 才停止」，而用户点「停止」本身又是一条新的 `onStartCommand`（latest 由 N 变 N+1），于是 worker 收尾的 `stopSelf(N)` 恒为 no-op → `onDestroy()` 不执行 → `worker.shutdownNow()` 不执行，服务实例与单线程 Executor 滞留到系统回收。

### 12.2 改动（仅 `service/VoiceMonitorService.kt`，按 QA §11.6 补丁逐条落地）

| 位置 | 改动 |
|---|---|
| `:99-107` | 新增字段 `@Volatile private var stopOwnerStartId: Int = 0`（注释写明：记录「最近一条命令」的 startId，供 worker 收尾按正确 startId 停服；系统停服 API 的 startId 契约 + 用户点「停止」会顶大 startId） |
| `:166-170` | `onStartCommand(intent, flags, startId)` 的 `try` 内**第一条语句** `stopOwnerStartId = startId`（`:170`；`ACTION_START` / `ACTION_STOP` / 未知 action / `null` intent 全部统一归最新命令） |
| `:130-133` | `pendingStartRunnable` 中真正执行 `handleStart(pending, id)` **之前** `stopOwnerStartId = id`（pending 的 startId 不经过 `onStartCommand`）；`schedulePendingStart` 内**不赋值**（否则后续 STOP 的 startId 会被覆盖） |
| `:301-322` | worker finally（仍在 `if (sessionSeq == mySession)` 内）严格顺序：`val sid = stopOwnerStartId`（`:306`，在 `workerAlive = false`(:313) **之前**读，防主线程 pending 立刻起新会话改写该字段导致误杀）→ `cleanupResources()`(:308) → `workerAlive = false; workerSubmitted = false`(:313-314) → `stopSelf(sid)`(:318) |

未使用无参 `stopSelf()` 兜底（`workerAlive=false` 后 pending 可立即起新会话，会误杀、等同复活 R-01）；未用 `stopSelfResult` 二次判断（QA §11.6 明确不建议）。无参 `stopSelf()` 全文件 5 处（`:174` null intent、`:182` unknown action、`:193` `onStartCommand` catch、`:448` `handleStopAction` 且 `!workerSubmitted`、`:505` `fail` 且 `!workerSubmitted`），worker finally 内**无**无参 `stopSelf()`。

### 12.3 文档同步（QA V1-105，3 处 + 顺带 2 处一致性）

| 位置 | 改动 |
|---|---|
| `docs/02-ARCHITECTURE.md:439` | 状态字段行去掉已删除的两个布尔字段 → 改为 `restoredFromState: Boolean`（`savedInstanceState != null`，抑制重建重复弹首次说明）+「无任何『待启动』类中间状态字段，启动流程由 launcher 回调直接推进」 |
| `docs/02-ARCHITECTURE.md:441-442` | `onVoiceToggleClick()` 流程改当前实现（校验通过后直接 `continueStartVoice()`，不落中间状态）；`continueStartVoice()` 拆出：`!hasRecordAudio → recordAudioLauncher.launch(RECORD_AUDIO)`（回调再进 `continueStartVoice()`）/ `MIC → startMic(this)` / `INTERNAL → projectionLauncher.launch(createScreenCaptureIntent())` |
| `docs/02-ARCHITECTURE.md:586` | 防泄漏清单里「中间状态字段复位」一项改为「权限/录屏回调全部走 `continueStartVoice()` 重新判定（无中间状态字段需复位）」 |
| `docs/02-ARCHITECTURE.md:637`（改写后仍在 §15.3） | `about_permission_body` 权限口径同步为 strings 现行文案：**麦克风（RECORD_AUDIO，内部音频与麦克风两种来源都需要，只在开启语音监听时运行时申请；麦克风模式下用于拾取手机外放的声音）**，其余权限与「仍不含 INTERNET / 无障碍 / 悬浮窗 / 读屏 / 点击 / OCR」不变 |
| `docs/01-PRD.md:281` | `RECORD_AUDIO` 条目同口径：内部音频与麦克风两种来源都需要（`AudioPlaybackCapture` 场景同受系统要求），只在开启语音监听时运行时申请 |
| `docs/02-ARCHITECTURE.md:424`、`:426`、`:430`、`:584` | 顺带把 §11.3/§11.4/§13.3 的停服语义同步为 R-02 后的实现（`stopOwnerStartId`、worker finally `val sid → cleanup → 释放守卫 → stopSelf(sid)`、禁止 worker finally 无参 `stopSelf()`）；`captureLoop` 行同步第 1 轮 `read()==0` 退避/25 次 逻辑 |

### 12.4 修复后自检（工程侧实跑输出）

- `stopOwnerStartId`：声明 1 处（`VoiceMonitorService.kt:107`）、`onStartCommand` 首行赋值 1 处（`:170`）、`pendingStartRunnable` 真启动前赋值 1 处（`:132`）、finally 读值 1 处（`:306` `val sid = stopOwnerStartId`）。
- worker finally 内偏移（实跑）：`if (sessionSeq == mySession)`@314 < `val sid = stopOwnerStartId`@514 < `cleanupResources()`@599 < `workerAlive = false`@862 < `workerSubmitted = false`@906 < `stopSelf(sid)`@1154；finally 区内无参 `stopSelf()` = **false**（注释里也不出现该字面量，避免污染 V1-52 探针）；`handleStart` 的 `workerAlive` 分支与 `isActive` 分支内 `stopSelf` = 0。
- 全文件 `stopSelf(startId)` = **0 处**（旧形式已全部替换，注释亦不保留该字面量）；无参 `stopSelf()` **5 处**，全在允许的兜底路径（`:174` null intent、`:182` unknown action、`:193` `onStartCommand` catch、`:448` `handleStopAction` 且 `!workerSubmitted`、`:505` `fail` 且 `!workerSubmitted`）；带参 `stopSelf(sid)` 仅 `:318` 1 处（worker finally）。
- 已删的两个 UI 中间状态字段（P2-2）：`docs/01-PRD.md` 0 命中、`docs/02-ARCHITECTURE.md` 0 命中、`README.md` 0 命中。（`docs/05-QA-VOICE-REPORT.md` §1~§11 的**历史记录**仍保留 8 处旧引用——按「不改 §1~§11」的要求未动；本节亦不写该标识符，故全 docs grep 的剩余命中全部落在 §1~§11 历史文本里。）
- 既有红线未动：`<string ` = 154；`CoreLogicTest` `@Test` = 38；`RedPacketListenerService.kt` sha256 = `580f02bf607d01124e2150131176f094445ea416fef28728370f1e4c65451551`（225 行、无 voice 字样）；`assets/model-cn` 14 文件 / 68,292,271 字节；Manifest `uses-permission` 6 条（`mediaProjection|microphone` 服务声明不变）；`core/` 无 `import android`。
- 结构：14 个 XML 良构；`R.string`/`@string` 双向一致（154 key）；占位符实参数一致；`findViewById` 全部命中（51/52，唯一未用 `tilKeyword` 为 v1.0 既有）；25 个 Kotlin 源文件括号/引号平衡。
- 顺带实跑 QA 现有脚本（**工程师未改 `docs/qa/` 任何脚本**）：`verify_voice_static.py` 117 项 → **PASS 114 / WARN 1 / FAIL 2**，两个 FAIL 均为 `V1-51`/`V1-52` 的探针字面量 `stopSelf(startId)` 已被替换为 `stopSelf(sid)`（脚本侧取值来源需按 §12.5 第 1 条同步，断言强度不变），`V1-117` 已转 PASS；`verify_voice_matcher.py` 106/106、`verify_static_v11.py` 53 → 51/2/0、`verify_core_vectors.py` 156/156、`verify_core_test_parity.py` 80/80 计数全部不变。

### 12.5 给 QA 重跑提示（第 3 轮，脚本锚点同步）

本轮按 QA §11.6 的补丁把 finally 的入参由「会话 startId」改为「`stopOwnerStartId`」，**以下几个探针需同步**（均不改断言强度，只改取值来源）：
1. `V1-51` / `V1-52`：`pos(wp, "stopSelf(startId)")` → 改找 `stopSelf(sid)`，并新增断言 `val sid = stopOwnerStartId` 位置 < `cleanupResources()`、且 < `workerAlive = false`（这正是 R-02 修复的核心不变量）；`"stopSelf()" in wp` 的负向断言可原样保留（仍应 PASS）。
2. `V1-117`：`stopSelf(startId)` 计数探针（旧断言「仅 1 处」的前提是旧缺陷存在）→ 改为验证新链路：`stopOwnerStartId` 声明 1 + `onStartCommand` try 首行赋值 1 + `pendingStartRunnable` 真启动前赋值 1 + finally `stopSelf(sid)`，可翻 PASS。
3. `V1-105`：`docs/01-PRD.md:281`、`docs/02-ARCHITECTURE.md:439/441/444/586/637` 的旧口径 / 旧字段探针可翻 PASS（被删字段名在 PRD、架构、README 命中 0，仅本报告 §1~§11 历史文本保留 8 处）。
4. `V1-108` / `V1-111`（`workerAlive` / `isActive` 分支内无 `stopSelf`）不受影响。

### 12.6 仍未验证（需真机）

「开始 → 停止」后 `adb shell dumpsys activity services | grep -i VoiceMonitorService` 应无残留（`onDestroy` 已执行、`worker.shutdownNow()` 已调用）；以及 §11.8 列出的真机项（`startRecording()` 后 `read()` 是否 >0、Vosk AAR 可编译性、Android 14 单次 MediaProjection token、65MB 首次解包耗时/内存）。


---

## 13. 第 3 轮回归（R-02 修复 + 文档同步复验）

> 执行者：QA「严过关」。输入：工程师 §12（自检 IS_PASS: YES）+ 本机实跑 5 个脚本 + 独立核对 + R-02 补丁逻辑复核。
> 本节只追加，不改动 §1~§12 与工程源码/assets；脚本侧仅改 `docs/qa/verify_voice_static.py` 的锚点与新断言（未放宽任何断言）。

### 13.1 结论摘要

- **5 个脚本实跑**：`verify_voice_matcher.py` 106/106；`verify_voice_static.py` 118 项 → **PASS 117 / WARN 0 / FAIL 1**；`verify_static_v11.py` 53 → 51/2/0；`verify_core_vectors.py` 156/156；`verify_core_test_parity.py` 80/80。合计 **513 项 → PASS 510 / WARN 2 / FAIL 1**。
- **R-02 已修并复验通过**：`stopOwnerStartId`（`:107`）+ `onStartCommand:170` + `pendingStartRunnable:132` 赋值 + finally `val sid`（`:306`）先于 `cleanupResources()`/`workerAlive=false` + `stopSelf(sid)`（`:318`，全文件仅 1 处）；`stopSelf(startId)` 字面量 0 处；无参 `stopSelf()` 仅 5 处允许兜底（`:174/:182/:193/:448/:505`）→ `V1-51` / `V1-52` / `V1-117` 全 PASS。
- **文档同步已核实**：docs/01-PRD.md、docs/02-ARCHITECTURE.md、README.md 中 `pendingVoiceStart`/`suppressVoiceRadio` 0 命中；「仅麦克风申请」旧口径 0 命中；三处均写「内部音频与麦克风两种来源都需要」→ `V1-105` 由 WARN 翻 **PASS**（现在 WARN 仅剩 `verify_static_v11.py` 的旧有 S15b / S22）。
- **红线全部未动**：strings 154、@Test 38、`RedPacketListenerService.kt` sha256 `580f02bf…65451551`（225 行）、assets 14 文件 / 68,292,271 字节、Manifest 6 权限 + `mediaProjection|microphone`、core/ 0 个 `import android`、14 XML 良构、25 kt 括号平衡；报告 §1~§11（:1-680）与 §12（:684-734）未被改动。
- **R-02 补丁逻辑复核**：3 个问点里 2 个 OK，1 个发现**新问题 R-03（P1）**——`stopOwnerStartId` 在 `onStartCommand` 入口无条件赋值，会把「被暂存到 pending 的 START」的 startId 提前变成停服依据，导致「停止后立刻再开始」时旧 worker 的 `stopSelf(sid)` 把服务停掉、pending 被 onDestroy 清掉、新开始被吞（§13.6）。
- **最终路由：Send To Engineer（仅 1 项 P1：R-03）**。R-02 修复本身正确、可保留；只需把 `stopOwnerStartId` 的赋值位置从 `onStartCommand` 入口挪到 3 处「真正拥有服务归属」的分支 + pending 耗尽分支补 1 行。

### 13.2 5 个脚本实跑结果（第 2 轮 → 第 3 轮）

| 脚本 | 第 2 轮 | 第 3 轮实跑 | 变化说明 |
|---|---|---|---|
| `docs/qa/verify_voice_matcher.py` | 106/106 | **106 → 106/0** | 未改，原样重跑 |
| `docs/qa/verify_voice_static.py` | 117 → 115/1/1 | **118 → 117/0/1** | V1-51/52/105/117 锚点与断言随 R-02 修复同步（3 条翻 PASS + 1 条重写）；新增 1 条 V1-118（R-03） |
| `docs/qa/verify_static_v11.py` | 51/2/0 | **53 → 51/2/0** | 未改，原样重跑（2 WARN = 旧有 S15b tilKeyword / S22 wrapper jar） |
| `docs/qa/verify_core_vectors.py` | 156/156 | **156/156** | 未改，原样重跑 |
| `docs/qa/verify_core_test_parity.py` | 80/80 | **80/80** | 未改，原样重跑 |

### 13.3 断言更新 / 新增清单（verify_voice_static.py）

**更新（4 条，均只随修复改锚点，强度不变）**

| 编号 | 第 2 轮 | 第 3 轮 | 结果 |
|---|---|---|---|
| V1-51 | guard → cleanup → alive → submitted → `stopSelf(startId)` | guard → **`val sid = stopOwnerStartId`** → cleanup → alive → submitted → **`stopSelf(sid)`**（偏移 314/514/599/862/906/1154） | PASS |
| V1-52 | 无 R-01 竞态（cleanup 先于 alive） | **R-01 + R-02 不变量**：`val sid` 先于 cleanup 与 alive；finally 无无参 `stopSelf()`；全文件无 `stopSelf(startId)` | PASS |
| V1-105 | WARN：PRD/架构仍是旧措辞 | **PASS**：实读 docs/01-PRD.md、docs/02-ARCHITECTURE.md、README.md → 旧字段/旧口径 0 命中 + 三处新口径齐全 | PASS |
| V1-117 | FAIL（R-02：`stopSelf(startId)` 恒 no-op） | 改验修复链路：`stopOwnerStartId` 声明 1 处（@Volatile）+ `onStartCommand` try 首条赋值（早于 null 守卫）+ pending 真启动前赋值（早于 `handleStart(pending, id)`）+ `schedulePendingStart` 不含该字段 + finally `val sid` 早于 `workerAlive=false` + `stopSelf(sid)` 恰 1 处 + `stopSelf(startId)` 0 处 | PASS |

**新增（1 条，计入总数 117 → 118）**

| 编号 | 断言 | 结果 | 证据 |
|---|---|---|---|
| **V1-118** | **【R-03 新发现】`stopOwnerStartId` 在 `onStartCommand` 入口无条件赋值（含被暂存到 pending 的 START）** | **FAIL** | 入口赋值 `:170` 早于 null 守卫 `:171`；`handleStart` 内 0 处赋值、`handleStopAction` 内 0 处赋值 → 被暂存的 START 的 startId 提前成为停服依据（§13.6） |

### 13.4 独立核对输出（不依赖自检）

```
$ grep -c 'stopSelf(startId)' VoiceMonitorService.kt          → 0
$ grep -n 'stopSelf(sid)' VoiceMonitorService.kt              → 318（仅 1 处）
$ grep -n 'stopSelf()' VoiceMonitorService.kt                 → 174 / 182 / 193（onStartCommand null/unknown/catch）、448（handleStopAction !workerSubmitted）、505（fail !workerSubmitted）—— 5 处，全为允许兜底；worker finally 内 0 处
$ grep -n 'stopOwnerStartId' VoiceMonitorService.kt           → 107（声明 @Volatile）/ 132（pendingStartRunnable）/ 170（onStartCommand try 首条）/ 306（val sid = …）
$ python verify_voice_static.py（V1-51 实测偏移）               → guard 314 < sid 514 < cleanup 599 < alive 862 < submitted 906 < stopSelf(sid) 1154
$ grep -c 'pendingVoiceStart|suppressVoiceRadio' PRD/ARCH/README → 0 / 0 / 0（报告 §1~§11 历史记录保留，未改）
$ grep -n '仅麦克风模式申请|仅选「麦克风」' PRD/ARCH/README    → 0 命中
$ strings.xml '<string '                                      → 154；CoreLogicTest '@Test' → 38
$ sha256 RedPacketListenerService.kt                          → 580f02bf607d01124e2150131176f094445ea416fef28728370f1e4c65451551（225 行）
$ assets/model-cn                                             → 14 文件 / 68,292,271 字节
$ Manifest                                                    → uses-permission 6；service foregroundServiceType="mediaProjection|microphone"
$ core/ '^import android'                                     → 0；XML 14；kt 25（V1-32 / V1-101 重跑全绿）
$ docs/05-QA-VOICE-REPORT.md                                  → 734 行；§11 末行仍为 :680 原文，§12 起于 :684（§1~§12 未改）
```

### 13.5 R-02 补丁逻辑复核（逐问）

| 问点 | 复核结论 |
|---|---|
| ① pending 重试耗尽 `fail(voice_err_fgs)` 时 `workerAlive` 仍 true（旧 worker 卡死），`stopOwnerStartId` 是 pending 的 id 还是更早命令的 id？会漏停吗？ | **当前实现不漏停**：入口 `:170` 已把 pending 的 startId 记为 `stopOwnerStartId`；耗尽后 `clearPendingStart()` 只清 pending 字段、不清该 id；旧 worker 若最终返回 → finally `sid` = 该 id = latest → `stopSelf(sid)` 生效 → 服务停止（`state=ERROR` 保留）。若旧 worker 永久卡死 → 无任何 `stopSelf` 可执行（无解，与第 1 轮一致，记为观察）。**注意**：这条依赖「入口无条件赋值」——见 R-03 的补丁需在耗尽分支补回 1 行（§13.6）。 |
| ② `isActive` 重复 START（新 startId 顶大）后用户停止 → worker 用 STOP 的 id 停，是否 ok？ | **OK**：dup START 只 `refreshForegroundForActiveState()`；随后 STOP(N+1) 走 `onStartCommand:170` 记 N+1；worker finally 读 `sid=N+1` = latest → `stopSelf` 生效，正常停止并 `onDestroy`。若无 STOP 而会话自己 fail → `sid` = dup 的 id = latest → 同样正常停止。 |
| ③ 停止后立刻再开始（pending 路径）：旧 worker `stopSelf(sid)` 时若 `sid` 是 STOP 的 id（最新），会把新会话停掉吗？pending 真启动前 `stopOwnerStartId = id` 的时机在旧 worker 读 `sid` 之前还是之后？ | **pending 赋值本身无窗口**：`pendingStartRunnable` 只在 `!workerAlive` 后执行，而 `workerAlive=false` 在 `val sid` 之后 → pending 的赋值总在 `sid` 读**之后**，不会污染本次 `sid`。**但发现新问题 R-03**：真正污染 `sid` 的是 `onStartCommand:170`——被暂存的 START 在 `schedulePendingStart` 之前就已把 `stopOwnerStartId` 写成它自己的 startId；旧 worker 读到的 `sid` 就是「新 START 的 id」，而它恰是最新 `onStartCommand` 的 id → `stopSelf(sid)` 真正停服 → `onDestroy` 清 pending → 新开始被吞（§13.6）。 |

### 13.6 新发现 R-03（P1，确定性，R-02 补丁引入）

**一句话**：`stopOwnerStartId = startId` 写在 `onStartCommand` 入口（`:170`），对「因 `workerAlive` 被暂存到 pending 的 START」也生效 → 旧 worker 的 `val sid`（`:306`）读到的恰是这次**尚未建会话**的 START 的 id → `stopSelf(sid)`（`:318`）等于最新 startId → 服务被真正停止 → `onDestroy` 的 `clearPendingStart()`（`:205`）+ `handler.removeCallbacksAndMessages(null)` + `worker.shutdownNow()`（`:240`）把 pending 清掉 → **这次「开始」永不生效**。

**触发时序（逐行）**：
1. 会话 1：`START(1)` 真实启动（`handleStart:250`，`mySession=1`），worker 进入 `runPipeline`；首次运行在 `VoiceModelStore.ensureUnpacked()`（65MB/14 文件）或 `engine.load()` 里，**已耗时数秒**（state=LOADING）。
2. 用户点「停止」：`ACTION_STOP(2)` → `onStartCommand:170` 写 `stopOwnerStartId=2` → `handleStopAction():439 → requestStop():456`：`state=IDLE`、`stopRequested=true`、`clearPendingStart()`、`closeAudio()`（无 record 可关）、`stopForegroundAndNotify()`；`workerSubmitted` 为 true → 不走 `:441-452` 的 `stopSelf()` —— 此时无任何 `stopSelf`。
3. 用户再点「开始」：`ACTION_START(3)` → `onStartCommand:170` 写 `stopOwnerStartId=3` → `handleStart(intent,3)`：`isActive()`=false（IDLE）；`workerAlive`=true（worker 仍在解包/加载）→ `schedulePendingStart`（`:258-263`）：`pendingIntent/pendingStartId=3`、`startForegroundCompat`、`postDelayed(pendingStartRunnable, 100ms)`；**不创建会话**、`sessionSeq` 仍为 1。
4. 解包/加载结束 → `runPipeline` 的 `if (stopRequested) return` → worker `finally`：`sessionSeq(1) == mySession(1)` → `val sid = stopOwnerStartId`（`:306`）= **3**（第 3 步写入的 pending id）→ `cleanupResources()` → `workerAlive=false` → `workerSubmitted=false` → `stopSelf(3)`（`:318`）。
5. 最近一次 `onStartCommand` 的 startId 就是 3 → 系统真正停服 → 主线程 `onDestroy()`：`clearPendingStart()`（清掉 pendingIntent/pendingStartId + `removeCallbacks(pendingStartRunnable)`）+ `handler.removeCallbacksAndMessages(null)` → 100ms 的 pending 重试**永不再跑**；`worker.shutdownNow()`；`state` 非活动态 → 保持 IDLE。
6. 用户看到：常驻通知出现（`startForegroundCompat` 已在第 3 步调用）后随即消失，卡片回到「开始语音监听」(IDLE)，**无任何错误提示**，这次「开始」等于没点。

**窗口有多大**：只有当「新 START 在旧 worker 读 `sid` 之前到达」才触发。旧 worker 读 `sid` 的时刻 = `captureLoop`/`runPipeline` 退出后立刻进入 finally 的首行：
- LISTENING 下：`requestStop → closeAudio()` 打断 `read()`，约 1 个块周期（≤128ms）内退出 → 窗口毫秒级（人工难以命中）；
- **LOADING 下**（首次解包 65MB / `engine.load()`）：`ensureUnpacked()`/`load()` 不可打断，`stopRequested` 要等它们返回才被检查 → **窗口 = 剩余解包/加载时间（秒级）** → 用户「停止 → 再点开始」几乎必现；
- 同理 ERROR 态之后旧 worker 仍在 draining（cleanup 数十~数百 ms）时点「重新开始」也落在窗口内（较小）。

**影响**：用户点「开始」被吞（通知闪一下消失、状态 IDLE、无记录/无提醒），直到下一次点击才可能成功（下一次点击在 `workerAlive=false` 后 → 正常启动）。无崩溃、无脏状态、不误触发提醒。属于 R-01/pending 机制本想保护的「停止后立刻再开始」场景被反向破坏 → **P1（功能，确定性可复现）**。

**最小补丁（把赋值从入口挪到「真正拥有服务归属」的分支；共 4 处改动 + 1 行补齐）**

```kotlin
// ① 删掉 onStartCommand try 内的入口赋值（:170 的 stopOwnerStartId = startId），其余不动
//    （null intent / 未知 action 路径本来就立即无参 stopSelf()，不需要它）

// ② handleStart 的 isActive() 分支（重复 START = 终态命令，会话仍继续）：
if (isActive()) {
    stopOwnerStartId = startId        // ← 新增：最新命令归它负责停服
    ...
    refreshForegroundForActiveState()
    return
}

// ③ handleStart 的真实启动分支（val mySession = ++sessionSeq 之后）：
val mySession = ++sessionSeq
stopOwnerStartId = startId            // ← 新增：本会话拥有服务归属

// ④ ACTION_STOP 传参并在方法首行赋值：
ACTION_STOP -> handleStopAction(startId)
...
private fun handleStopAction(startId: Int) {
    stopOwnerStartId = startId        // ← 新增：STOP 是最新命令，由它负责停服
    requestStop()
    ...
}

// ⑤ pendingStartRunnable：保留 `stopOwnerStartId = id` 在 handleStart(pending, id) 之前（与 ③ 等价，冗余无害）
//    注意：schedulePendingStart 内仍不赋值（正确）

// ⑥ pending 重试耗尽分支（保持 ① 之下的「耗尽后仍能停服」，见 §13.5 问 1）：
pendingRetryCount += 1
if (pendingRetryCount >= MAX_PENDING_RETRIES) {
    val stuckId = pendingStartId      // ← 新增：先取值
    clearPendingStart()
    stopOwnerStartId = stuckId        // ← 新增：旧 worker 卡死后返回时用该 id 收尾
    fail(R.string.voice_err_fgs)
    return
}
```

**补丁后各场景推演（QA 已逐条走查）**

| 场景 | `stopOwnerStartId` 轨迹 | 结果 |
|---|---|---|
| 正常 START(1) → STOP(2) | ③ 写 1 → ④ 写 2 → worker `sid=2` | `stopSelf(2)`，latest=2 → **正常停止** ✔ |
| LOADING → STOP(2) → START(3) 暂存 | ③ 写 1 → ④ 写 2 → pending **不写**（仍 2）→ worker `sid=2` | `stopSelf(2)`，latest=3 → **no-op** ✔ → pending 100ms 后 `!workerAlive` → ⑤ 写 3 → `handleStart(pending,3)` → 新会话正常 ✔ |
| LOADING → STOP(2) → START(3) → STOP(4) | 2 → (pending 不写) → ④ 写 4 → worker `sid=4` | `stopSelf(4)`，latest=4 → 停止 ✔（pending 已被清） |
| dup START(2) 且 active → 后续 fail / STOP | ③ 写 1 → ② 写 2 → 之后 ④ 写 STOP id 或保持 2 | `sid` = latest → 正常停止 ✔ |
| fail → ERROR → START(2) 暂存 → pending 耗尽 | ③ 写 1 → ⑥ 写 2 → 旧 worker 最终返回 `sid=2` | `stopSelf(2)`，latest=2 → 停止 ✔（`state=ERROR` 保留） |
| ERROR 态「重新开始」且旧 worker 仍在 cleanup | ① 不写 → worker `sid=1`（会话 1） | `stopSelf(1)`，latest=2 → no-op ✔ → pending 正常起会话 2 ✔ |

**为什么不保留入口赋值再打补丁**：入口赋值无法区分「即将建会话的 START」与「将被暂存的 START」（要等 `handleStart` 里的 `isActive()/workerAlive` 判定），所以只能挪到判定之后的 3 个分支。

### 13.7 遗留 WARN / OBS / 未验证

- **WARN（仅 `verify_static_v11.py` 旧有 2 条，非本轮引入）**：`S15b`（布局 id `tilKeyword` 在 v1.0 即未被引用）、`S22`（Gradle wrapper 3 个文件缺失，Android Studio 内可直接 Sync）；`verify_voice_static.py` 本轮 WARN 已清零。
- **OBS（沿用 §11.7，工程师本轮未动，不阻断）**：`workerSubmitted=false` 与 `workerAlive=false` 两条相邻写的极窄交错（`:313-314`）；`pendingIntent/pendingStartId/pendingRetryCount` 无 `@Volatile`（`:110-116`）；`runPipeline` catch 内 `fail()` 未先判 `stopRequested`；`schedulePendingStart` 提前写 `activeSource`（`:369`，仅显示文案）；`refreshForegroundForActiveState` 连续两次 notify。以上均为 OBS 级，未计入 FAIL。
- **未验证项（与 §11.8 相同，仍标注「未验证」）**：真机语音链路（`startRecording()` 成功性 / `read()>0` / 内录被 App 禁录时表现）；Vosk AAR 解析与 API 签名可编译性；Android 14 单次 MediaProjection token 与 while-in-use 约束；`dumpsys activity services` 实测「停止后无残留」；`65MB` 首次解包耗时/内存与 pending 2s 重试时序实测；R-03 真机复现（LOADING 期间「总开关关 → 立刻点开始」）。

### 13.8 最终路由

- **Send To Engineer（仅 1 项 P1：R-03）**。R-02 已修好（`V1-51/52/117` PASS）、文档同步已核实（`V1-105` PASS）、红线未动、其余 4 脚本计数不变。
- R-03 补丁落地后预期：`verify_voice_static.py` → **118 → PASS 118 / WARN 0 / FAIL 0**（`V1-118` 转 PASS；若同时把 §13.6 的 ③④⑥ 落到位，`V1-117` 仍 PASS），其余 4 脚本保持 106/106、51/2/0、156/156、80/80。
- 若 lead 判定 R-03 也可延后：需在交付说明写明「LOADING/解包期间『停止 → 立刻再开始』的第二次点击可能不生效，重新点一次即可」——QA 不建议延后（用户可见、秒级窗口可命中）。

---

## 14. 修复记录（第 3 轮：R-03）

> 由 software-engineer 应用；**本节只追加，不改动 §1~§13 既有内容**，不改 `assets/model-cn`、`RedPacketListenerService.kt`（sha256 仍 `580f02bf607d01124e2150131176f094445ea416fef28728370f1e4c65451551`）与 v1.0 既有逻辑。实现逐条照 QA §13.6 的最小补丁。

### 14.1 R-03 根因（一句话）

`stopOwnerStartId = startId` 原写在 `onStartCommand` 入口，对「因 `workerAlive` 被暂存进 pending 的 START」也生效 → 旧 worker 收尾时 `val sid` 读到的正是这个**尚未建会话**的 START id（== 最新 startId）→ `stopSelf(sid)` 真的停服 → `onDestroy` 的 `clearPendingStart()` + `removeCallbacksAndMessages` + `worker.shutdownNow()` 把 pending 清掉 → 用户「停止后立刻再开始」的第二次点击被吞（LOADING/解包秒级窗口内几乎必现）。

### 14.2 改动（仅 `service/VoiceMonitorService.kt` + 架构文档同步）

| 位置 | 改动 |
|---|---|
| `:99-113` | 字段 KDoc 改为「分支归属」口径（列出 4 类归属分支 + `schedulePendingStart` 只暂存不赋值）；`@Volatile private var stopOwnerStartId: Int = 0` 不变 |
| `:176-180` | **删除** `onStartCommand` 的 `try` 内入口赋值（原 `:170`），改为一行说明「为什么不能在入口写」的注释；null intent / 未知 action / `handleStart(intent, startId)` 分派与 catch 兜底均未动 |
| `:187-189` | `ACTION_STOP -> handleStopAction(startId)`（传参） |
| `:261-269` | `handleStart` 的 `isActive()`（重复 START = 终态命令）分支首部加 `stopOwnerStartId = startId`（`:266`） |
| `:279-282` | `handleStart` 真实启动分支：`val mySession = ++sessionSeq` 之后加 `stopOwnerStartId = startId`（`:282`，在 `startForegroundCompat` / `attachProjection` / 投递 worker 之前） |
| `:453-457` | `private fun handleStopAction(startId: Int)`，函数体首行 `stopOwnerStartId = startId`（`:456`，在 `requestStop()` 之前） |
| `:138` | `pendingStartRunnable` 真启动前 `stopOwnerStartId = id` **保留**（`:138` < `handleStart(pending, id)` `:139`）；`schedulePendingStart` 内仍 0 赋值（与 ③ 等价的冗余，无害） |
| `:143-151` | pending 重试耗尽分支：`val stuckId = pendingStartId` → `clearPendingStart()` → `stopOwnerStartId = stuckId` → `fail(R.string.voice_err_fgs)`（保住「耗尽后旧 worker 返回仍能停服」，`:147-150`） |
| `:316-334` | worker finally **未改**：`if (sessionSeq == mySession)`(:318) → `val sid = stopOwnerStartId`(:321) → `cleanupResources()`(:323) → `workerAlive = false`(:328) → `workerSubmitted = false`(:329) → `stopSelf(sid)`(:333) |
| `docs/02-ARCHITECTURE.md:424` | `onStartCommand` 行去掉「第一行 `stopOwnerStartId = startId`」，改为「**不在入口赋值**（R-03）+ 4 类归属分支各自更新」；同一行 `ACTION_STOP → handleStopAction(startId)`（首行赋值） |
| `docs/02-ARCHITECTURE.md:426` | `sid` 说明改为「归属命令的 startId，由 handleStart 真实启动 / 重复 START / handleStopAction / pending 真启动与耗尽各自更新」 |

### 14.3 6 条路径推演（按已落地代码逐行核对）

| # | 场景 | `stopOwnerStartId` 轨迹 | 结果 |
|---|---|---|---|
| 1 | 正常 `START(1)` → `STOP(2)` | ③ 真实启动写 1 → ④ `handleStopAction(2)` 写 2 → worker `sid=2` | `stopSelf(2)`，latest=2 → **停止**，`onDestroy` 执行 ✔ |
| 2 | `LOADING` → `STOP(2)` → `START(3)`（被暂存 pending） | ③ 写 1 → ④ 写 2 → **pending 不写**（仍 2）→ worker `sid=2` | `stopSelf(2)`，latest=3 → no-op（不会停服/不会清 pending）✔ → `workerAlive=false` → 100ms 后 ⑤ 写 3 → `handleStart(pending,3)` → ③ 再写 3 → **新会话正常启动** ✔（R-03 已消除） |
| 3 | `STOP(2)` → `START(3)`（pending）→ `STOP(4)` | 2 → pending 不写 → ④ `handleStopAction(4)` 写 4 → `requestStop` 清 pending → worker `sid=4` | `stopSelf(4)`，latest=4 → **停止** ✔（pending 已被 STOP 清掉，不会再起会话） |
| 4 | 重复 `START(2)` 且 `isActive()` | ③ 写 1 → ② `isActive` 分支写 2 → 之后 STOP/失败时 worker `sid` = 最新值 | `sid == latest` → 会话结束/失败时 **正常停服** ✔（否则服务实例滞留） |
| 5 | `fail` → ERROR → `START(2)` 暂存 pending → 重试耗尽 | ③ 写 1 → pending 不写 → ⑥ `stuckId=2` + 清 pending + 写 2 → `fail(voice_err_fgs)` → 旧 worker 返回 `sid=2` | `stopSelf(2)`，latest=2 → **停服** ✔ 且 `state=ERROR` / `lastError` 保留（`fail` 先置 ERROR，`onDestroy` 只把活动态回落 IDLE） |
| 6 | ERROR 态「重新开始」，旧 worker 仍在 `cleanupResources` | ① 不写（仍 1）→ `START(2)` 走 `workerAlive` 分支暂存 pending（不写）→ 旧 worker `sid=1` | `stopSelf(1)`，latest=2 → no-op ✔ → pending 100ms 后写 2 → `handleStart(pending,2)` → 新会话正常 ✔ |

### 14.4 修复后自检（工程侧实跑输出）

- `stopOwnerStartId =` 赋值点 **恰好 5 处**：`isActive` 分支 `:266`、真实启动 `:282`（`++sessionSeq` 之后）、`handleStopAction` 首行 `:456`、`pendingStartRunnable` 真启动前 `:138`、耗尽分支 `:149`；`onStartCommand` 内赋值 **0 处**（`osc` 区间 `re.search(r"^\s*stopOwnerStartId\s*=", osc, re.M)` = None）；`schedulePendingStart` 内 0 处。
- `handleStopAction(startId: Int)` 签名（`:454`）与调用 `ACTION_STOP -> handleStopAction(startId)`（`:189`）一致，全工程无无参 `handleStopAction()` 调用。
- finally 顺序不变（字符偏移 / 行号）：`if (sessionSeq == mySession)` 314/318 → `val sid = stopOwnerStartId` 514/321 → `cleanupResources()` 599/323 → `workerAlive = false` 862/328 → `workerSubmitted = false` 906/329 → `stopSelf(sid)` 1154/333；`"stopSelf()" in wp` = **False**；全文件 `stopSelf(startId)` = **0**；无参 `stopSelf()` = **5**（`:184`/`:192`/`:203` onStartCommand 的 null/unknown/catch、`:465` `handleStopAction` 且 `!workerSubmitted`、`:522` `fail` 且 `!workerSubmitted`）；`^\s*stopSelf\(sid\)\s*$` 行数 = **1**（`:333`）。
- 红线未动：`<string ` = 154；`@Test` = 38；`RedPacketListenerService.kt` sha256 = `580f02bf607d01124e2150131176f094445ea416fef28728370f1e4c65451551`（225 行、无 voice 字样）；`assets/model-cn` 14 文件 / 68,292,271 字节；Manifest `uses-permission` 6 条（voice service `mediaProjection|microphone` 不变）；`core/` 无 `import android`。
- 结构：14 个 XML 良构；`R.string`/`@string` 双向一致（154 key）；占位符实参一致；`findViewById` 51/52（唯一未用 `tilKeyword` 为 v1.0 既有）；25 个 Kotlin 源文件括号/引号平衡（去注释/字符串后 0 不平衡）。
- 实跑 QA 现有脚本（**未改 `docs/qa/` 任何脚本**）：`verify_voice_static.py` 118 项 → **PASS 116 / WARN 0 / FAIL 2**；`verify_voice_matcher.py` 106/106；`verify_static_v11.py` 53 → 51/2/0；`verify_core_vectors.py` 156/156；`verify_core_test_parity.py` 80/80。两个 FAIL 均为探针锚点失配（脚本侧，1 行改动）：
  1. `V1-45`：断言 `"ACTION_STOP -> handleStopAction()" in osc` → 现为 `handleStopAction(startId)`（本轮按 §13.6 ④ 改签名）。
  2. `V1-117`：断言 `0 <= at_first_assign(= "stopOwnerStartId = startId" in osc_try) < at_null_guard` → 入口赋值已按 §13.6 ① 删除，`at_first_assign = -1`；其余 6 项条件（`decl_ok`、pending 赋值顺序、`schedulePendingStart` 静默、`sid < alive`、`stopSelf(sid)` 行数 = 1、`stopSelf(startId)` 全文件 0、finally 无无参 `stopSelf()`）**仍全部为真**。
  3. `V1-118`（R-03 探针）本轮已自行转 **PASS**（`early_uncond = False`）。

### 14.5 给 QA 重跑提示（第 4 轮，脚本锚点 2 处）

1. `V1-45`：`"ACTION_STOP -> handleStopAction()" in osc` → `"ACTION_STOP -> handleStopAction(startId)" in osc`（并建议加 `handleStopAction(startId: Int)` 签名与 `stopOwnerStartId = startId` 首行断言）。
2. `V1-117`：把「`onStartCommand` try 首条赋值」这一条换成「**入口赋值 0 处** + 5 处分支赋值」（`isActive` / `++sessionSeq` 后 / `handleStopAction` 首行 / pending 真启动前 / 耗尽分支，可用 `re.findall(r"stopOwnerStartId = \w+", SVC)` 计数 = 5 并核对行）；期望 `118 → PASS 118 / WARN 0 / FAIL 0`。
3. `V1-118`：可把断言从「缺陷是否仍在」改为「缺陷形态是否消失」——入口 0 赋值 + `handleStart` 内 ≥2 处赋值 + `handleStopAction` 内 1 处赋值。

### 14.6 仍未验证（真机）

「LOADING/解包期间 停止 → 立刻开始」的实机复现（`dumpsys activity services | grep VoiceMonitorService` 在新会话启动后仍应在；通知不闪退；`state` 从 IDLE 回到 LISTENING）；以及 §11.8 列出的真机项（`startRecording()` 后 `read()` 是否 >0、Vosk AAR 可编译性、Android 14 单次 MediaProjection token、65MB 首次解包耗时/内存）。


---

## 15. 第 4 轮回归（R-03 修复复验 + 最终路由）

> 执行者：QA「严过关」。输入：工程师 §14（自检 IS_PASS: YES）+ 本机实跑 5 个脚本 + 独立核对 + R-03 六条路径逐条走查。
> 本节只追加，不改动 §1~§14 与工程源码/assets；脚本侧仅同步 `docs/qa/verify_voice_static.py` 的 3 条锚点/断言（未放宽任何断言，总数不变）。

### 15.1 结论摘要

- **5 个脚本实跑**：`verify_voice_static.py` **118 → PASS 118 / WARN 0 / FAIL 0**；`verify_voice_matcher.py` 106/106；`verify_static_v11.py` 53 → 51/2/0；`verify_core_vectors.py` 156/156；`verify_core_test_parity.py` 80/80。合计 **513 项 → PASS 511 / WARN 2 / FAIL 0**（2 WARN 为 `verify_static_v11.py` 旧有 S15b/S22）。
- **R-03 已修并复验通过**：`onStartCommand` 入口赋值已删（`:176-180` 只剩注释说明）；`stopOwnerStartId =` 赋值恰好 **5 处**——`:138`（pending 真启动前）/`:149`（耗尽分支 `stuckId`）/`:266`（`isActive` 分支，早于 `refreshForegroundForActiveState()`）/`:282`（真实启动，`++sessionSeq` 之后且早于 `startForegroundCompat`）/`:456`（`handleStopAction(startId)` 首行，早于 `requestStop()`）；`schedulePendingStart` 内 0 处；`V1-117` / `V1-118` 均 PASS。
- **R-02 未回退**：finally 顺序 `guard(:318) → val sid = stopOwnerStartId(:321) → cleanupResources()(:323) → workerAlive=false(:328) → workerSubmitted=false(:329) → stopSelf(sid)(:333)`；`stopSelf(sid)` 语句仅 1 处；`stopSelf(startId)` 字面量 0 处；无参 `stopSelf()` 仅 5 处允许兜底（`:184` null intent / `:192` unknown / `:203` catch / `:465` `handleStopAction` 且 `!workerSubmitted` / `:522` `fail` 且 `!workerSubmitted`），worker finally 内 0 处。
- **文档一致**：`docs/02-ARCHITECTURE.md:424` 已写「**不在入口赋值** `stopOwnerStartId`（… = R-03）」、`:426`/`:430` 与实现同步、`:584` 防重入条目写明 worker finally 用 `stopOwnerStartId`；PRD/ARCH/README 仍 0 处旧字段/旧口径。
- **红线全部未动**：strings 154、@Test 38、`RedPacketListenerService.kt` sha256 `580f02bf…65451551`（225 行）、assets 14 文件 / 68,292,271 字节、Manifest 6 权限 + `mediaProjection|microphone`、core/ 0 个 `import android`；报告 §1~§13（:1-889）与 §14（:893-948）未被改动。
- **新观察 1 条（OBS-6，极窄窗口，非确定性）**：终态命令若落在「worker 已读 `sid`（`:321`）之后、`stopSelf(sid)`（`:333`）之前」的 `cleanupResources()` 窗口（约几十~百 ms，典型如通知栏「停止」被连点两次），`stopSelf(oldSid)` 会因 latest 被顶大而 no-op → 服务滞留到系统回收（与 R-02 同症状，但需「超额命令」落进百 ms 窗口）。给出可选 2 行加固，**不阻塞本轮交付**。
- **最终路由：NoOne（可交付）**。R-00 / R-01 / R-02 / R-03 / P2-1~P2-7 全部修复并通过复验；唯一遗留为可选 OBS-6 与 `verify_static_v11` 的 2 条历史 WARN；真机项仍按「未验证」标注（见 §15.7）。

### 15.2 5 个脚本实跑结果（第 3 轮 → 第 4 轮）

| 脚本 | 第 3 轮 | 第 4 轮实跑 | 变化说明 |
|---|---|---|---|
| `docs/qa/verify_voice_static.py` | 118 → 117/0/1 | **118 → 118/0/0** | 同步 3 条锚点/断言（V1-45 / V1-117 / V1-118），其余 115 条原样 PASS；总数不变 118 |
| `docs/qa/verify_voice_matcher.py` | 106/106 | **106/106** | 未改，原样重跑 |
| `docs/qa/verify_static_v11.py` | 51/2/0 | **51/2/0** | 未改，原样重跑（WARN = 旧有 S15b tilKeyword / S22 wrapper jar） |
| `docs/qa/verify_core_vectors.py` | 156/156 | **156/156** | 未改，原样重跑 |
| `docs/qa/verify_core_test_parity.py` | 80/80 | **80/80** | 未改，原样重跑 |

### 15.3 断言更新清单（verify_voice_static.py，3 条，均只随修复改锚点/期望）

| 编号 | 第 3 轮 | 第 4 轮 | 结果 |
|---|---|---|---|
| V1-45 | `ACTION_STOP -> handleStopAction()` | `ACTION_STOP -> handleStopAction(startId)` + `private fun handleStopAction(startId: Int)` 签名存在 + 函数体 `stopOwnerStartId = startId` 早于 `requestStop()` + **全工程无无参 `handleStopAction()` 调用**（`VoiceMonitorService.kt:189/454/456`） | PASS |
| V1-117 | 要求「onStartCommand try 首条赋值」（已删，故第 3 轮 FAIL） | 改为 R-03 新链路：`stopOwnerStartId =` 恰 **5 处**且顺序为 pending 真启动前 / 耗尽分支 `stuckId`→`clearPendingStart()`→赋值→`fail` / `isActive` 分支（早于 `refreshForegroundForActiveState()`）/ 真实启动（`++sessionSeq` 后、早于 `startForegroundCompat(src)`）/ `handleStopAction` 首行（早于 `requestStop()`）；**onStartCommand 内赋值 0 处**；`schedulePendingStart` 内 0 处；finally `val sid` 早于 `workerAlive=false` + `stopSelf(sid)` 语句恰 1 处；`stopSelf(startId)` 0 处；finally 无无参 `stopSelf()` | PASS |
| V1-118 | 缺陷形态探针（入口无条件赋值 → FAIL） | 翻为**形态消失**探针：入口 0 赋值 + `schedulePendingStart` 0 字段 + `handleStart` 内 2 处赋值 + `handleStopAction` 内 1 处赋值 + pending/耗尽分支各自赋值 | PASS |

**未新增断言**（总数保持 118）；`V1-44/51/52/105/106/107~116` 等 115 条逐条确认仍 PASS。

### 15.4 独立核对输出（不依赖自检）

```
$ grep -c 'stopSelf(startId)' VoiceMonitorService.kt         → 0
$ 语句行 stopSelf(sid)                                       → [333]（注释提及另 2 处：:104/:179，非语句）
$ 语句行 无参 stopSelf()                                     → [184, 192, 203, 465, 522]（null / unknown / catch / handleStopAction!workerSubmitted / fail!workerSubmitted）；worker finally 内 0 处
$ 语句行 stopOwnerStartId = …                                → [138, 149, 266, 282, 456]（恰 5 处）
$ onStartCommand 内 stopOwnerStartId =                       → 0（:178-180 仅注释说明「不能无条件写」）
$ grep -n handleStopAction main/java                         → :189 调用(ACTION_STOP -> handleStopAction(startId)) / :454 定义(private fun handleStopAction(startId: Int)) / 0 处无参调用
$ 耗尽分支顺序（:147-150）                                   → val stuckId = pendingStartId → clearPendingStart() → stopOwnerStartId = stuckId → fail(R.string.voice_err_fgs)
$ finally 行号顺序                                            → guard 318 → sid 321 → cleanup 323 → alive 328 → submitted 329 → stopSelf(sid) 333
$ docs/02-ARCHITECTURE.md                                    → :424「不在入口赋值 … = R-03」、:426/:430/:584 同步；PRD/ARCH/README 旧字段/旧口径 0 命中
$ docs/05-QA-VOICE-REPORT.md                                 → 948 行；§13 末仍为 :889 原文，§14 起于 :893（§1~§14 未改）
$ 红线                                                        → strings 154；@Test 38；sha256 580f02bf…65451551（225 行）；assets 14/68,292,271；Manifest 6 + mediaProjection|microphone；core/ 0 import android；14 XML；25 kt（V1-32/V1-101 重跑全绿）
```

### 15.5 R-03 六条路径复核（逐条走查落地代码）

| # | 场景 | `stopOwnerStartId` 轨迹 | 结论 |
|---|---|---|---|
| ① | `LOADING`（解包/加载中）→ `STOP(2)` → `START(3)` 暂存 pending | 真实启动 `:282` 写 1 → `handleStopAction(2)` `:456` 写 2 → `START(3)` 走 `workerAlive` 分支 `schedulePendingStart`（`:271-277`，**不写**）→ 旧 worker `val sid` `:321` 读 **2** → `stopSelf(2)`；latest = 3 → **no-op**（不会停服、不会清 pending）→ `workerAlive=false`（`:328`）→ 100ms 后 `pendingStartRunnable`（`:133-140`）：`!workerAlive` → `stopOwnerStartId = id`（`=3`，`:138`）→ `handleStart(pending,3)` → `isActive`=false（state 已被 `requestStop` 置 IDLE）→ 真实启动分支 `:282` 再写 3 → **新会话正常启动** | **R-03 已消除**；无窗口（pending 的赋值在 `workerAlive=false` 之后，而 `sid` 读在其之前） |
| ② | `STOP(2)` → `START(3)`(pending) → `STOP(4)` | 2 → pending 不写 → `handleStopAction(4)` `:456` 写 4 → `requestStop()` → `clearPendingStart()`（`:466`）清 pending → worker `sid=4` | `stopSelf(4)`，latest=4 → **正常停止**（pending 已被 STOP 清掉，不会再起会话） ✔ |
| ③ | 重复 `START(2)` 且 `isActive()` | 真实启动写 1 → `isActive` 分支 `:266` 写 2 → `refreshForegroundForActiveState()`（`:268`）→ 之后 STOP 写 STOP id 或会话自身 fail | `sid` = 最新值 = latest → 会话结束/失败时**正常停服**（不再滞留） ✔ |
| ④ | `fail` → ERROR → `START(2)` 暂存 pending → 重试耗尽（20×100ms） | 真实启动写 1 → pending 不写 → 耗尽分支 `:147-150`：`stuckId = pendingStartId(2)` → `clearPendingStart()` → `stopOwnerStartId = 2` → `fail(voice_err_fgs)` → 旧 worker 返回 `sid=2` | `stopSelf(2)`，latest=2 → **停服** ✔；`state=ERROR`/`lastError` 保留（`fail` 在 `onDestroy` 同步块里只把活动态回落 IDLE） ✔ |
| ⑤ | ERROR 态「重新开始」，旧 worker 仍在 `cleanupResources()` | 不写（仍 1）→ `START(2)` 进 pending（不写）→ 旧 worker `sid=1` | `stopSelf(1)`，latest=2 → no-op ✔ → pending 100ms 后写 2 起新会话 ✔ |
| ⑥ | `onStartCommand` 的 null intent / 未知 action / catch 兜底 | 不依赖 `stopOwnerStartId`（分别 `:184` / `:192` / `:203` 直接无参 `stopSelf()`，无参版不受 startId 约束 → 必停） | 路径未受影响 ✔ |

**补充走查**：`handleStart`、`handleStopAction`、`pendingStartRunnable`、`onStartCommand`、`onDestroy` 全在**主线程**串行执行，`handleStart` 内部不可能被另一条命令插入；worker 线程只在 finally 读一次 `stopOwnerStartId`（`:321`，`@Volatile`），且读点早于 `workerAlive=false`（`:328`）→ 新会话不可能在此之前改写该字段。逻辑闭环。

### 15.6 新观察 OBS-6（极窄窗口，非确定性；不阻塞）

- **现象**：若在 worker 已执行 `val sid = stopOwnerStartId`（`:321`）之后、执行 `stopSelf(sid)`（`:333`）之前（即 `cleanupResources()` 的耗时窗口，约几十~百 ms）又到达一条**终态命令**，例如通知栏「停止」被连点两次产生的第二条 `ACTION_STOP`、或 pending 场景下的第二条 `STOP` 落进该窗口：该命令在 `handleStopAction` 首行把 `stopOwnerStartId` 改写为新 id，worker 已用旧 `sid` → `stopSelf(oldSid)` ≠ latest → no-op；`handleStopAction` 又因 `workerSubmitted==true`（`:458`）跳过兜底 `stopSelf()` → 服务滞留到系统回收（与 R-02 症状相同：通知已撤、state=IDLE、再开正常、`onDestroy`/`worker.shutdownNow()` 延后）。
- **为何不判 P1**：与 R-02 不同，它**不是**「每次停止都发生」，而要求「超额命令」落进 `cleanupResources()` 的百 ms 级窗口（正常单次停止永远在 `sid` 读之前到达）；且无用户可见失灵。与 §11.7 的 OBS-1/OBS-2 同属极窄竞态。
- **可选加固（2 行，建议 v1.2 评估；本轮不要求）**：worker finally 在 `stopSelf(sid)` 之后补：
  ```kotlin
  // 若本会话收尾窗口内又有终态命令顶大了 startId（旧 sid 变 no-op），且此时无新会话接管，则用最新归属 id 再停一次
  if (sessionSeq == mySession && !isActive() && stopOwnerStartId != sid) {
      try { stopSelf(stopOwnerStartId) } catch (t: Throwable) { L.e(TAG, "worker stopSelf(retry) failed", t) }
  }
  ```
  安全性：`sessionSeq == mySession` 保证 pending 若已启动新会话（`handleStart` 先 `++sessionSeq`）则跳过；pending 尚未启动期间不会写 `stopOwnerStartId`，故不会误触发；`!isActive()` 排除新会话已进入 STARTING 的情况。
- 若 lead 希望本轮全收口：该 2 行不影响任何现有断言（`V1-51/52/117/118` 均不涉及其字面量），可与下次迭代一并处理。

### 15.7 遗留 WARN / OBS / 未验证

- **WARN（2 条，均为 `verify_static_v11.py` 旧有、非本轮引入）**：`S15b` 布局 id `tilKeyword`（v1.0 起未被代码引用）、`S22` Gradle wrapper 3 文件缺失（Android Studio 内可 Sync）；`verify_voice_static.py` WARN = 0。
- **OBS（沿用 §11.7 + 本轮新增 OBS-6）**：`workerAlive=false`/`workerSubmitted=false` 两条相邻写极窄交错（`:328-329`）；`pendingIntent/pendingStartId/pendingRetryCount` 无 `@Volatile`（`:115-122`）；`runPipeline` catch 内 `fail()` 未先判 `stopRequested`；`schedulePendingStart` 提前写 `activeSource`（`:369` 附近，仅标题文案）；`refreshForegroundForActiveState` 连续两次 notify；**OBS-6**（§15.6）。均不计入 FAIL。
- **未验证（真机/工具链，与 §11.8/§13.7 相同）**：`startRecording()` 真机成功性 + `read()>0` + 内录被 App 禁录时的降级文案；Vosk AAR（`vosk-android:0.3.75@aar` / `jna:5.18.1@aar`）解析与 API 签名可编译性；Android 14 单次 MediaProjection token 与 while-in-use 约束；`dumpsys activity services | grep -i VoiceMonitorService` 实测「停止后无残留」「LOADING→STOP→START 新会话存活」；65MB 首次解包耗时/内存/发热；`pending` 2s 重试时序与 FGS 5s 契约实测；Android 13+ 通知权限未授予时的表现；OEM 后台限制。以上均标注「未验证」，不视为已通过。

### 15.8 最终路由

- **NoOne（可交付）**。R-00（`startRecording`）/ R-01（「停止后立即开始」竞态）/ R-02（`stopSelf(startId)` no-op）/ R-03（pending START 提前占位）与 P2-1~P2-7 全部修复并经 4 轮复验通过；5 脚本 **513 项 → PASS 511 / WARN 2 / FAIL 0**；`verify_voice_static.py` **118/118 全 PASS**。
- 交付时应如实附带的「已知项」：① OBS-6 极窄窗口（可选 2 行加固见 §15.6）；② 2 条历史 WARN（S15b/S22，v1.0 既有）；③ §15.7 列出的真机/工具链**未验证项**（需在 Android Studio + 真机上按 README §6.2 手测确认）。

---

## 16. 真编译补充验证（GitHub Actions，2026-12-24）

> §1~§15 的 QA 结论基于本机无 Android SDK 的静态检查；本节记录首次在 GitHub Actions 真编译时暴露并修复的问题。

- 构建环境：ubuntu-latest + JDK 17 (temurin) + Android SDK 34 / build-tools 34.0.0 + Gradle 8.7；流程见 `.github/workflows/build-apk.yml`，模型由 `scripts/fetch_model.sh` 下载并校验 sha256。
- 首次真编译（run 51489249601，失败）暴露 3 个静态检查/镜像未覆盖的 Kotlin 编译错误：
  1. `voice/VoiceModelStore.kt` KDoc 中写成 `assets/model-cn/**`：Kotlin 块注释可嵌套 → `/**` 打开嵌套注释，文件末尾报 `Unclosed comment`（205:1）→ 所有引用 `VoiceModelStore` 的文件报 Unresolved reference。修复：注释改为文字描述（不再出现 `/*` 序列）。
  2. `service/VoiceMonitorService.kt` 的 `enum class VoiceState` 原本声明在 `companion object` 内；Kotlin 不允许用 `类名.VoiceState` 访问伴生对象里的嵌套类 → `MainActivity` 中 `VoiceMonitorService.VoiceState.XXX` 报 Unresolved reference。修复：把 `VoiceState` 移到 `VoiceMonitorService` 类体直接嵌套（companion 内引用不变，`MainActivity` 无需改动）。
  3. `VoiceMonitorService.kt` `resultDataOf()` 旧版分支 `val raw = intent.getParcelableExtra(EXTRA_RESULT_DATA)`：compileSdk 34 下该 Java 泛型方法无法推断 `T`（Not enough information to infer type variable T）。修复：显式类型 `val raw: Intent? = ...`。
- 修复后构建（run 51489721213，success）：`testDebugUnitTest` 通过（CoreLogicTest 38 个用例真跑）、`assembleDebug` 成功；产物 `HongBaoTixing-v1.1.apk` 发布到 GitHub Release v1.1。
- 签名一致性加固：最初几次构建各自生成了不同的 debug 签名证书，会导致后续版本无法覆盖安装。已在 `.github/workflows/build-apk.yml` 中修正：keystore 缺失时用 `keytool` 生成固定 keystore（`~/.android/debug.keystore`，alias `androiddebugkey`）并缓存；构建后用 `apksigner` 以该 keystore 重签并 `verify --print-certs` 校验。run 51491973096 实测缓存命中（`Cache restored from key: android-debug-keystore-v2`），keytool 指纹与 APK 签名证书 SHA-256 一致：`ff946a046a3f2c116ca771ab34c0e664ae85eeb0786d8aa78991d572e525745d`（v2 + v3 签名通过，v1 未启用）。
- 产物校验示例（run 51491973096）：`HongBaoTixing-v1.1.apk` 70,242,259 字节，sha256 `81422b99546da8380528ecc00545ae026f1504803ecbc96dd50c4ca20408bc93`。之后重新构建时 APK 字节/sha256 可能变化（以 Release 资产摘要为准），但签名证书固定不变。
- APK 校验：917 个条目；`assets/model-cn/` 14 个文件、解压合计 68,292,271 字节；`lib/arm64-v8a`、`lib/armeabi-v7a` 均含 `libvosk.so` + `libjnidispatch.so`；APK Signature Scheme v2 签名块存在（debug 签名）。
- 3 处修复后重跑静态脚本计数不变：verify_voice_static 118/118、verify_voice_matcher 106/106、verify_static_v11 51/2/0、verify_core_vectors 156/156、verify_core_test_parity 80/80。
- 结论：真编译与 JVM 单测已由「未验证」转为「已验证（云端）」；真机运行项（录音/识别、内录是否被禁、Android 14 投影 token、停止后 dumpsys 无残留）仍需真机确认（见 §7）。
