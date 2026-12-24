# 02 系统架构与任务分解：红包提醒 RedPacketAlarm

> 版本 v1.0 ｜ 架构师：高见远 ｜ 输入 `docs/01-PRD.md` ｜ 工程落盘 `C:/Users/23074/Desktop/抢红包/AndroidApp/`
> 范围：P0 全量（R-01~R-09）+ P1 全量（R-10~R-13）；P2（R-14/R-15/R-16）不做，仅预留扩展点。`RECEIVE_BOOT_COMPLETED` 不声明。

## 1. 架构总览

三层，依赖严格单向（UI → 适配 → 领域）。`core/` 为零 Android 依赖的纯 Kotlin，可被 Python 向量等价验证。

```mermaid
flowchart TD
  subgraph UIL["UI 层 ui/"]
    MA[MainActivity] --- KW[KeywordsActivity] --- ADV[AdvancedActivity] --- AB[AboutActivity]
    MA --> HAD[HitAdapter]; KW --> KAD[KeywordAdapter]
  end
  subgraph ADL["Android 适配层"]
    SVC[RedPacketListenerService] --> AN[AlarmNotifier]; AN --> SP[SoundPlayer]
    SVC --> CR[ConfigRepository]; SVC --> HR[HitLogRepository]; AN --> CR
    MA --> CR; MA --> HR; MA --> PH[PermissionHelper]; ADV --> CR; KW --> CR
  end
  subgraph COREL["领域纯逻辑层 core/（禁止 import android.*）"]
    KE[KeywordEngine] --- CT[CooldownTracker] --- QH[QuietHours] --- AP[AlarmPolicy] --- MD[Models]
  end
  SYS[系统通知 StatusBarNotification] --> SVC
  SVC --> KE; SVC --> CT; SVC --> AP; CR --> MD; AP --> MD; KE --> MD
```

### 1.1 关键实现决策（对应 8 个难点）

| # | 难点 | 决策 |
|---|---|---|
| 1 | 通知采集 | 见 1.2 伪代码：过滤自身包名 → 来源白名单 → FLAG 过滤 → 文本提取 → 匹配 → 去重 → 冷却 → 落库 → 提醒 |
| 2 | 服务状态共享 | 同进程：`RedPacketListenerService.companion @Volatile var connected`；授权态由 `NotificationManagerCompat.getEnabledListenerPackages(ctx)` 实时判定（不缓存）。状态卡三态见 1.3 |
| 3 | 权限 | Manifest 仅 `VIBRATE` + `POST_NOTIFICATIONS`（+ service 上的 `BIND_NOTIFICATION_LISTENER_SERVICE`）。**不声明 INTERNET / RECEIVE_BOOT_COMPLETED**。13+ 运行时申请 `POST_NOTIFICATIONS` |
| 4 | 渠道 vs 声音 | **渠道只负责视觉**：`CHANNEL_ID="redpacket_alarm"`，`IMPORTANCE_HIGH`，`setSound(null,null)`、`enableVibration(false)`（渠道属性建后不可改，故不在渠道上表达开关）。声音由 `SoundPlayer` 用 `RingtoneManager.getRingtone()` 主动播放（可换 URI、可即时开关），震动由 `Vibrator`/`VibratorManager` 主动执行。两者走单线程 Executor，不阻塞回调 |
| 5 | 冷却 key | `"$sourcePackage|${primaryKeyword}"`（primary = 最长命中词，最具体）。**不含 notification key/tag**：R-06 口径即"来源+关键词"，同来源同词本就应合并为一次；另加一层内容摘要去重（窗口 = cooldownMs）防 OEM 重复回调 |
| 6 | 记录持久化 | SharedPreferences `redpacket_alarm_prefs` → `hits_json`（JSON 数组，新→旧，上限 50 FIFO），`@Synchronized` 读写；`hits` 只在读改写内做 list 操作 |
| 7 | 静默跨午夜 | `QuietHours.isQuiet(minuteOfDay, startMin, endMin, enabled)`；`start<end` → `[start,end)`；`start>end` → `>=start || <end`（23:00=1380, 08:00=480）；`start==end` 或未启用 → 不静默。静默期照常写记录，`actions=[]` |
| 8 | 测试器 / 关键词管理 | 两页都只调 `KeywordEngine`（测试器 → `matchText`；管理页 → `addKeyword/removeKeyword/toggleKeyword`），结果写回 `ConfigRepository.saveKeywords()` 即生效；服务每条通知都 `load()`，无缓存失效问题 |

### 1.2 通知处理主链路（`RedPacketListenerService.handle(sbn)` 骨架）

```kotlin
val pkg = sbn.packageName
if (pkg == Sources.SELF) return                                  // 过滤自己发出的通知
val cfg = repo.load()                                           // 命中来源白名单
if (!Sources.isMonitored(pkg)) return
val n = sbn.notification
if (n.flags and Notification.FLAG_ONGOING_EVENT != 0) return     // 常驻/前台服务通知
if (n.flags and Notification.FLAG_GROUP_SUMMARY != 0) return     // 群组摘要，避免重复
repo.touchLastNotification(pkg)                                  // 首页"最近收到通知"
if (!cfg.masterEnabled) return                                   // 总开关：不响不记（R-08）
val (title, text) = extractText(n)                               // 见下
val m = KeywordEngine.match(cfg.keywords, title, text)
if (!m.hit) return
val cd = cfg.cooldownSeconds * 1000L
if (CooldownTracker.isDuplicateContent(pkg, "$title|$text", cd)) return
if (!CooldownTracker.evaluate("$pkg|${m.primaryKeyword}", cd)) return
```
`extractText`：`EXTRA_TITLE` + 依次取 `EXTRA_TEXT` → `EXTRA_BIG_TEXT` → `EXTRA_SUB_TEXT` → `EXTRA_TEXT_LINES`（首个非空即用），全部 `?.toString()`。

### 1.3 首页状态卡判定

| 通知使用权 | `connected` | 状态卡 | 按钮 |
|---|---|---|---|
| 未授权 | 任意 | 红 · 未授权 | 「去开启权限」→ `ACTION_NOTIFICATION_LISTENER_SETTINGS` |
| 已授权 | true | 绿 · 运行中 | 无 |
| 已授权 | false | 黄 · 未运行 | 「重新开启监听」→ 同上；`onResume` 后 `postDelayed(1000)` 复检一次（消除刚启动的进程绑定竞态）；文案提示「关闭电池优化/允许自启动」 |

## 2. 技术选型与版本矩阵

| 组件 | 版本 | 理由 |
|---|---|---|
| AGP | 8.5.2 | Android Studio Koala(2024.1)+ 默认；Java 17 |
| Gradle Wrapper | 8.7 | AGP 8.5 要求 ≥ 8.7 |
| Kotlin | 1.9.24 | 与 AGP 8.5.2 官方相容，非 K2 |
| JDK / jvmTarget | 17 | AGP 8.x 硬要求 |
| compileSdk / targetSdk | 34 / 34 | 与 appcompat 1.7.0、material 1.12.0 对齐；不上 35 免"未测试"告警 |
| minSdk | 26 | `NotificationChannel` 起支持，无兼容分支 |
| core-ktx | 1.13.1 | 需 compileSdk 34 |
| appcompat | 1.7.0 | AppCompatActivity + `ActivityResultLauncher` |
| material | 1.12.0 | `Theme.Material3.DayNight.NoActionBar`、MaterialSwitch/MaterialCardView/Snackbar |
| recyclerview | 1.3.2 | 记录/关键词列表 |
| junit | 4.13.2（仅 testImplementation，可选） | core 纯逻辑单测，有 JDK 时跑 |

无任何第三方库（无 Room/Hilt/Gson/协程/Compose），JSON 用系统自带 `org.json`；视图用传统 XML + `findViewById`（不开 ViewBinding，减少构建耦合）。深色模式由 `Theme.Material3.DayNight.NoActionBar` 自动适配。

**需生成的 Gradle 文件**：`settings.gradle.kts`（`pluginManagement{google();mavenCentral();gradlePluginPortal()}` + `dependencyResolutionManagement` + `include(":app")`）、根 `build.gradle.kts`（两个 plugin `apply false`）、`app/build.gradle.kts`（`namespace="com.redpacket.alarm"`，`compileOptions` 1.8→17、`kotlinOptions.jvmTarget="17"`、`isMinifyEnabled=false`）、`gradle.properties`（`android.useAndroidX=true`、`kotlin.code.style=official`、`org.gradle.jvmargs=-Xmx2048m -Dfile.encoding=UTF-8`）、`gradle/wrapper/gradle-wrapper.properties`（`distributionUrl=https\://services.gradle.org/distributions/gradle-8.7-bin.zip`）。**`gradle/wrapper/gradle-wrapper.jar` 是二进制无法手写**：用 Android Studio 打开该工程时自动补齐（或从一个已有工程复制，或本机 `gradle wrapper --gradle-version 8.7`）。

### 2.1 工程目录树（`AndroidApp/`）

```
settings.gradle.kts | build.gradle.kts | gradle.properties | gradle/wrapper/gradle-wrapper.properties
app/build.gradle.kts | app/proguard-rules.pro
app/src/main/AndroidManifest.xml
app/src/main/java/com/redpacket/alarm/
├─ core/Models.kt · KeywordEngine.kt · CooldownTracker.kt · QuietHours.kt · AlarmPolicy.kt
├─ data/Prefs.kt · ConfigRepository.kt · HitLogRepository.kt
├─ alarm/AlarmNotifier.kt · SoundPlayer.kt
├─ service/RedPacketListenerService.kt
├─ ui/MainActivity.kt · KeywordsActivity.kt · AdvancedActivity.kt · AboutActivity.kt
│    · HitAdapter.kt · KeywordAdapter.kt · PermissionHelper.kt
└─ util/L.kt
app/src/test/java/com/redpacket/alarm/core/CoreLogicTest.kt（可选）
app/src/main/res/
├─ layout/activity_main.xml · activity_keywords.xml · activity_advanced.xml · activity_about.xml
│    · item_hit.xml · item_keyword.xml
├─ values/strings.xml · colors.xml · themes.xml
├─ drawable/ic_launcher_foreground.xml（Vector） · ic_stat_alarm.xml（通知小图标，白色单色 Vector）
└─ mipmap-anydpi-v26/ic_launcher.xml · ic_launcher_round.xml（Adaptive Icon，`<background @color/ic_launcher_bg>` + `<foreground @drawable/ic_launcher_foreground>`）
```
**图标方案不依赖 png**：minSdk 26 ⇒ 只要 `mipmap-anydpi-v26` 的 Adaptive Icon（纯 XML + Vector 前景）即可覆盖全部机型，无需各密度 png；通知小图标用 `ic_stat_alarm.xml` 单色 Vector。Manifest 设 `android:allowBackup="false"`（本地纯配置，不参与云备份，故无需 backup_rules）。

## 3. 文件清单与关键签名

| 路径（`app/src/main/java/com/redpacket/alarm/` 起） | 作用 | 关键类 / 方法签名 |
|---|---|---|
| `core/Models.kt` | 数据结构与来源常量 | `data class Keyword(text,enabled)`；`data class HitRecord(id,time,sourcePackage,title,text,keyword,actions)`；`data class MatchResult(hit,matched,primaryKeyword)`；`data class ActionPlan(sound,vibrate,headsUp,reason)`；`data class AppConfig(...)`；`object Sources { PKG_LIVE/PKG_TAOBAO/SELF; fun displayName(pkg):String; fun isMonitored(pkg):Boolean }` |
| `core/KeywordEngine.kt` | 规范化/匹配/增删校验 | `defaultKeywords(): List<Keyword>`；`normalize(s:String?):String`；`validateAdd(list,input):AddError?`（BLANK/TOO_LONG/DUPLICATE）；`addKeyword(list,input):List<Keyword>`；`removeKeyword(list,text)`；`toggleKeyword(list,text,on)`；`match(keywords,title,text):MatchResult`；`matchText(keywords,input):MatchResult` |
| `core/CooldownTracker.kt` | 冷却 + 内容去重 | `class CooldownTracker(clock:()->Long)`；`key(pkg,keyword)`；`evaluate(key,cooldownMs):Boolean`（判定+落时间，一次调用）；`isDuplicateContent(pkg,digest,windowMs):Boolean`；`reset()` |
| `core/QuietHours.kt` | 静默时段 | `isQuiet(minuteOfDay,startMin,endMin,enabled):Boolean`；`minuteOfDay(h,m):Int`；`formatMinute(m):String` |
| `core/AlarmPolicy.kt` | 动作裁决 | `decide(config,sourceEnabled,minuteOfDay):ActionPlan`（master_off/source_off/quiet_hours/ok） |
| `data/Prefs.kt` | 存储 key 常量 | `internal object PKeys { FILE, CONFIG, KEYWORDS, HITS, TODAY_DATE, TODAY_COUNT, LAST_NOTIFY_AT, LAST_NOTIFY_PKG }` |
| `data/ConfigRepository.kt` | 配置读写（单例） | `get(ctx)`；`load():AppConfig`（@Volatile 缓存）；`save(cfg)`；`saveKeywords(list)`；`touchLastNotification(pkg)`；`lastNotificationAt():Long` |
| `data/HitLogRepository.kt` | 记录 FIFO 50 | `get(ctx)`；`list():List<HitRecord>`；`@Synchronized append(r)`（头插+截断 50）；`clear()`；`incrementTodayCount():Int`（按 `TODAY_DATE` 跨天清零） |
| `alarm/AlarmNotifier.kt` | 渠道/通知/声音调度 | `ensureChannel()`（幂等）；`notifyHit(record,plan,cfg)`；`cancelAll()`；`private buildIntent(record):PendingIntent`（P1 跳 `getLaunchIntentForPackage`，失败回退本 App） |
| `alarm/SoundPlayer.kt` | 铃声播放 | `play(ctx, uriStr:String?)`（null→`RingtoneManager.getDefaultUri(TYPE_NOTIFICATION)`，`AudioAttributes USAGE_NOTIFICATION_EVENT`，失败回退 `MediaPlayer`）；`stop()` |
| `service/RedPacketListenerService.kt` | 监听服务 | `companion { @Volatile var connected; val cooldown = CooldownTracker() }`；`onListenerConnected/onListenerDisconnected/onNotificationPosted(sbn)/handle(sbn)/extractText(n)` |
| `ui/MainActivity.kt` | 首页 | `refreshUi()`、`applyStatusCard()`、`onSwitchChanged()`、`clearHits()`、`renderHits()`、`onResume/onCreate` |
| `ui/KeywordsActivity.kt` | 关键词管理 | `renderList()`、`onAdd()`、`onRestoreDefaults()`（二次确认）、`deleteWithUndo()`（Snackbar 撤销） |
| `ui/AdvancedActivity.kt` | 高级设置 + 测试器 | `bindCooldown()`（5–120 clamp）、`bindQuiet()`（`TimePickerDialog`）、`pickRingtone()`（`RingtoneManager.ACTION_RINGTONE_PICKER` + `registerForActivityResult`）、`runTester(text)`（Spannable 高亮命中） |
| `ui/AboutActivity.kt` | 关于/隐私 | 静态文案 + 权限清单 + 跳应用详情页引导 |
| `ui/HitAdapter.kt` / `ui/KeywordAdapter.kt` | 列表适配 | `class HitAdapter(list, onItemClick)`；`class KeywordAdapter(list, onToggle, onDelete)` |
| `ui/PermissionHelper.kt` | 权限桥 | `hasNotificationAccess(ctx)`；`openNotificationListenerSettings(activity)`；`hasPostNotifications(ctx)`；`openAppDetailSettings(ctx)` |
| `util/L.kt` | 日志/兜底 | `d(tag,msg)`、`e(tag,msg,t:Throwable?)`（内部 try/catch，TAG 前缀 `RedPacketAlarm-`） |

`res/` 全部用户可见文案进 `strings.xml`；`MainActivity` id 约定：`tvAccessState / tvServiceState / tvLastNotify / tvTodayCount / btnOpenAccess / swMaster / swSound / swVibrate / swHeadsUp / swSrcLive / swSrcTaobao / tvKeywordSummary / btnManageKeywords / btnAdvanced / rvHits / btnClearHits / tvEmptyHits`。

## 4. 类图

```mermaid
classDiagram
  class Keyword { +String text; +Boolean enabled }
  class MatchResult { +Boolean hit; +List~String~ matched; +String primaryKeyword }
  class HitRecord { +String id; +Long time; +String sourcePackage; +String title; +String text; +String keyword; +List~String~ actions }
  class ActionPlan { +Boolean sound; +Boolean vibrate; +Boolean headsUp; +String reason }
  class AppConfig { +Boolean masterEnabled; +Boolean soundEnabled; +Boolean vibrateEnabled; +Boolean headsUpEnabled; +Boolean sourceLive; +Boolean sourceTaobao; +Int cooldownSeconds; +Boolean quietEnabled; +Int quietStart; +Int quietEnd; +String soundUri; +List~Keyword~ keywords }
  class KeywordEngine { <<object>> +defaultKeywords() List~Keyword~; +normalize(String) String; +validateAdd(List~Keyword~, String) AddError; +addKeyword(List~Keyword~, String) List~Keyword~; +removeKeyword(List~Keyword~, String) List~Keyword~; +toggleKeyword(List~Keyword~, String, Boolean) List~Keyword~; +match(List~Keyword~, String, String) MatchResult }
  class CooldownTracker { -Map~String,Long~ lastFired; +key(String, String) String; +evaluate(String, Long) Boolean; +isDuplicateContent(String, String, Long) Boolean; +reset() }
  class QuietHours { <<object>> +isQuiet(Int, Int, Int, Boolean) Boolean; +minuteOfDay(Int, Int) Int; +formatMinute(Int) String }
  class AlarmPolicy { <<object>> +decide(AppConfig, Boolean, Int) ActionPlan }
  class ConfigRepository { -AppConfig cache; +get(Context) ConfigRepository; +load() AppConfig; +save(AppConfig); +saveKeywords(List~Keyword~); +lastNotificationAt() Long }
  class HitLogRepository { +get(Context) HitLogRepository; +list() List~HitRecord~; +append(HitRecord); +clear(); +incrementTodayCount() Int }
  class AlarmNotifier { +ensureChannel(); +notifyHit(HitRecord, ActionPlan, AppConfig); +cancelAll() }
  class SoundPlayer { +play(Context, String); +stop() }
  class RedPacketListenerService { +Boolean connected; +onListenerConnected(); +onListenerDisconnected(); +onNotificationPosted(StatusBarNotification) }
  class PermissionHelper { <<object>> +hasNotificationAccess(Context) Boolean; +openNotificationListenerSettings(Activity); +hasPostNotifications(Context) Boolean }
  class MainActivity { +refreshUi(); +applyStatusCard() }
  class KeywordsActivity { +renderList(); +onAdd() }
  class AdvancedActivity { +runTester(String) }
  class AboutActivity
  class HitAdapter
  class KeywordAdapter

  AppConfig --> Keyword : contains
  MatchResult --> Keyword
  HitRecord ..> ActionPlan
  KeywordEngine ..> MatchResult
  AlarmPolicy ..> AppConfig
  AlarmPolicy ..> ActionPlan
  AlarmPolicy ..> QuietHours
  ConfigRepository ..> AppConfig
  HitLogRepository ..> HitRecord
  RedPacketListenerService --> ConfigRepository
  RedPacketListenerService --> KeywordEngine
  RedPacketListenerService --> CooldownTracker
  RedPacketListenerService --> AlarmPolicy
  RedPacketListenerService --> HitLogRepository
  RedPacketListenerService --> AlarmNotifier
  AlarmNotifier --> SoundPlayer
  AlarmNotifier --> ConfigRepository
  MainActivity --> ConfigRepository
  MainActivity --> HitLogRepository
  MainActivity --> PermissionHelper
  MainActivity --> HitAdapter
  KeywordsActivity --> KeywordEngine
  KeywordsActivity --> ConfigRepository
  KeywordsActivity --> KeywordAdapter
  AdvancedActivity --> KeywordEngine
  AdvancedActivity --> ConfigRepository
```

## 5. 关键时序

**① 通知到达 → 过滤 → 匹配 → 冷却 → 记录 → 提醒**

```mermaid
sequenceDiagram
  participant SYS as 系统
  participant S as ListenerService
  participant CR as ConfigRepository
  participant KE as KeywordEngine
  participant CT as CooldownTracker
  participant AP as AlarmPolicy
  participant HR as HitLogRepository
  participant AN as AlarmNotifier
  participant SP as SoundPlayer
  SYS->>S: onNotificationPosted(sbn)
  S->>S: pkg / 自身过滤 / 白名单 / ONGOING / GROUP_SUMMARY
  S->>CR: load()
  CR-->>S: AppConfig
  S->>CR: touchLastNotification(pkg)
  S->>KE: match(keywords, title, text)
  KE-->>S: MatchResult(hit, matched, primary)
  S->>CT: isDuplicateContent(pkg, digest, cooldownMs)
  CT-->>S: false
  S->>CT: evaluate("pkg|primary", cooldownMs)
  CT-->>S: true
  S->>AP: decide(cfg, sourceEnabled, minuteOfDay)
  AP->>AP: QuietHours.isQuiet(...)
  AP-->>S: ActionPlan
  S->>HR: append(record) / incrementTodayCount()
  S->>AN: notifyHit(record, plan, cfg)
  AN->>AN: ensureChannel()
  AN->>SP: play(soundUri)  (plan.sound)
  AN->>AN: vibrate() (plan.vibrate) / notify(TAG, pkg.hashCode()) (plan.headsUp)
```

**② 首页权限与服务状态刷新**

```mermaid
sequenceDiagram
  participant U as 用户
  participant MA as MainActivity
  participant PH as PermissionHelper
  participant SET as 系统设置页
  participant RS as ListenerService
  participant CR as ConfigRepository
  participant HR as HitLogRepository
  U->>MA: 打开 App / onResume
  MA->>PH: hasNotificationAccess(ctx)
  PH-->>MA: getEnabledListenerPackages().contains(pkg)
  MA->>RS: connected
  MA->>CR: load()
  MA->>HR: list() + todayCount
  MA->>MA: applyStatusCard() 红/黄/绿
  U->>MA: 点「去开启权限」
  MA->>PH: openNotificationListenerSettings(this)
  PH->>SET: startActivity(ACTION_NOTIFICATION_LISTENER_SETTINGS)
  SET-->>RS: 绑定服务 → onListenerConnected() → connected=true
  U->>MA: 返回触发 onResume
  MA->>MA: postDelayed(1000) 复检 → 绿
```

## 6. 配置 Schema（SharedPreferences `redpacket_alarm_prefs`，MODE_PRIVATE）

| key | 类型/结构 | 默认值 |
|---|---|---|
| `config_json` | JSON 对象（见下） | 缺省对象，全部字段用 `optXxx(name, default)` 读；整体 try/catch，解析失败返回默认 |
| `keywords_json` | `[{"text":"红包","enabled":true},...]` | 10 个默认词（红包/开抢/抢红包/预约/红包雨/口令红包/倒计时/到账/开奖/福袋） |
| `hits_json` | `[HitRecord...]`，新→旧，≤ 50 | `[]` |
| `today_date` | `yyyy-MM-dd` | 空（首次写时初始化） |
| `today_count` | Int | `0`（`today_date` 变化即清零） |
| `last_notify_at` | Long epochMs | `0` |
| `last_notify_pkg` | String | `""` |

`config_json`：`{"version":1,"masterEnabled":true,"sound":true,"vibrate":true,"headsUp":true,"srcLive":true,"srcTaobao":true,"cooldownSec":15,"quietEnabled":false,"quietStart":1380,"quietEnd":480,"soundUri":null}`（`soundUri=null` 即系统默认通知音；静默默认关闭，23:00–08:00 为预置值可一键开启）。

## 7. 任务列表（按实现顺序，工程内并行度已在"依赖"列）

| 编号 | 任务 | 涉及文件 | 依赖 | 验收点 |
|---|---|---|---|---|
| T01 | 项目基础设施：Gradle 配置 + Manifest + 全部资源 | `settings.gradle.kts`、根 `build.gradle.kts`、`gradle.properties`、`gradle/wrapper/gradle-wrapper.properties`、`app/build.gradle.kts`、`proguard-rules.pro`、`AndroidManifest.xml`、`res/values/{strings,colors,themes}.xml`、`res/drawable/{ic_launcher_foreground,ic_stat_alarm}.xml`、`res/mipmap-anydpi-v26/{ic_launcher,ic_launcher_round}.xml`、6 个 layout（可先占位空壳） | — | Studio 能 Sync；Manifest 无 INTERNET/RECEIVE_BOOT_COMPLETED；service 带 `BIND_NOTIFICATION_LISTENER_SERVICE` + `exported="true"`；全资源无 png；`strings.xml` 含全部中文文案 |
| T02 | 领域纯逻辑层 | `core/Models.kt`、`core/KeywordEngine.kt`、`core/CooldownTracker.kt`、`core/QuietHours.kt`、`core/AlarmPolicy.kt`（可选 `app/src/test/.../CoreLogicTest.kt`） | T01 | `grep -r "import android" core/` 为空；match 忽略大小写与首尾空格、primary=最长命中词；23:00–08:00 跨午夜判定正确；冷却一次 `evaluate` 内完成"判定+记账" |
| T03 | 数据层 | `data/Prefs.kt`、`data/ConfigRepository.kt`、`data/HitLogRepository.kt`、`util/L.kt` | T01,T02 | 空 prefs 首次 `load()` 返回完整默认值；`append` 超 50 条淘汰最旧且不抛异常；跨天 `todayCount` 归零；JSON 损坏时不崩 |
| T04 | 服务层与提醒执行 | `service/RedPacketListenerService.kt`、`alarm/AlarmNotifier.kt`、`alarm/SoundPlayer.kt`、`ui/PermissionHelper.kt` | T02,T03 | 渠道 `IMPORTANCE_HIGH` 且 `sound=null`；三开关各自独立生效；`onNotificationPosted` 全程 try/catch；静默期 `actions=[]` 仍写记录；点击通知能按包名跳转，失败回退本 App |
| T05 | 全部 UI | `ui/MainActivity.kt`、`ui/KeywordsActivity.kt`、`ui/AdvancedActivity.kt`、`ui/AboutActivity.kt`、`ui/HitAdapter.kt`、`ui/KeywordAdapter.kt` + 6 个 layout 实体化 | T03,T04 | 首页状态卡三态正确、开关改动即刻持久化（无保存按钮）、列表空态文案、清空有二次确认；关键词页空白/重复不可添加、恢复默认有二次确认、删除可撤销；高级页冷却 5–120 clamp、铃声选择落地、测试器高亮命中词；深色模式正常 |

回传/依赖图：

```mermaid
graph LR
  T01 --> T02 --> T03 --> T04 --> T05
  T02 --> T04
```

## 8. 共享约定

- 包名 `com.redpacket.alarm`，应用名 `红包提醒`；子包固定 `core/data/alarm/service/ui/util`，不新建第 7 个包。
- `core/` **禁止** `import android.*`（可用 `java.util.Locale`、`System.currentTimeMillis`）；QA 的 Python 向量以 `core/` 语义为准。
- 资源命名：`strings.xml` 用前缀 `main_/kw_/adv_/about_/notif_/toast_`；颜色除 `ic_launcher_bg` 外只引用主题属性（`?attr/colorError` 等），禁止在布局写死 `#FFF` 背景（保证深色模式）；id 用类型前缀 camelCase（`tvStatus`/`swMaster`/`rvHits`/`btnClearHits`）。
- 文件/类命名：一文件一主类，文件名 = 类名；纯函数工具用 `object`，有状态用 `class`。
- 异常兜底：`onNotificationPosted`、每个 Activity 生命周期回调、JSON 解析、`Ringtone`/`Vibrator`/`PendingIntent` 创建全部 try/catch，`L.e(TAG, msg, t)` 记录后吞掉，**任何路径不得崩溃**。
- 日志：`L.d/L.e` 自带 `RedPacketAlarm-` 前缀 + 类 tag（`Listener`/`Notifier`/`Repo`/`Main`）；release 不做混淆、保留日志（便于用户自查）。
- 时间：一律 epoch millis（Long）；静默时段用 minute-of-day（Int）；不做时区/本地化处理。
- 网络：全工程 0 个网络 API；不引入任何第三方依赖；`org.json` 为系统内置。

## 9. 待明确事项与风险

1. **渠道静默 + Heads-up 的 OEM 差异**：`IMPORTANCE_HIGH` 但 `setSound(null)`、`enableVibration(false)` 的渠道在少数 ROM 上可能只更新状态栏不弹横幅。兜底：若实测不弹，把渠道改为 `enableVibration(true)` 且代码不再调 `Vibrator`（震动交回渠道），声音仍由 `SoundPlayer` 主动播放。
2. **厂商后台管控**：小米/华为/OPPO 会杀进程导致监听被解绑 → 首页黄态 + 文案引导（关闭电池优化 / 允许自启动），不申请任何特殊权限、不做前台服务。
3. **通知文案假设未真机验证**：若点淘/淘宝实际只推 `EXTRA_TITLE` 或走营销渠道静默推送，需靠用户自定义关键词 + 测试器兜底；`extractText` 已按多字段降级取文本。
4. **`gradle-wrapper.jar` 无法手写**：必须由 Android Studio 打开工程时补齐（或复制已有工程的 wrapper jar），否则 `./gradlew` 不可用；这是用户首次编译的前置步骤，需在 README/交付说明里写清。
5. **Android 13+ 未授权 `POST_NOTIFICATIONS`**：提醒通知会静默丢弃（声音/震动仍可响）→ 首次进首页即引导申请，并在状态卡下方提示。

---

# v1.1 增量设计：直播语音提醒（Voice Reminder）

> 追加于 v1.0 之后，**不改上文任何条款**；PRD 依据 `docs/01-PRD.md` v1.1（V-01~V-10）。`versionCode=2`、`versionName="1.1"`。
> 一句话：新增第二条**用户手动开启**的提醒触发源。前台服务用 Vosk 中文小模型**离线**听本机正在播放的直播声，命中**同一份**关键词列表后走**同一条**提醒链路（Cooldown → AlarmPolicy → HitLogRepository → AlarmNotifier）。不存音频、不存识别原文、不申请 `INTERNET`；通知监听逻辑（`RedPacketListenerService`）**一行不改**。

## 10. 变更总览（文件清单）

| 路径（`AndroidApp/` 起） | 动作 | 职责 | 关键签名 / 要点 |
|---|---|---|---|
| `app/build.gradle.kts` | 修改 | 依赖 / 版本 / ABI | `versionCode=2`、`versionName="1.1"`；`defaultConfig` 内 `ndk { abiFilters.addAll(listOf("arm64-v8a","armeabi-v7a")) }`；新增 `implementation("com.alphacephei:vosk-android:0.3.75@aar")`、`implementation("net.java.dev.jna:jna:5.18.1@aar")`。**不加其他依赖** |
| `app/src/main/AndroidManifest.xml` | 修改 | 权限 + 服务声明 | 新增 `RECORD_AUDIO`、`FOREGROUND_SERVICE`、`FOREGROUND_SERVICE_MICROPHONE`、`FOREGROUND_SERVICE_MEDIA_PROJECTION`；新增 `<service android:name=".service.VoiceMonitorService" android:exported="false" android:foregroundServiceType="mediaProjection\|microphone" />`；更新顶部权限注释。**仍禁止** `INTERNET`/`ACCESS_NETWORK_STATE`/`RECEIVE_BOOT_COMPLETED`/`BIND_ACCESSIBILITY_SERVICE`/`SYSTEM_ALERT_WINDOW`/`WRITE_EXTERNAL_STORAGE`；4 个 Activity 与 `RedPacketListenerService` 保持不变 |
| `app/src/main/assets/model-cn/**`（14 文件 / 66MB） | **不改** | Vosk 中文小模型 `vosk-model-small-cn-0.22` | 结构 `am/ conf/ graph/ ivector/ README`；**无 uuid 文件** ⇒ 禁用 `StorageService` 与任何依赖 uuid/外部存储的 API，只能 `Model(解压后的绝对路径)` |
| `core/Models.kt` | 修改 | 常量 / 数据 | `Sources.PKG_VOICE="voice"`；`displayName("voice")="直播语音"`；`isMonitored` **保持不变**（防通知监听误接语音记录）；`object VoiceSources { INTERNAL="internal"; MIC="mic"; normalize(String?):String }`；`AppConfig.voiceSource: String = VoiceSources.INTERNAL`（**不加** `voiceEnabled`） |
| `core/VoiceTranscriptMatcher.kt` | 新增（纯 Kotlin） | ASR 文本压缩 + 关键词匹配 | `compact(String?):String`；`match(String?, List<Keyword>):MatchResult` |
| `data/Prefs.kt` | 修改 | 存储 key | `const val VOICE_GUIDE_DONE: String = "voice_guide_done"` |
| `data/ConfigRepository.kt` | 修改 | 配置增量 | 新增 `KEY_VOICE_SOURCE="voiceSource"`：读侧 `VoiceSources.normalize(o.optString(KEY_VOICE_SOURCE, VoiceSources.INTERNAL))`、写侧 `normalize(cfg.voiceSource)`、`normalizeConfig` 兜底；新增 `isVoiceGuideDone():Boolean`、`@Synchronized markVoiceGuideDone()`（均 try/catch） |
| `voice/VoiceModelStore.kt` | 新增（object） | 模型检查 + 一次性解压 | `isBundled(Context):Boolean`、`modelDir(Context):File`（`filesDir/vosk_model`）、`ensureUnpacked(Context):File throws IOException`、完成标记 `.unpacked_v1` |
| `voice/VoiceAudioSource.kt` | 新增（object） | AudioRecord 开 / 关 | `SAMPLE_RATE=16000`、`BLOCK_SIZE=2048`；`openMic():AudioRecord`、`openInternal(MediaProjection):AudioRecord`、`releaseQuietly(AudioRecord?)` |
| `voice/VoskEngine.kt` | 新增 | 模型 / 识别器生命周期 | `data class AsrUpdate(isFinal:Boolean, text:String)`；`load(File)`、`accept(ShortArray, Int):AsrUpdate`、`close()` |
| `service/VoiceMonitorService.kt` | 新增（核心） | 前台服务 + 采集 / 识别 / 命中 | 见 §11.4、§12、§13 |
| `alarm/AlarmNotifier.kt` | 修改 | 语音命中文案 / 跳转 | `postNotification` 增 `PKG_VOICE` 分支（`notif_title_voice` / `notif_voice_body_fmt`）；`buildIntent` 增 `PKG_VOICE → PKG_LIVE`；**不新增渠道**（复用 `redpacket_alarm`） |
| `ui/MainActivity.kt` | 修改 | 首页语音卡 | 字段 + 2 个 launcher + `refreshVoiceCard()`/`onVoiceToggleClick()`/`showVoiceGuideOnce()`（§11.5） |
| `ui/PermissionHelper.kt` | 修改 | 权限桥 | 新增 `hasRecordAudio(Context):Boolean` |
| `res/layout/activity_main.xml` | 修改 | 插卡 | 在「监听来源」卡与「关键词入口」卡之间（§15.1） |
| `res/values/strings.xml` | 修改 | 文案 | 新增 47 个 key（§15.2）+ 改写 4 条 `about_*`/`main_guide_body`（§15.3） |
| `app/src/test/.../core/CoreLogicTest.kt` | 修改 | 单测 | 追加语音匹配 / `VoiceSources` 用例（原 22 个 `@Test` 保持不动） |
| `README.md` | 修改 | 用户文档（V-10） | 模型位置与校验、重建方式、两种来源适用场景、FAQ、隐私口径 |
| `docs/voice-sequence.mermaid`（可选） | 新增 | 时序图外置 | 同 §12 |

**新增包**：`com.redpacket.alarm.voice`（仅放 Vosk/音频适配；`core/` 仍零 Android 依赖）。

## 11. 类图与核心签名（增量）

### 11.1 类图（v1.1 增量部分）

```mermaid
classDiagram
  class VoiceTranscriptMatcher { <<object>> +compact(String) String; +match(String, List~Keyword~) MatchResult }
  class VoiceSources { <<object>> +INTERNAL; +MIC; +normalize(String) String }
  class VoiceModelStore { <<object>> +isBundled(Context) Boolean; +modelDir(Context) File; +ensureUnpacked(Context) File }
  class VoiceAudioSource { <<object>> +openMic() AudioRecord; +openInternal(MediaProjection) AudioRecord; +releaseQuietly(AudioRecord) }
  class VoskEngine { -Model model; -Recognizer recognizer; +load(File); +accept(ShortArray, Int) AsrUpdate; +close() }
  class AsrUpdate { +Boolean isFinal; +String text }
  class VoiceMonitorService { <<Service>> +state; +activeSource; +lastError; +silentHint; +isActive() Boolean; +startMic(); +startInternal(); +stop(); -onStartCommand(); -runPipeline(); -captureLoop(); -handleHypothesis(); -requestStop(); -cleanupResources() }
  class AlarmNotifier { +postNotification(HitRecord); +buildIntent(HitRecord) PendingIntent }
  class AppConfig { +String voiceSource }
  class ConfigRepository { +isVoiceGuideDone() Boolean; +markVoiceGuideDone() }
  class MainActivity { -rgVoiceSource; -rbVoiceInternal; -rbVoiceMic; -tvVoiceState; -btnVoiceToggle; -tvVoiceTip; -refreshVoiceCard(); -onVoiceToggleClick(); -showVoiceGuideOnce() }
  VoiceMonitorService --> VoskEngine
  VoiceMonitorService --> VoiceModelStore
  VoiceMonitorService --> VoiceAudioSource
  VoiceMonitorService --> VoiceTranscriptMatcher
  VoiceMonitorService --> AlarmPolicy
  VoiceMonitorService --> CooldownTracker
  VoiceMonitorService --> HitLogRepository
  VoiceMonitorService --> AlarmNotifier
  VoiceMonitorService --> ConfigRepository
  VoiceMonitorService --> VoiceSources
  VoskEngine ..> AsrUpdate
  VoiceTranscriptMatcher ..> MatchResult
  VoiceTranscriptMatcher ..> Keyword
  MainActivity --> VoiceMonitorService
  MainActivity --> VoiceModelStore
  MainActivity --> ConfigRepository
  AppConfig --> VoiceSources
```

### 11.2 core / data 增量签名（`core/` 仍禁止 `import android.*`）

| 类 / 成员 | 签名 | 语义要点 |
|---|---|---|
| `Sources.PKG_VOICE` | `const val = "voice"` | 语音命中记录的 `sourcePackage`；`displayName("voice")="直播语音"`；`isMonitored` **不包含** `voice` |
| `VoiceSources` | `INTERNAL="internal"`、`MIC="mic"`；`normalize(s: String?): String = if (s == MIC) MIC else INTERNAL` | null / 未知 / 大小写不符一律落回 `internal`（幂等） |
| `AppConfig.voiceSource` | `val voiceSource: String = VoiceSources.INTERNAL` | 只持久化「上一次选择」；**无** `voiceEnabled`（开始/停止按钮即开关，不持久化运行态） |
| `VoiceTranscriptMatcher.compact` | `fun compact(s: String?): String` | `lowercase(Locale.ROOT)` → 去不可见字符（与 `KeywordEngine.INVISIBLE_CHARS` **同一集合**）→ `Regex("[\\s\\u3000\\u00A0]+").replace(x, "")`（**删除**空白，不是折叠成空格）；null/全空白 → `""` |
| `VoiceTranscriptMatcher.match` | `fun match(transcript: String?, keywords: List<Keyword>): MatchResult` | 压缩 transcript 与每个 `enabled` 关键词；关键词压缩后为空则跳过；命中 = 压缩文本非空且 `contains(压缩关键词)`；`matched` 按关键词列表顺序、按压缩形式去重，展示原文 `kw.text.trim()`；`primaryKeyword` = 命中词中 `kw.text.trim()` 长度最长者、等长取列表靠前者；无命中 → `MatchResult(false, emptyList(), "")` |
| `ConfigRepository` | `KEY_VOICE_SOURCE = "voiceSource"`；`isVoiceGuideDone()` / `markVoiceGuideDone()` | 缺 key → `internal`（兼容 v1.0 配置）；`version` 字段仅信息位，读侧不校验 |

### 11.3 voice 层（Android 适配）

| 类 | 签名 | 要点 |
|---|---|---|
| `VoiceModelStore` | `isBundled(ctx)`：`assets.list("model-cn")` 同时含 `am`/`conf`/`graph`/`ivector`；`modelDir(ctx)=File(ctx.filesDir,"vosk_model")`；`ensureUnpacked(ctx):File` | 标记文件 `modelDir/.unpacked_v1` 存在且目录存在 → 直接返回；否则按 `assets.list(...)` **递归**复制 `assets/model-cn/**`（不硬编码文件清单）；**成功后才写标记**，失败删标记与半成品目录并抛 `IOException`；禁用 `externalFilesDir` / `StorageService`；整个方法 `@Synchronized`（防两个入口并发解包） |
| `VoiceAudioSource` | `openMic()`：`AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, 16000, CHANNEL_IN_MONO, PCM_16BIT, bufferBytes)`，`bufferBytes = max(minBuffer*2, 6400)`；`openInternal(projection)`：`SDK_INT < Q` 先抛 `IOException`，再 `AudioPlaybackCaptureConfiguration.Builder(projection).addMatchingUsage(USAGE_MEDIA).addMatchingUsage(USAGE_GAME).addMatchingUsage(USAGE_UNKNOWN).build()` + `AudioFormat.Builder()` + `AudioRecord.Builder().setAudioPlaybackCaptureConfig(cfg)`；`releaseQuietly(rec)` | state != `STATE_INITIALIZED` → release 后抛 `IOException`；**`STATE_INITIALIZED` 校验后必须 `startRecording()`，并校验 `recordingState == RECORDSTATE_RECORDING`**（未 start 的 AudioRecord 上 `read()` 返回 `ERROR_INVALID_OPERATION` -3，采集循环会立刻失败；不满足则 release 后抛 `IOException`）；**不加** `excludeUid`（自身提示音走 `USAGE_NOTIFICATION_EVENT`，不在匹配 usage 内）；`USAGE_*` / `CHANNEL_IN_MONO` / `PCM_16BIT` 用 `AudioAttributes` / `AudioFormat` 常量 |
| `VoskEngine` | `load(modelDir)`：`LibVosk.setLogLevel(LogLevel.WARNINGS)` → `Model(dir.absolutePath)` → `Recognizer(model, 16000f)`；`accept(samples,len)`：`acceptWaveForm` 为 true → `JSONObject(getResult()).optString("text","")`（`isFinal=true`），否则 `JSONObject(getPartialResult()).optString("partial","")`（`isFinal=false`），解析异常 → 空文本；`close()` | 三方法 `@Synchronized`；`close()` 依次关 recognizer、model（各自 try/catch、置 null、幂等）；**只在 worker 线程使用**；中文输出词间带空格（如「抢 红 包」）⇒ 匹配前必须 `compact` |

### 11.4 `VoiceMonitorService`（核心）

```kotlin
class VoiceMonitorService : Service() {
    companion object {
        enum class VoiceState { IDLE, STARTING, LOADING, LISTENING, ERROR }
        @Volatile var state = VoiceState.IDLE
        @Volatile var activeSource: String = VoiceSources.INTERNAL
        @Volatile var lastError: String = ""
        @Volatile var silentHint: Boolean = false
        fun isActive() = state == STARTING || state == LOADING || state == LISTENING
        const val ACTION_START = "com.redpacket.alarm.action.VOICE_START"
        const val ACTION_STOP = "com.redpacket.alarm.action.VOICE_STOP"
        const val EXTRA_SOURCE = "source"; const val EXTRA_RESULT_CODE = "result_code"; const val EXTRA_RESULT_DATA = "result_data"
        const val FGS_NOTIFY_ID = 3001; const val CHANNEL_ID = "voice_monitor"
        fun startMic(ctx: Context); fun startInternal(ctx: Context, resultCode: Int, data: Intent); fun stop(ctx: Context)
        // 进程级共享（禁止在 onCreate 里 new）：notifierOf(ctx)、val cooldown = CooldownTracker()
    }
    private val worker: ExecutorService = Executors.newSingleThreadExecutor()
    private val engine = VoskEngine()
    @Volatile private var stopRequested = false
    @Volatile private var stoppedByUs = false
    @Volatile private var lastProcessedCompact = ""
    private var record: AudioRecord? = null          // 只在 @Synchronized 方法内读写
    private var projection: MediaProjection? = null
}
```

| 方法 | 线程 | 要点 |
|---|---|---|
| `onStartCommand` | 主 | **不在入口赋值** `stopOwnerStartId`（被暂存进 pending 的 START 还不是会话，入口赋值会让旧 worker 收尾的 `stopSelf(sid)` 命中这个最新 startId 并把 pending 一起停掉 = R-03）；`stopOwnerStartId` 由 4 个「命令有归属」的分支各自更新：`handleStart` 的 `isActive()` 分支（重复 START）、`handleStart` 真实启动（`++sessionSeq` 后）、`handleStopAction(startId)` 首行、pending 真启动/耗尽（`schedulePendingStart` 只暂存不赋值）；`ACTION_START` → `handleStart(intent, startId)`（`stopRequested=false; state=STARTING; activeSource=normalize(extra); lastError=""; silentHint=false; lastProcessedCompact=""` → **先 `startForegroundCompat(source)`** → 内部音频再 `getMediaProjection(resultCode, data)`（null/抛异常 → `fail(voice_err_projection)`）并 `registerCallback(cb, Handler(Looper.getMainLooper()))` → `worker.execute { runPipeline(source) }`）；`ACTION_STOP` → `handleStopAction(startId)`（首行 `stopOwnerStartId = startId`；`requestStop()`，`!workerSubmitted` 时兜底 `cleanupResources() + stopSelf()`）；其他/重启 → `stopSelf()`。返回 `START_NOT_STICKY` |
| `startForegroundCompat` | 主 | 建渠道 `voice_monitor`：`IMPORTANCE_LOW`、`setSound(null,null)`、`enableVibration(false)`、`setShowBadge(false)`、name/desc = `voice_fgs_channel_name/desc`。通知：`R.drawable.ic_stat_alarm`、`voice_fgs_title`、`setContentText(voice_fgs_text_starting)`、`setOngoing(true)`、`setOnlyAlertOnce(true)`、`PRIORITY_LOW`、`CATEGORY_SERVICE`、contentIntent → `MainActivity`（requestCode 3003、`FLAG_IMMUTABLE`）、`addAction(0, voice_fgs_stop, PendingIntent.getService(req 3002, ACTION_STOP, FLAG_UPDATE_CURRENT or FLAG_IMMUTABLE))`。`startForeground(FGS_NOTIFY_ID, n, type)`：内部音频 API 29+ 传 `FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION`；麦克风 API 30+ 传 `FOREGROUND_SERVICE_TYPE_MICROPHONE`，API 29 及 26–28 用 2 参。异常 → `fail(voice_err_fgs)` |
| `runPipeline` | worker | 每步之间检查 `stopRequested`：`!VoiceModelStore.isBundled` → `voice_err_model_missing`；`ensureUnpacked` 失败 → `voice_err_model_unpack`；`engine.load` 失败 → `voice_err_asr_init`；`openInternal/openMic` 失败 → `voice_err_audio_init`。顺序：`state=LOADING` + 更新通知(`voice_fgs_text_loading`) → 解包 → 加载 → 开流 → `state=LISTENING` + 更新通知(`voice_fgs_text_listening_fmt`, 来源标签) → `captureLoop`。`try/finally`：`val sid = stopOwnerStartId`（须在 `workerAlive=false` 之前读）→ `cleanupResources()` → `workerAlive=false; workerSubmitted=false` → `stopSelf(sid)`（`sid` = 「归属命令」的 startId：由 handleStart 真实启动 / 重复 START / handleStopAction / pending 真启动与耗尽各自更新，且 `val sid` 必须在守卫放开前读，保证「START 后用户又点停止」能真停服、「停止后立刻再开始」不会把 pending 一起停掉）`
| `captureLoop` | worker | `buf=ShortArray(2048)`（128ms/块）；`while (!stopRequested) { n = record.read(buf,0,2048); if (n>0) { zeroReads=0; 静音统计; engine.accept(buf,n) → text.isNotBlank() → handleHypothesis(text) } else if (n==0) { zeroReads+=1; if (zeroReads>=25) { if (!stopRequested) fail(voice_err_read); break }; Thread.sleep(10ms) } else { if (!stopRequested) fail(voice_err_read); break } }`；静音统计见下 |
| `handleHypothesis` | worker | `compact = VoiceTranscriptMatcher.compact(text)`；空或 `== lastProcessedCompact` → return（更新 `lastProcessedCompact`）；`cfg = repo.load()`；`!cfg.masterEnabled` → return（**不记录不提醒**）；`m = VoiceTranscriptMatcher.match(text, cfg.keywords)`；`!m.hit` → return；`cooldown.evaluate(cooldown.key(PKG_VOICE, m.primaryKeyword), cfg.cooldownSeconds*1000L)` 不通过 → return；`plan = AlarmPolicy.decide(cfg, true, minuteOfDay())`（静默期 actions 全 false，仍写记录+计数）；`record = HitRecord(UUID, now, PKG_VOICE, title=getString(voice_record_title_fmt, srcLabel), text=getString(voice_record_text_fmt, m.primaryKeyword), keyword=m.primaryKeyword, actions=actionsOf(plan))`；`hitRepo.append` → `hitRepo.incrementTodayCount()` → `notifier.notifyHit(record, plan, cfg)`。**不落盘音频、不落盘识别原文、不存文本历史** |
| 静音统计 | worker | 仅内部音频：块内全部 `abs(sample.toInt()) < 300` 视为静音块 → `silentSamples += n`，否则 `silentSamples = 0; silentHint = false`；`silentSamples >= 192000`（12s @16k）→ `silentHint = true` |
| `requestStop` / `fail` | 任意 | `fail(res)`：`state=ERROR; lastError=getString(res)` 后走同一 teardown；`requestStop(null)`：非 ERROR 时 `state=IDLE; lastError=""`。共同动作：`stopRequested=true; silentHint=false; closeAudio()`（`@Synchronized`，`record.stop()/release()` 打断阻塞 `read`）→ `stopForeground(STOP_FOREGROUND_REMOVE)` + `nm.cancel(FGS_NOTIFY_ID)`；收尾由 worker 的 `finally` 做 `cleanupResources() → stopSelf(sid)`（`sid = stopOwnerStartId`，见 §11.3） |
| `cleanupResources` | worker / onDestroy | `@Synchronized`：`closeAudio()`；`engine.close()`；`projection?.let { stoppedByUs = true; it.stop(); it.unregisterCallback(cb) }; projection = null`；全 try/catch |
| `onDestroy` | 主 | 兜底 `cleanupResources()` + `stopForeground(STOP_FOREGROUND_REMOVE)` + `worker.shutdownNow()`；若仍 active 且非 ERROR → `state=IDLE`。**不实现 `onTaskRemoved` 重启、不做开机广播** |

### 11.5 UI 增量（`MainActivity`）

| 成员 | 说明 |
|---|---|
| 视图字段 | `rgVoiceSource: RadioGroup`、`rbVoiceInternal: RadioButton`、`rbVoiceMic: RadioButton`、`tvVoiceState: TextView`、`btnVoiceToggle: MaterialButton`、`tvVoiceTip: TextView` |
| 状态字段 | `restoredFromState: Boolean`（`savedInstanceState != null`，抑制重建时重复弹首次说明）；`voicePollRunnable`（`onResume` 每 800ms `refreshVoiceCard()`，`onPause`/`onDestroy` 移除）。**无**任何「待启动」类中间状态字段：启动流程由 launcher 回调直接推进（见下） |
| launcher | `recordAudioLauncher = registerForActivityResult(RequestPermission())`；`projectionLauncher = registerForActivityResult(StartActivityForResult())`（Android 14+ 每次开始都重新 `createScreenCaptureIntent()` 取新 token，**不复用旧 resultData**） |
| `onVoiceToggleClick()` | `isActive()` → `stop(this)` + `postDelayed(300ms)` 刷新并 return；否则顺序校验：`!masterEnabled → toast_voice_no_master`；`!isBundled → toast_voice_model_missing`；`!isVoiceGuideDone() → showVoiceGuideOnce { continueStartVoice() }`；通过后直接 `continueStartVoice()`（不落任何中间状态） |
| `continueStartVoice()` | `src = if (SDK_INT < Q) MIC else normalize(cfg.voiceSource)`；`!hasRecordAudio → recordAudioLauncher.launch(RECORD_AUDIO)` 并 return（回调里再 `continueStartVoice()`）；`src==MIC → startMic(this)`；`src==INTERNAL → projectionLauncher.launch(pm.createScreenCaptureIntent())`（回调里 `startInternal(ctx, resultCode, data)`；取消/拒绝 → toast）**SDK<10 强制麦克风** |
| `showVoiceGuideOnce(onContinue)` | 弹 `MaterialAlertDialogBuilder`：`voice_guide_title` / `voice_guide_body` / 正按钮 `voice_guide_ok`（`markVoiceGuideDone()` 后 `onContinue()`）/ 负按钮 `voice_guide_cancel`（仅 `markVoiceGuideDone()`，不启动）；`savedInstanceState != null` 不重复弹 |
| 单选切换 | `rgVoiceSource` 监听：运行中 → toast `toast_voice_switch_running` + `refreshVoiceCard()` 回填；空闲 → `repo.save(repo.load().copy(voiceSource = if (id==rbVoiceMic.id) MIC else INTERNAL))`；刷新时先 `setOnCheckedChangeListener(null)` 再回填（不需要额外布尔开关） |
| `onSwitchChanged()` 增量 | 总开关关掉且 `isActive()` → `VoiceMonitorService.stop(this)`；随后 `refreshVoiceCard()` |
| `refreshVoiceCard()` | 见下表；`refreshUi()` 末尾调用 |

`refreshVoiceCard()` 映射（状态行颜色：LISTENING `R.color.status_ok`、ERROR `R.color.status_err`、其余 `R.color.status_warn`；全部复用 `colors.xml`，不新增颜色）：

| 服务 `state` | `tvVoiceState` | `btnVoiceToggle` | 可点 |
|---|---|---|---|
| `IDLE` | `main_voice_state_idle`（状态：已停止） | `main_voice_btn_start` | `isBundled` |
| `STARTING` | `main_voice_state_starting` | `main_voice_btn_preparing` | ✘ |
| `LOADING` | `main_voice_state_loading` | `main_voice_btn_preparing` | ✘ |
| `LISTENING` | `main_voice_state_listening_fmt`（来源标签） | `main_voice_btn_stop` | ✔ |
| `ERROR` | `main_voice_state_error_fmt`（`lastError`） | `main_voice_btn_start` | `isBundled` |

单选：`busy = isActive()` 时两个 `RadioButton` 均 `isEnabled=false`；空闲且 `SDK_INT < Q` 时 `rbVoiceInternal.isEnabled=false` 并回填选 `rbVoiceMic`。提示行优先级：`!isBundled && !busy` → `main_voice_tip_no_model`；`SDK_INT < Q` → `main_voice_tip_mic_only`；`busy && silentHint` → `main_voice_tip_no_audio`；`busy` → `main_voice_tip_running`；否则 `main_voice_tip`。`showHitDetail` / `HitAdapter` **不改**（语音记录 title/text 已是固定文案）。

## 12. 关键时序

### 12.1 ① 内部音频启动 → 命中 → 提醒

```mermaid
sequenceDiagram
  autonumber
  participant U as 用户
  participant MA as MainActivity
  participant SYS as 系统
  participant SV as VoiceMonitorService(主线程)
  participant W as worker(单线程)
  participant VM as VoiceModelStore
  participant VE as VoskEngine
  participant VA as VoiceAudioSource
  participant CFG as ConfigRepository
  participant MAT as VoiceTranscriptMatcher
  participant CT as CooldownTracker
  participant AP as AlarmPolicy
  participant HR as HitLogRepository
  participant AN as AlarmNotifier
  U->>MA: 点 btnVoiceToggle（空闲）
  MA->>CFG: load()
  MA->>MA: 校验 masterEnabled / VoiceModelStore.isBundled / effectiveSource
  MA->>MA: 首次 → showVoiceGuideOnce()
  alt 内部音频（API 29+，默认）
    MA->>SYS: projectionLauncher.launch(createScreenCaptureIntent())
    SYS-->>MA: resultCode + data（取消 → toast_voice_projection_denied）
    MA->>SV: startInternal(ctx, resultCode, data) → startForegroundService(ACTION_START)
  else 麦克风
    MA->>SYS: recordAudioLauncher.launch(RECORD_AUDIO)
    SYS-->>MA: granted（拒绝 → toast_voice_audio_denied）
    MA->>SV: startMic(ctx) → startForegroundService(ACTION_START, source=mic)
  end
  SV->>SYS: startForeground(3001, 常驻通知, type)  ← 必须先于 getMediaProjection
  SV->>SYS: getMediaProjection(resultCode, data)（内部音频）
  SYS-->>SV: MediaProjection / null → fail(voice_err_projection)
  SV->>SV: registerCallback(cb, main Handler)
  SV->>W: execute { runPipeline(source) }
  W->>VM: ensureUnpacked(ctx)（首次解压 assets/model-cn → filesDir/vosk_model + .unpacked_v1）
  W->>VE: load(modelDir)
  W->>VA: openInternal(projection) / openMic()
  W->>SV: state=LISTENING + 更新常驻通知（voice_fgs_text_listening_fmt）
  loop 采集循环（while !stopRequested）
    W->>VA: record.read(buf, 0, 2048)（阻塞 ≈128ms）
    W->>W: 静音统计（内部音频，≥192000 采样 → silentHint=true）
    W->>VE: accept(buf, n) → AsrUpdate
    alt text 非空且压缩后 ≠ 上次已处理
      W->>CFG: load()
      W->>MAT: match(text, cfg.keywords)
      MAT-->>W: MatchResult(hit, matched, primaryKeyword)
      W->>CT: evaluate("voice|primary", cooldownSeconds*1000)
      CT-->>W: true
      W->>AP: decide(cfg, true, minuteOfDay)
      AP-->>W: ActionPlan（静默期 sound/vibrate/headsUp 全 false）
      W->>HR: append(record) + incrementTodayCount()
      W->>AN: notifyHit(record, plan, cfg)
      AN->>AN: SoundPlayer.play / vibrate / postNotification（"红包提醒 · 直播语音"）
    end
  end
```

### 12.2 ② 停止 / 异常与资源释放

```mermaid
sequenceDiagram
  participant U as 用户或系统
  participant MA as MainActivity
  participant SV as Service(主线程)
  participant SYS as 系统
  participant W as worker
  U->>MA: 点「停止」/ 点常驻通知「停止」/ 关闭总开关
  MA->>SV: stop(ctx) → ACTION_STOP（仅 isActive 时）
  U->>SYS: 状态栏结束投屏 / 回收权限
  SYS-->>SV: MediaProjection.Callback.onStop()
  alt 系统收回（!stoppedByUs）
    SV->>SV: fail(voice_err_projection_stopped) → state=ERROR, lastError 保留
  else 用户 ACTION_STOP
    SV->>SV: state=IDLE, lastError=""
  end
  SV->>SV: stopRequested=true; silentHint=false
  SV->>SV: closeAudio() @Synchronized → record.stop()/release()（打断阻塞 read）
  SV->>SYS: stopForeground(STOP_FOREGROUND_REMOVE) + nm.cancel(3001)
  W->>W: read 返回 ≤0，或每步后检测 stopRequested → 跳出循环
  W->>W: finally cleanupResources(): record 释放 / engine.close()（Recognizer→Model）/ projection.stop()（先 stoppedByUs=true）
  W->>SV: stopSelf()
  SV->>SV: onDestroy(): 兜底 cleanupResources() + stopForeground + worker.shutdownNow()
  Note over SV: ERROR 不被 onDestroy 覆盖；下次 ACTION_START 清 lastError
```

## 13. 状态机与线程模型

### 13.1 状态机（`VoiceMonitorService.state`，写入只在服务内）

```mermaid
stateDiagram-v2
  [*] --> IDLE
  IDLE --> STARTING: ACTION_START
  STARTING --> LOADING: startForeground 成功 + 投递 worker
  STARTING --> ERROR: startForeground / getMediaProjection 失败
  LOADING --> LISTENING: 解包 + 模型加载 + AudioRecord 就绪
  LOADING --> ERROR: voice_err_model_* / voice_err_asr_init / voice_err_audio_init
  LISTENING --> ERROR: projection onStop / read 失败（voice_err_read）
  STARTING --> IDLE: ACTION_STOP
  LOADING --> IDLE: ACTION_STOP
  LISTENING --> IDLE: ACTION_STOP（按钮 / 通知栏 / 关总开关）
  ERROR --> STARTING: 再次 ACTION_START（清 lastError）
```

语义：`IDLE` = 用户停止或从未开始；`ERROR` = 失败且 `lastError` 有效，**保留到下次开始**（Activity 只读静态状态，不写、不清；`isActive()` 在 ERROR 时为 false）。

### 13.2 线程模型

| 线程 | 职责 | 禁止 |
|---|---|---|
| 主线程 | `onStartCommand`、`startForeground`、`getMediaProjection` + `registerCallback`、`onStop` 回调、`ACTION_STOP` 的 `closeAudio` + `stopForeground`、`onDestroy` | 解包 / 模型加载 / `read` / 识别（不得阻塞、不得 ANR） |
| `worker`（`newSingleThreadExecutor`） | `runPipeline`（解包 → 加载 → 开流 → 采集循环）+ `cleanupResources` + `stopSelf` | 不做 UI；不直接改 `state` 以外的东西 |
| `AlarmNotifier` 内部单线程 | 声音 / 震动 / 通知 | 与 `RedPacketListenerService` 同构，不阻塞回调 |
| Activity 主线程 | 800ms 轮询 `state/activeSource/lastError/silentHint` 只读刷新 | 不写静态状态、不碰 AudioRecord |

### 13.3 并发边界与防重入

- `@Volatile`：`state`、`activeSource`、`lastError`、`silentHint`、`stopRequested`、`stoppedByUs`、`lastProcessedCompact`。
- `@Synchronized`（服务实例锁）：`closeAudio()`、`cleanupResources()`、`acquire/install record`；`VoskEngine` 的 `load/accept/close`；`VoiceModelStore.ensureUnpacked`；`CooldownTracker`（已有）。
- 防重入：`stoppedByUs = true` 必须在 `projection.stop()` **之前**；`requestStop/fail` 幂等（`stopRequested` 已为 true 时只更新状态）；`stopSelf` 只由 worker `finally` 用 `stopOwnerStartId` 的 `stopSelf(sid)` 调用一次（无参 `stopSelf()` 仅用于 null intent / unknown action / `!workerSubmitted` 的 `requestStop`·`fail` / onDestroy 兜底；**worker finally 内禁止无参 `stopSelf()`**，因为 `workerAlive=false` 后 pending 可能立刻起新会话，会把新会话误杀、等效复活 R-01；也不用 `stopSelfResult` 二次判断）；`onStop` 回调若 `stoppedByUs` 为 true 直接忽略。
- 停止请求可能发生在 `ensureUnpacked` / `load` 期间：`runPipeline` **每一步之间**检查 `stopRequested`，命中即 `return` 走 `finally` 清理；解包半成品无标记，下次重解。
- 防泄漏清单：`record` 必 `release`；`engine.close()` 必关 `Recognizer` 与 `Model`；`projection` 必 `stop()` + `unregisterCallback`；常驻通知必 `cancel(3001)`；`worker.shutdownNow()`；`AlarmNotifier` 与 `CooldownTracker` 进程级共享（**禁止**在 `onCreate` 里 new，否则每次开始泄漏一个单线程 Executor 且冷却被重置）；Activity `onPause` 移除 `voicePollRunnable`；权限/录屏回调全部走 `continueStartVoice()` 重新判定（无中间状态字段需复位）。

## 14. 配置 / Manifest / Gradle 增量

| 位置 | 增量 |
|---|---|
| `config_json` | 追加 key `"voiceSource"`：取值 `"internal"`（默认）\|`"mic"`，未知或缺失 → `"internal"`；**不新增** `voiceEnabled`，不新增第二个配置面板；`version` 仍写 1（读侧不校验）；其余字段与 `normalizeConfig` 逻辑不变 |
| `redpacket_alarm_prefs` | 追加 `voice_guide_done: Boolean`（默认 false）；其余 key 不变 |
| Manifest 权限 | `RECORD_AUDIO`、`FOREGROUND_SERVICE`、`FOREGROUND_SERVICE_MICROPHONE`、`FOREGROUND_SERVICE_MEDIA_PROJECTION`（后两项 targetSdk 34 必需）；**仍无** `INTERNET` / `ACCESS_NETWORK_STATE` / `RECEIVE_BOOT_COMPLETED` / `SYSTEM_ALERT_WINDOW` / `BIND_ACCESSIBILITY_SERVICE` / `WRITE_EXTERNAL_STORAGE` |
| Manifest 服务 | `<service android:name=".service.VoiceMonitorService" android:exported="false" android:foregroundServiceType="mediaProjection\|microphone" />`（无 intent-filter，仅本 App 内 `startService`/`startForegroundService`） |
| `app/build.gradle.kts` | `versionCode = 2`、`versionName = "1.1"`；`defaultConfig { ndk { abiFilters.addAll(listOf("arm64-v8a", "armeabi-v7a")) } }`；`dependencies { implementation("com.alphacephei:vosk-android:0.3.75@aar"); implementation("net.java.dev.jna:jna:5.18.1@aar") }` |

## 15. 资源增量

### 15.1 `res/layout/activity_main.xml`（插在「监听来源」卡之后、「关键词入口」卡之前）

```xml
<com.google.android.material.card.MaterialCardView android:layout_width="match_parent" android:layout_height="wrap_content" android:layout_marginTop="12dp">
  <LinearLayout android:layout_width="match_parent" android:layout_height="wrap_content" android:orientation="vertical" android:padding="16dp">
    <TextView android:text="@string/main_section_voice" android:textAppearance="?attr/textAppearanceTitleMedium" ... />
    <TextView android:text="@string/main_voice_sub" android:textAppearance="?attr/textAppearanceBodySmall" android:textColor="?attr/colorOnSurfaceVariant" ... />
    <RadioGroup android:id="@+id/rgVoiceSource" android:orientation="vertical" ...>
      <RadioButton android:id="@+id/rbVoiceInternal" android:text="@string/main_voice_source_internal" ... />
      <RadioButton android:id="@+id/rbVoiceMic" android:text="@string/main_voice_source_mic" ... />
    </RadioGroup>
    <TextView android:id="@+id/tvVoiceState" android:textAppearance="?attr/textAppearanceBodyMedium" ... />
    <com.google.android.material.button.MaterialButton android:id="@+id/btnVoiceToggle" style="@style/Widget.Material3.Button.TonalButton" android:layout_width="match_parent" ... />
    <TextView android:id="@+id/tvVoiceTip" android:textAppearance="?attr/textAppearanceBodySmall" android:textColor="?attr/colorOnSurfaceVariant" ... />
  </LinearLayout>
</com.google.android.material.card.MaterialCardView>
```

不写死颜色、不加自定义 style（`RadioButton` 用 `android.widget.RadioButton` 主题默认样式）；`rgVoiceSource` 竖直排列。

### 15.2 `strings.xml` 新增 47 个 key

| 分组 | key |
|---|---|
| 首页卡片（17） | `main_section_voice`「直播语音提醒（离线识别）」、`main_voice_sub`（含「仅作提醒参考，可能漏报/误报」）、`main_voice_source_internal`、`main_voice_source_mic`、`main_voice_state_idle`「状态：已停止」、`main_voice_state_starting`「状态：正在准备…」、`main_voice_state_loading`「状态：正在加载语音模型…」、`main_voice_state_listening_fmt`「状态：正在监听直播语音（%1$s）」、`main_voice_state_error_fmt`「状态：失败 — %1$s」、`main_voice_btn_start`「开始语音监听」、`main_voice_btn_stop`「停止」、`main_voice_btn_preparing`「准备中…」、`main_voice_tip`、`main_voice_tip_no_model`、`main_voice_tip_mic_only`、`main_voice_tip_running`、`main_voice_tip_no_audio`（「长时间未捕获到声音：点淘可能禁止内录，建议改用麦克风」） |
| toast（5） | `toast_voice_no_master`、`toast_voice_model_missing`、`toast_voice_audio_denied`、`toast_voice_projection_denied`、`toast_voice_switch_running` |
| 首次语音说明（4） | `voice_guide_title`、`voice_guide_body`（为何授权麦克风/录屏、只取声音不取画面、仅内存识别、不保存不上传、如何停止）、`voice_guide_ok`、`voice_guide_cancel` |
| 服务 / 通知（13） | `voice_fgs_channel_name`（直播语音监听）、`voice_fgs_channel_desc`、`voice_fgs_title`「直播语音监听中」、`voice_fgs_text_starting`、`voice_fgs_text_loading`、`voice_fgs_text_listening_fmt`、`voice_fgs_stop`、`voice_source_internal_label`「内部音频」、`voice_source_mic_label`「麦克风」、`notif_title_voice`「红包提醒 · 直播语音」、`notif_voice_body_fmt`「主播语音提到「%1$s」」、`voice_record_title_fmt`「主播语音（%1$s）」、`voice_record_text_fmt`「离线识别到关键词「%1$s」，未保存音频与识别原文」 |
| 错误（8，**各自带下一步建议**） | `voice_err_model_missing`、`voice_err_model_unpack`、`voice_err_asr_init`、`voice_err_audio_init`（「…请关闭占用麦克风的应用或改用另一音频来源」）、`voice_err_projection`、`voice_err_projection_stopped`、`voice_err_read`、`voice_err_fgs` |

占位符约定：`main_voice_state_listening_fmt` / `main_voice_state_error_fmt` / `voice_fgs_text_listening_fmt` / `notif_voice_body_fmt` / `voice_record_title_fmt` / `voice_record_text_fmt` 均只有一个 `%1$s`，`getString` 实参个数必须一致。

### 15.3 现有文案改写（v1.0 表述修订，PRD §7.5）

| key | 改写要点 |
|---|---|
| `about_privacy_body` | 补：语音仅内存识别、不保存录音与识别原文、不上传；仍无网络权限 |
| `about_permission_body` | 权限清单加入：麦克风（RECORD_AUDIO，内部音频与麦克风两种来源都需要，只在开启语音监听时运行时申请；麦克风模式下用于拾取手机外放的声音）、录屏/音频捕获授权（只取声音不取画面）、前台服务；**仍不含** INTERNET / 无障碍 / 悬浮窗 / 读屏 / 点击 / OCR |
| `about_boundary_body` | 补：语音提醒同样只提醒（响铃/震动/通知），不自动点击、不抢红包 |
| `main_guide_body` | 补一句「可选：直播语音提醒需在首页手动开启并授权麦克风或录屏」 |

不得残留「不含…麦克风」旧表述。

## 16. 实施任务列表（按依赖排序）

| 编号 | 任务 | 涉及文件 | 依赖 | 验收点 |
|---|---|---|---|---|
| TV-01 | 工程配置：Gradle 依赖/版本/ABI + Manifest 权限与服务 | `app/build.gradle.kts`、`app/src/main/AndroidManifest.xml` | — | Studio Sync 通过；`versionCode=2`/`versionName="1.1"`；两条 Vosk/JNA 依赖在位；`abiFilters` 只含两 ABI；Manifest 恰 6 条 `uses-permission` 且含 4 条新增、**无** `INTERNET` 等红线权限；服务声明无 intent-filter、`exported="false"`、类型 `mediaProjection\|microphone`；`assets/model-cn` 未被改动 |
| TV-02 | core 增量 + 单测 | `core/Models.kt`、`core/VoiceTranscriptMatcher.kt`、`app/src/test/.../CoreLogicTest.kt` | TV-01 | `grep -rn "import android" core/` 为空；`compact` 删全部空白（含 `\u3000`/`\u00A0`/零宽）；`match` 口径与 `KeywordEngine` 一致（最长 primary、等长取靠前、按压缩形式去重、展示 `trim()`）；`Sources.isMonitored("voice")==false`；新增 `@Test` ≥ 10，原 22 个不动 |
| TV-03 | data 增量 | `data/Prefs.kt`、`data/ConfigRepository.kt` | TV-02 | 旧 `config_json` 无 `voiceSource` → `internal`；非法值 → `internal`；`save` 后回读一致；关键词/其余字段不受影响；`isVoiceGuideDone` 默认 false、`mark` 后 true；JSON 损坏不崩 |
| TV-04 | voice 层 | `voice/VoiceModelStore.kt`、`voice/VoiceAudioSource.kt`、`voice/VoskEngine.kt` | TV-01, TV-02 | `isBundled` 四目录判定；`ensureUnpacked` 幂等（第二次直接返回）、失败不留标记、成功写 `.unpacked_v1`；只用 `filesDir`；`openInternal` 在 API<29 抛 `IOException` 而非崩；`openMic`/`openInternal` state 校验；`VoskEngine.close()` 幂等、`accept` 解析异常返回空文本 |
| TV-05 | 前台服务 | `service/VoiceMonitorService.kt` | TV-03, TV-04 | `startForeground` 一定在 `getMediaProjection` 之前；类型按 API 分派正确；`state` 迁移符合 §13.1；`stopRequested` 在解包/加载期生效；`onAudio` 静音 12s 置 `silentHint`；命中链路写记录 + `notifyHit`；`projection.onStop` 未被 `stoppedByUs` 屏蔽时进 ERROR；全程 try/catch，服务不崩；`START_NOT_STICKY` |
| TV-06 | `AlarmNotifier` 增量 | `alarm/AlarmNotifier.kt` | TV-02 | `PKG_VOICE` 标题 `notif_title_voice`、正文 `notif_voice_body_fmt`，tag=`voice`、id=1001；`buildIntent` 对 `voice` 走 `PKG_LIVE`，未安装点淘回退本 App；三开关/静默/总开关行为与 v1.0 一致；不新增渠道 |
| TV-07 | UI + 布局 + 字符串 + 关于文案 | `ui/MainActivity.kt`、`ui/PermissionHelper.kt`、`res/layout/activity_main.xml`、`res/values/strings.xml` | TV-03, TV-05, TV-06 | 卡片位置正确（监听来源之后、关键词之前）；状态行/按钮/提示行映射与 §11.5 完全一致；运行中单选置灰且 toast；SDK<10 内部音频不可选并强制麦克风；首次语音说明只弹一次、取消不启动；总开关关闭即停服务；800ms 轮询在 `onPause` 停止；47 个 key 全部被引用、`getString` 占位符实参数一致；4 条 about/guide 文案已改写且无旧「不含麦克风」表述 |
| TV-08 | README + 集成自检 | `README.md` | TV-07 | 含模型位置与文件清单、sha256 `3af8b0e7…b14ba`、重新下载/放置方式、两种音频源适用场景、3 步自测、FAQ（内录无声 → 麦克风、戴耳机只能内录、Android 14 每次授权、耗电与发热、准确率、如何确认模型在包里）、更新后的隐私声明；静态自检清单（§17）全绿 |

```mermaid
graph LR
  TV01 --> TV02 --> TV03 --> TV05
  TV01 --> TV04 --> TV05
  TV02 --> TV06
  TV03 --> TV07
  TV05 --> TV07
  TV06 --> TV07
  TV07 --> TV08
```

## 17. QA 验证要点

1. **`VoiceTranscriptMatcher` 向量（纯 JVM，≥12 组）**：① `"抢 红 包"` + `[抢红包]` → 命中、primary=`抢红包`；② `"红 包 雨 来 了"` + 默认词 → `matched=[红包, 红包雨]`、primary=`红包雨`；③ `"口 令 红 包 已 到 账"` → primary=`口令红包`；④ `"\u3000抢\u3000红\u3000包\u3000"` 命中；⑤ `"抢\u00A0红包"` 命中；⑥ `"抢\u200B红包"` 命中（零宽已丢）；⑦ `"A B C"` + `[abc]` 命中（小写 + 去空白）；⑧ 停用词不参与（`enabled=false`）；⑨ transcript 为 `""`/`null` → `MatchResult(false, [], "")`；⑩ `keywords` 为空 → 不命中；⑪ 关键词 `"  "` 被跳过（不产生空串匹配）；⑫ 等长并列（`[红包, 开抢]` + `"红包开抢"`）→ primary=`红包`（靠前）；⑬ `[红包, 红包雨]` + `"红包雨"` → primary=`红包雨`（最长）；⑭ `VoiceSources.normalize("mic")=="mic"`、`normalize(null/"internal"/"INTERNAL"/"xx")=="internal"`。
2. **Manifest 白名单**：`uses-permission` 恰 6 条（`VIBRATE`、`POST_NOTIFICATIONS`、`RECORD_AUDIO`、`FOREGROUND_SERVICE`、`FOREGROUND_SERVICE_MICROPHONE`、`FOREGROUND_SERVICE_MEDIA_PROJECTION`）；`INTERNET`/`ACCESS_NETWORK_STATE`/`RECEIVE_BOOT_COMPLETED`/`BIND_ACCESSIBILITY_SERVICE`/`SYSTEM_ALERT_WINDOW`/`WRITE_EXTERNAL_STORAGE` 一条都不出现。
3. **Android 14 FGS 顺序**：静态审阅 `onStartCommand` —— `startForegroundCompat` 在 `getMediaProjection` 之前、`worker.execute` 在两者之后；`foregroundServiceType` 与 `startForeground` 第三参一致。
4. **PendingIntent**：全部带 `FLAG_IMMUTABLE`（3002 通知动作、3003 contentIntent、`AlarmNotifier` 既有 2001）。
5. **core 纯净**：`grep -rn "import android" app/src/main/java/com/redpacket/alarm/core/` 为空；`VoiceTranscriptMatcher` 只用 `java.util.Locale`。
6. **字符串 / id 双向一致**：每个新增 `R.string.*` 都在 `strings.xml` 存在；每个新增 key 至少被代码或布局引用一次；每个 `findViewById(R.id.*)` 在布局中存在；`%1$s` 个数与 `getString` 实参个数一致（6 个带占位符 key）。
7. **旧功能回归**：通知监听链路（过滤→白名单→ONGOING/GROUP_SUMMARY→匹配→去重→冷却→记录→提醒）行为不变；`Sources.isMonitored("voice")==false`；旧 `config_json` 升级后关键词/冷却/静默设置不丢；首页状态卡三态、关键词管理、高级设置、关于页、命中记录 50 条上限与清空均正常；`CoreLogicTest` 原 22 个 `@Test` 全绿。
8. **异常路径**：`forced` 模拟 5 类失败（模型缺失 / 解包失败 / ASR 初始化失败 / AudioRecord 失败 / 投屏被回收）→ 无崩溃、无残留前台服务、无残留常驻通知、`lastError` 中文可读且含下一步建议、通知监听不受影响。

## 18. 风险与未验证项

1. **可能无法真编译**：本机无 JDK/Gradle 时 Vosk/JNA 依赖与 `org.vosk.*` 签名无法被编译器核对（API 已按 `vosk-android:0.3.75` sources 核实）；首次 Sync 若报依赖解析失败，先确认 `mavenCentral()` 与网络。
2. **点淘可能禁止内录**：若直播 App 声明 `FLAG_SECURE` 或播放走 exclued 路径，内部音频将捕获为静音 → 已知降级路径，靠 `silentHint`（12s）+ `main_voice_tip_no_audio` 引导改麦克风，不视为缺陷。
3. **Vosk 首次加载耗时与内存**：解包 66MB + `Model`/`Recognizer` 初始化可能 5~10s、峰值内存数十 MB（PRD 估 <200MB）；期间必须显示 `main_voice_state_loading`，不得出现 ≥2s 无响应。
4. **部分 OEM 后台限制麦克风/前台服务**：长时监听被系统压制或 `AudioRecord` 被其他 App 占用 → 走 `voice_err_audio_init`/`voice_err_read`，需真机标定。
5. **JNA/Vosk 原生库与 ABI**：仅打包 `arm64-v8a`/`armeabi-v7a`，x86 模拟器无法运行语音链路（其余功能正常）；APK 体积因 66MB 模型 + 原生库显著增大。
6. **Android 14 单次授权**：`MediaProjection` token 一次有效，需每次开始重新 `createScreenCaptureIntent()`；若工程师缓存旧 `resultData` 将直接失败（已写入 §11.5 与任务 TV-07 验收点）；另外 Android 12+ 禁止后台启动 FGS，必须由 Activity 点击触发。
