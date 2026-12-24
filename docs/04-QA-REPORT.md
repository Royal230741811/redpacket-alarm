# 04 QA 报告：淘宝直播红包通知提醒（RedPacketAlarm）

| 项目 | 内容 |
| --- | --- |
| 被验证对象 | `AndroidApp/`（40 个文件：Gradle 5 + Manifest 1 + Kotlin 19(main)/1(test) + res 13 + proguard 1） |
| 需求基线 | `docs/01-PRD.md` v1.0 |
| 架构基线 | `docs/02-ARCHITECTURE.md` |
| 验证人 | software-qa-engineer（Edwards / 严过关） |
| 验证日期 | 2025-12-23 |
| 验证方式 | 逐文件静态阅读 + Python 3 自动化一致性检查 + 核心逻辑 1:1 镜像向量 |
| 是否改动工程源码 | **否**（发现的问题只记录 + 给修复建议） |
| 证据脚本 | `docs/qa/verify_core_vectors.py`、`docs/qa/verify_static.py`、`docs/qa/verify_core_test_parity.py` |

---

## 1. 结论摘要

### 1.1 测试环境限制（必须先声明）

本机 **没有 JDK / Gradle / Android SDK / Kotlin 编译器**，因此以下手段**全部未执行**：

- ❌ `./gradlew assembleDebug` / `clean` / `lint`（无法确认真正可编译、无 lint error）
- ❌ `./gradlew testDebugUnitTest`（`CoreLogicTest.kt` 未真实运行）
- ❌ 真机安装、通知使用权授权、真实点淘/淘宝通知触发

本次结论 **全部来自静态证据**：20 个 Kotlin 文件逐行阅读 + Manifest/Gradle/13 个资源逐行阅读 + 3 个 Python 脚本的机械检查。
**因此「未发现 P0」不等于「一定可编译」**，只代表静态阅读与机械检查未发现编译级阻断。

### 1.2 统计

| 类别 | 项数 | PASS | WARN | FAIL |
| --- | --- | --- | --- | --- |
| A. 静态合规/一致性检查（`verify_static.py`，S1–S42 + S15b） | 43 | 40 | 2 | 1 |
| B. 核心逻辑镜像向量（`verify_core_vectors.py`，A–E 五组） | 145 | 145 | 0 | 0 |
| C. `CoreLogicTest.kt` 断言重放（`verify_core_test_parity.py`） | 77 | 77 | 0 | 0 |
| **合计（自动化）** | **265** | **262** | **2** | **1** |
| D. 人工逐行阅读结论（F 组 8 条裁定 + PRD 逐条对照 + 风险） | 见 §2.F / §4 | — | — | — |

### 1.3 智能路由判定

> **Send To: Engineer（Alex）— 1 个 P1 行为偏差需要修（一行改动）；无 P0 编译阻断。**

判定依据：

- **唯一的 FAIL（S36）** 是源码行为与主理人裁定①不一致（来源开关关闭后仍 `touchLastNotification`）→ 断言/裁定正确、实现偏差 → **转 Engineer**，不是测试问题。
- 其余 262 项检查全部 PASS，测试脚本自身在首轮发现的 3 处断言写错已自行修正（见 §6），**不存在「测试代码有 bug」遗留**。
- 另有 1 个 P1 需求缺项（首次启动说明页）与若干 P2，**不阻断编译与主链路**，可与 P1-1 一并处理。

**给工程师的最小修复清单（共 2 处，均为局部改动）**：

1. `app/src/main/java/com/redpacket/alarm/service/RedPacketListenerService.kt`：把来源开关判定（当前第 84–90 行）**上移到 `repo.touchLastNotification(pkg)`（第 79 行）之前**。
2. `core/KeywordEngine.kt`：`normalize` 补全角空格 + `validateAdd` 改用 `isBlank()`（P2-1，可与上一条一起做）。

---

## 2. PASS/FAIL 检查清单

### 2.A 静态合规检查（`python docs/qa/verify_static.py`，43 项）

| # | 检查项 | 方法 | 结果 | 证据（文件:行号 / 脚本输出） |
| --- | --- | --- | --- | --- |
| S1 | `core/` 5 个文件无 `import android` | Python | PASS | `core/{KeywordEngine,QuietHours,CooldownTracker,AlarmPolicy,Models}.kt` 全文扫描 0 命中 |
| S2 | Manifest 无 INTERNET / ACCESS_NETWORK_STATE / RECEIVE_BOOT_COMPLETED / BIND_ACCESSIBILITY_SERVICE | Python | PASS | 实际权限仅 `VIBRATE`、`POST_NOTIFICATIONS`（`AndroidManifest.xml:10-11`） |
| S3 | Manifest 含 VIBRATE + POST_NOTIFICATIONS | Python | PASS | `AndroidManifest.xml:10,11` |
| S4 | service 带 `BIND_NOTIFICATION_LISTENER_SERVICE` + `exported="true"` + 正确 intent-filter | Python | PASS | `AndroidManifest.xml:46-54` |
| S5 | 4 个 Activity 全注册，仅 MainActivity `exported=true` | Python | PASS | `AndroidManifest.xml:21-44` |
| S6 | Manifest 5 个组件的 Kotlin 类文件均存在 | Python | PASS | `ui/MainActivity.kt`、`ui/KeywordsActivity.kt`、`ui/AdvancedActivity.kt`、`ui/AboutActivity.kt`、`service/RedPacketListenerService.kt` |
| S7 | application：`theme=@style/Theme.RedPacketAlarm`、`allowBackup=false`、icon/roundIcon/label | Python | PASS | `AndroidManifest.xml:13-19` |
| S8 | 全工程无网络 API（HttpURLConnection/OkHttp/Socket/WebView/ConnectivityManager/URL…） | Python | PASS | 19 个 kt + 14 个 xml（13 res + Manifest）+ build.gradle.kts，0 命中 |
| S9 | 全工程无自动点击/无障碍/读屏/截屏 API（performAction/ACTION_CLICK/AccessibilityService/MediaProjection/Clipboard…） | Python | PASS | 0 命中 |
| S10 | 依赖仅 4 个 implementation + junit，无统计/崩溃/网络 SDK | Python | PASS | core-ktx 1.13.1 / appcompat 1.7.0 / material 1.12.0 / recyclerview 1.3.2 / junit 4.13.2（`app/build.gradle.kts:39-46`） |
| S11 | `@string/@color/@drawable/@mipmap/@style/R.string/R.color/R.drawable/R.layout` 引用全部有定义 | Python | PASS | 缺失 0 |
| S12 | `strings.xml` 无冗余未引用条目 | Python | PASS | 102 条全部被引用 |
| S13 | `colors.xml` 5 个颜色全部被引用 | Python | PASS | `ic_launcher_bg`、`status_ok/warn/err`、`highlight_bg` |
| S14 | 6 个 layout 全部被 `R.layout.` 引用 | Python | PASS | activity_main/keywords/advanced/about + item_hit/item_keyword |
| S15 | 代码 `R.id.x` 在对应 layout 中均存在（6 对） | Python | PASS | 无缺失（缺失会在编译期直接失败） |
| S15b | layout 每个 `@+id` 都被代码引用 | Python | **WARN** | `res/layout/activity_keywords.xml:23` 的 `tilKeyword` 未被 `KeywordsActivity.kt` 引用（仅 lint `UnusedIds` 提示，见 P2-3） |
| S16 | 14 个 XML 全部良构 | Python(ElementTree) | PASS | 解析 0 错误 |
| S17 | 20 个 Kotlin 文件（main 19 + test 1）括号/引号粗平衡 | Python（去注释/字符串后计数） | PASS | 0 问题 |
| S18 | `strings.xml` 102 条全为中文文案 | Python | PASS | 非中文 0 条 |
| S19 | layout 无硬编码中文（全部走 `@string`） | Python | PASS | 0 命中 |
| S20 | 版本矩阵自洽：AGP 8.5.2 / Gradle 8.7 / Kotlin 1.9.24 / JDK 17 / compileSdk 34 / minSdk 26 / targetSdk 34 | Python | PASS | `build.gradle.kts:3-4`、`app/build.gradle.kts:8-13,29-36`、`gradle-wrapper.properties:3` |
| S21 | `namespace == applicationId == com.redpacket.alarm == Sources.SELF` | Python | PASS | `app/build.gradle.kts:7,11`；`core/Models.kt:82` |
| S22 | Gradle wrapper 文件齐全 | Python | **WARN** | 缺 `gradlew`、`gradlew.bat`、`gradle/wrapper/gradle-wrapper.jar`（仅 `.properties` 存在）→ Android Studio 可 Sync，命令行 `./gradlew` 不可用（见 P2-2） |
| S23 | `themes.xml` 定义 `Theme.RedPacketAlarm` | Python | PASS | `res/values/themes.xml:4-6` |
| S24 | 父主题 `Theme.Material3.DayNight.NoActionBar`（深色跟随系统） | Python | PASS | `res/values/themes.xml:4` |
| S25 | PendingIntent 使用 `FLAG_IMMUTABLE` | Python | PASS | `alarm/AlarmNotifier.kt:174` |
| S26 | Android 13+ `POST_NOTIFICATIONS` 运行时申请（ActivityResultLauncher + SDK 判断） | Python | PASS | `ui/MainActivity.kt:62-65`、`355-363` |
| S27 | 申请不在 `onResume` 重复触发（不会循环弹窗） | Python | PASS | 仅 `onCreate`（`MainActivity.kt:78`）调用一次 |
| S28 | 铃声选择结果按 API 33+ / 旧版双分支取 Parcelable | Python | PASS | `ui/AdvancedActivity.kt:249-263`（`getParcelableExtra(key, Uri::class.java)` + `@Suppress("DEPRECATION")`） |
| S29 | 震动走 `VibratorManager`(API31+) 分支 + `VibrationEffect`(minSdk26 可用) | Python | PASS | `alarm/AlarmNotifier.kt:109-125` |
| S30 | `onNotificationPosted` 正确覆盖写 + 全程 try/catch | Python | PASS | `service/RedPacketListenerService.kt:54-61` |
| S31 | 渠道 `IMPORTANCE_HIGH` + `setSound(null,null)` + `enableVibration(false)` | Python | PASS | `alarm/AlarmNotifier.kt:44-55` |
| S32 | actions 全 false 时 `notifyHit` 直接跳过（静默期不误弹） | Python | PASS | `alarm/AlarmNotifier.kt:69-72` |
| S33 | 命中记录上限 50、新→旧 FIFO | Python | PASS | `data/HitLogRepository.kt:152`、`:43-58` |
| S34 | 冷却 5~120 且默认 15（PRD R-06） | Python | PASS | `data/ConfigRepository.kt:227-230`；`core/Models.kt:63` |
| S35 | 主链路语句顺序与架构 §1.2 一致 | Python（行号序） | PASS | 自身过滤 68 → 白名单 70 → ONGOING 74 → GROUP_SUMMARY 75 → touch 79 → master 82 → source 90 → extractText 93 → match 96 → hit? 97 → dup 102 → evaluate 107 → decide 113 → append 123 → increment 124 → notify 126 |
| S36 | **裁定①**：来源开关关闭在入口 return（不匹配/不记录/不 touch last） | Python（行号序） | **FAIL** | `touchLastNotification` 在 **:79**，来源判定在 **:90** → 来源关闭时仍会 touch last（详见 P1-1） |
| S37 | 裁定②：总开关关闭前先 touch 再 return | Python | PASS | touch 79 < master 82 |
| S38 | 裁定③：静默期仍落记录+计数，actions 为空 | Python | PASS | decide 113 → append 123 → increment 124 → notify 126；`notifyHit` 因三动作全 false 跳过 |
| S39 | 冷却 key = `"$pkg|${primaryKeyword}"`，不含 notification tag | Python | PASS | `service/RedPacketListenerService.kt:106-107` |
| S40 | `extractText` 降级顺序 TITLE + (TEXT→BIG_TEXT→SUB_TEXT→TEXT_LINES) | Python（字符位序） | PASS | `service/RedPacketListenerService.kt:156-162` |
| S41 | `onNotificationPosted` 内 null sbn return + 全包 try/catch | Python | PASS | `service/RedPacketListenerService.kt:54-61` |
| S42 | 默认 10 个关键词与 PRD R-04 完全一致且顺序一致 | Python | PASS | `core/KeywordEngine.kt:27-38` = 红包/开抢/抢红包/预约/红包雨/口令红包/倒计时/到账/开奖/福袋 |

### 2.F 业务链路静态审查（人工逐行，对应任务 F 组 8 条）

| # | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| F1 | ① 来源开关关闭在入口直接 return、不 touch last | **FAIL** | `RedPacketListenerService.kt:79` touch 在前，`:90` 来源判定在后 |
| F2 | ② 总开关关闭前已 touchLastNotification 后 return | PASS | `:79` → `:82` |
| F3 | ③ 静默期写记录 + 计数，actions 为空 | PASS | `:113` decide → `:123` append → `:124` increment → `:126` notifyHit；`AlarmNotifier.kt:69-72` 三 false 直接 return，因此 `HitRecord.actions = []`，UI 显示「仅记录」 |
| F4 | ④ 自身包名 / ONGOING / GROUP_SUMMARY 过滤 | PASS | `:68`（`pkg == Sources.SELF`）、`:74`、`:75`；位运算优先级正确（infix `and` 高于 `!=`，即 `(flags and FLAG) != 0`） |
| F5 | ⑤ extractText 降级顺序 + 全字段判空 | PASS | `:156-162`，`firstNonBlank` 逐个 `isNullOrBlank`；`EXTRA_TEXT_LINES` 同时尝试 `getCharSequenceArray` 与 `getCharSequenceArrayList`（`:171-205`） |
| F6 | ⑥ 匹配 → isDuplicateContent → evaluate 的先后顺序与冷却 key 组成 | PASS | `:96` match → `:102` dup（digest=`"$title|$text"`）→ `:106-107` evaluate（key=`pkg|primaryKeyword`），与架构 §1.2 一致 |
| F7 | ⑦ 异常兜底 try/catch 全覆盖 | PASS | `onNotificationPosted:55-60`、`onListenerConnected/Disconnected:35-41/46-51`、`extractText:153-166`、`textLines:172-203`、`notifyHit:73-92`、`vibrate:110-124`、`postNotification:129-162`、`buildIntent:177-204`；`L.*` 自身也吞异常（`util/L.kt:16-43`） |
| F8 | ⑧ 无 NPE 风险点 | PASS | `n.extras` 判空（`:154-155`）、`sbn.notification ?: return`（`:72`）、`sbn.packageName ?: return`（`:66`）、`cs?.toString()`/`s.isNullOrBlank()`（`:177-178`）；`super.onNotificationPosted` **不存在**（`NotificationListenerService` 的该回调父类是空实现，无需调用，也无法调用——这是设计而非遗漏） |

> F8 说明：任务里写的「`onNotificationPosted` 里是否调用 `super`」——父类 `NotificationListenerService.onNotificationPosted(StatusBarNotification)` 是空方法且 Kotlin 允许不调用；工程里 `onListenerConnected/Disconnected` **有**调用 `super`（`:34`、`:45`），`onNotificationPosted` 未调用，**不构成缺陷**。

**其他 PRD 逐条对照（人工）**：

| PRD | 实现位置 | 结论 |
| --- | --- | --- |
| R-01 未授权红色提示 + 跳转按钮 | `MainActivity.applyStatusCard:246-251`、`btnOpenAccess` + `PermissionHelper.openNotificationListenerSettings:32-41` | 验收标准满足；**但「首次启动说明页」未实现**（见 P1-2） |
| R-02 服务运行状态 + 最近收到通知 | `MainActivity:222-264`、`repo.lastNotificationAt/Pkg` | 满足 |
| R-03 来源开关 | `MainActivity:132-133,297-298` + `RedPacketListenerService:85-89` | 满足（touch last 细节见 P1-1） |
| R-04 关键词 10 词 / 增删启停 / 标题+正文 / 忽略大小写首尾空格 / 空词不允许 | `KeywordEngine.kt` 全量 + `KeywordsActivity.kt:94-141` | 满足（全角空格边界见 P2-1） |
| R-05 三开关独立 | `AlarmNotifier.notifyHit:68-93`、`SoundPlayer`、`vibrate:109-125` | 满足 |
| R-06 冷却 15s / 5~120 | `ConfigRepository:227-230`、`CooldownTracker:26-35` | 满足 |
| R-07 最近 50 条 + 清空 | `HitLogRepository`、`HitAdapter`、`MainActivity.clearHits:305-328` | 满足 |
| R-08 总开关不响不震不弹不写记录 | `RedPacketListenerService:82` | 满足 |
| R-09 隐私页 + Manifest 无 INTERNET | `ui/AboutActivity.kt` + `activity_about.xml` + S2 | 满足 |
| R-10 静默 23:00–08:00 只记录 | `QuietHours` + `AlarmNotifier:69-72` | 满足（默认 `quietEnabled=false`，需用户手动开，符合 PRD「可设置」） |
| R-11 提醒音选择 | `AdvancedActivity:225-263` + `SoundPlayer.resolveUri:111-127` | 满足 |
| R-12 点击通知跳转 | `AlarmNotifier.buildIntent:173-205` | 满足（`getLaunchIntentForPackage`，失败逐级回退，非模拟点击） |
| R-13 关键词测试器 | `AdvancedActivity.runTester:268-313` + `highlight:316-346` | 满足 |
| R-14/R-15/R-16（P2） | 未实现 | 可接受（PRD 标 P2「时间允许再做」）；对应地 Manifest 也未声明 `RECEIVE_BOOT_COMPLETED`，与架构 §1.1-3 一致 |

---

## 3. 核心逻辑向量结果表（Python 1:1 镜像 vs PRD/架构）

> 全部 145 条向量 PASS（`verify_core_vectors.py` 退出码 0）。下表给出**决策性**向量；「是否符合 PRD」列按需求口径判定。

### A. `core/KeywordEngine`

| 场景 | 期望（PRD/架构口径） | 实际（Python 镜像） | 与 Kotlin 源码语义一致 | 符合 PRD |
| --- | --- | --- | --- | --- |
| normalize 首尾半角空格 `"  red红包  "` | `red红包` | `red红包` | ✔ | ✔ |
| normalize 大小写 `RED红包` | `red红包` | `red红包` | ✔ | ✔ |
| normalize 零宽字符 `红\u200b包` | `红包` | `红包` | ✔ | ✔ |
| normalize 连续空白 `a   b\tc` | `a b c` | `a b c` | ✔ | ✔ |
| normalize `null` / `"   "` | `""` | `""` | ✔ | ✔ |
| **normalize 全角空格 `"\u3000红包\u3000"`** | 应为 `红包` | **`\u3000红包\u3000`（未处理）** | ✔（源码就是这么写的） | ✖ 不符预期 → P2-1 |
| match 标题命中 / 正文命中 | hit=true | hit=true | ✔ | ✔ |
| match 跨字段（标题命中「红包」+正文命中「开抢」） | `matched=[红包, 开抢]` | `[红包, 开抢]` | ✔ | ✔ |
| match 大小写不敏感（`RED红包` vs `red红包`） | hit | hit | ✔ | ✔ |
| match 多个命中时 `matched` 顺序 | 跟随关键词列表顺序 | 跟随列表顺序 | ✔ | ✔（无硬性要求） |
| match 重复关键词去重 | 不重复出现 | 去重 | ✔ | ✔ |
| match `primaryKeyword` | 最长命中词 | `口令红包`（4 字，胜过 `红包`/`倒计时`） | ✔ | ✔ |
| match 等长命中 | 取列表靠前者 | `红包`（列表前） | ✔ | ✔（PRD 未规定，架构已写明） |
| match 无命中 | hit=false / matched=[] / primary="" | 一致 | ✔ | ✔ |
| match 空标题+空正文 / null | hit=false | 一致 | ✔ | ✔ |
| match 停用词不参与 | 不命中 | 不命中 | ✔ | ✔ |
| match 停用+启用混排 | 只返回启用词 | `[开抢]` | ✔ | ✔ |
| match 关键词为 `""`/`"   "` | 不参与（不得全命中） | hit=false | ✔ | ✔ |
| validateAdd `"   "` / `null` / `""` | BLANK | BLANK | ✔ | ✔ |
| validateAdd 21 字符 | TOO_LONG | TOO_LONG | ✔ | ✔ |
| validateAdd 20 字符 | 允许（null） | null | ✔ | ✔ |
| validateAdd `" 红包 "`（已有「红包」） | DUPLICATE | DUPLICATE | ✔ | ✔ |
| validateAdd `"abc"`（已有「ABC」） | DUPLICATE | DUPLICATE | ✔ | ✔ |
| **validateAdd `"\u3000"`（仅全角空格）** | BLANK | **null（被接受）** | ✔（源码用 `isEmpty()`） | ✖ → P2-1 |
| addKeyword 插到头部 | 顶部 + 启用 | `after[0]=="秒杀"`、enabled=true | ✔ | ✔（PRD 4.2「添加后追加到列表顶部并启用」） |
| addKeyword 非法输入 | 原样返回 | 长度不变 | ✔ | ✔ |
| removeKeyword 按规范化文本匹配 | 忽略大小写/空格 | 命中并移除 | ✔ | ✔ |
| removeKeyword/toggleKeyword 未知词 | 列表不变 | 长度不变 | ✔ | ✔ |

### B. `core/QuietHours`（23:00–08:00 跨午夜）

| 时刻 | 期望 | 实际 | 一致 | 符合 PRD |
| --- | --- | --- | --- | --- |
| 22:59 | 不静默 | false | ✔ | ✔ |
| 23:00 | 静默 | true | ✔ | ✔ |
| 23:30 | 静默 | true | ✔ | ✔ |
| 00:00 | 静默 | true | ✔ | ✔ |
| 03:15 | 静默 | true | ✔ | ✔ |
| 07:59 | 静默 | true | ✔ | ✔ |
| 08:00 | 不静默（区间左闭右开） | false | ✔ | ✔ |
| 12:00 | 不静默 | false | ✔ | ✔ |
| `enabled=false` @23:00 | 不静默 | false | ✔ | ✔ |
| 同日 12:00–13:00：11:59 / 12:00 / 12:59 / 13:00 | F / T / T / F | F/T/T/F | ✔ | ✔ |
| `start == end` | 不静默（源码与架构一致） | false | ✔ | ✔（架构 §1.1-7 明确） |
| `minuteOfDay = 0` / `1439` | 静默 | true | ✔ | ✔ |
| `minuteOfDay = 1440` / `-1` | 归一为 00:00 / 23:59 | true | ✔ | ✔ |
| `minuteOfDay(25,70)` | 归一为 01:10 | 归一 | ✔ | — |
| `formatMinute(1380/480/0/5/1439)` | 23:00 / 08:00 / 00:00 / 00:05 / 23:59 | 一致 | ✔ | ✔ |
| `formatMinute(1440)` / `(-1)` | 00:00 / 23:59 | 一致 | ✔ | ✔ |

### C. `core/CooldownTracker`

| 场景 | 期望 | 实际 | 一致 | 判定 |
| --- | --- | --- | --- | --- |
| `key` 组成 | `pkg|keyword` | `com.taobao.live|红包` | ✔ | ✔ |
| evaluate 首次 | true | true | ✔ | ✔ |
| 窗口内 +5s | false | false | ✔ | ✔ |
| 距窗口差 1ms（14999ms） | false | false | ✔ | ✔ |
| **恰好等于窗口（>=15000ms）** | 放行 | **true**（源码用 `now-last < cooldownMs`，边界放行） | ✔ | ✔（PRD 未定义边界，取「到期即放行」，合理） |
| 不同 pkg 同 keyword | 互不影响 | 各自 true | ✔ | ✔ |
| 同 pkg 不同 keyword | 互不影响 | true | ✔ | ✔ |
| `cooldownMs <= 0` | 不抑制（永 true） | true | ✔ | ✔（不会出现「永久静音」） |
| isDuplicateContent 首次 | false（非重复，已记账） | false | ✔ | ✔ |
| 同 pkg 同 digest 窗口内 | true（重复） | true | ✔ | ✔ |
| 不同 pkg / 不同 digest | false | false | ✔ | ✔ |
| 恰好等于窗口 | false（放行） | false | ✔ | ✔ |
| 窗口过期后 | false | false | ✔ | ✔ |
| `reset()` | 两个 Map 全清 | 全部重置 | ✔ | ✔ |
| 构造注入时钟可测 | 支持 | 支持（`CooldownTracker { now }`） | ✔ | ✔ |
| 时钟回拨（now < last） | 判为冷却中 | false（被抑制） | ✔ | ⚠ 记录为风险 P2-4 |
| 条目 >256 | 整体 clear | 清空（含刚写入的） | ✔ | ⚠ 记录为风险 P2-4 |

### D. `core/AlarmPolicy.decide`

| 场景 | 期望 reason | 期望动作 | 实际 | 一致 |
| --- | --- | --- | --- | --- |
| master=false | `master_off` | 全 false | 一致 | ✔ |
| source=false | `source_off` | 全 false | 一致 | ✔ |
| master=false 且 source=false | `master_off`（优先级 master > source） | 全 false | 一致 | ✔ |
| 静默命中（23:01） | `quiet_hours` | 全 false | 一致 | ✔ |
| 静默结束时刻 08:00 | `ok` | 按三开关 | 一致 | ✔ |
| master=false + 静默命中 | `master_off`（master > quiet） | 全 false | 一致 | ✔ |
| source=false + 静默命中 | `source_off`（source > quiet） | 全 false | 一致 | ✔ |
| 静默开关关闭 @23:01 | `ok` | 按三开关 | 一致 | ✔ |
| 声开/震关/悬浮开 | `ok` | (T,F,T) | (T,F,T) | ✔ |
| 声关/震开/悬浮关 | `ok` | (F,T,F) | (F,T,F) | ✔ |
| 三开关全关 | `ok` 但三 false | (F,F,F) | (F,F,F)；`notifyHit` 会跳过 | ✔ |
| 默认配置 @10:00 | `ok` | (T,T,T) | (T,T,T) | ✔ |
| `quietStart == quietEnd` | 不静默 → `ok` | — | `ok` | ✔ |

### E. `core/Models`

| 项 | 期望（PRD/架构） | 实际 | 结论 |
| --- | --- | --- | --- |
| `Sources.PKG_LIVE` | `com.taobao.live` | 一致 | ✔ |
| `Sources.PKG_TAOBAO` | `com.taobao.taobao` | 一致 | ✔ |
| `Sources.SELF` | `com.redpacket.alarm`（= applicationId） | 一致 | ✔（硬编码风险见 P2-6） |
| `displayName` | live→点淘、taobao→淘宝、self→红包提醒、其它→原包名 | 一致 | ✔ |
| `isMonitored` | 仅两个来源 true | 一致（self/微信/空串 false） | ✔ |
| `ActionTokens` | SOUND / VIBRATE / HEADS_UP | 一致 | ✔ |
| ActionTokens ↔ UI 文案 | `main_action_sound/vibrate/heads_up`＝提示音/震动/悬浮通知；空列表→「仅记录」 | `HitAdapter.actionsText:86-101` 映射一致 | ✔ |
| `AppConfig` 默认值 | 冷却 15 / 静默 23:00–08:00（关闭）/ 三动作全开 / 两来源全开 | 一致 | ✔ |

---

## 4. 发现的问题（分级）

### P0（编译/功能阻断）

**无。**
（声明：无 JDK，未做真实编译；本结论基于逐行阅读 + 括号/引号平衡 + 资源与 id 双向核对，三者均未发现阻断项。）

### P1（行为偏差 / 需求缺项）

**P1-1 来源开关关闭后仍会 `touchLastNotification(pkg)`，违反主理人裁定①**

- 位置：`AndroidApp/app/src/main/java/com/redpacket/alarm/service/RedPacketListenerService.kt:79`（touch）与 `:84-90`（来源判定）
- 现象：来源开关关闭时，前面的 `repo.touchLastNotification(pkg)`（`:79`）已经执行，因此首页「最近收到通知」会被被关闭来源的通知刷新（例：关掉「手机淘宝」后，淘宝的通知仍会让状态卡显示「14:32:05 淘宝」）。
- 影响面：仅「状态卡最近收到通知」这一行；不产生记录、不计数、不提醒、不写 `hits_json`，不违反 PRD R-03 / R-08。但它与裁定①「来源开关关闭 → 入口直接 return（不匹配/不记录/不 touch last）」的字面要求不一致。
- 修复建议（一行移动）：把 `:84-90` 的来源开关块整体移到 `:78-79` 的 `repo.touchLastNotification(pkg)` **之前**（即紧跟 `:77` 的 `val cfg = repo.load()`），其余顺序不动：

```kotlin
val cfg = repo.load()
// ⑤ 来源开关关闭：入口直接 return（不匹配、不记录、不 touch last）
val sourceEnabled = when (pkg) {
    Sources.PKG_LIVE -> cfg.sourceLive
    Sources.PKG_TAOBAO -> cfg.sourceTaobao
    else -> false
}
if (!sourceEnabled) return
// ⑥ 首页"最近收到通知"（总开关关闭也照常更新）
repo.touchLastNotification(pkg)
// ⑦ 总开关关闭
if (!cfg.masterEnabled) return
```

- 回归验证点：开关关闭的来源 → 首页「最近收到通知」不再变化；开关打开 → 仍照常更新；总开关关闭但来源打开 → 仍更新（裁定②保持）。

**P1-2 「首次启动说明页 / 3 步引导」缺失（PRD R-01 描述项 + §5 可用性）**

- 位置：无对应实现。当前替代路径：`res/layout/activity_main.xml:366-373`（`tvEmptyHits`/`tvStatusTip` 提示文案）+ `MainActivity.applyStatusCard:246-251`（红色状态 + 按钮）+ `ui/AboutActivity.kt`（隐私承诺/权限清单/能力边界）。
- 现象：首次安装启动直接进首页，没有「说明 → 授权 → 设置关键词」的引导页，也没有一次性欢迎弹窗。
- 影响面：**R-01 的验收标准列（未授权红色提示 + 跳转按钮 + 授权后状态变「已授权」）已满足**，缺的是描述列里的「首次启动展示说明页」与 §5「首次启动 3 步引导」。属于体验项，不阻断功能。
- 修复建议（低成本方案，二选一）：
  1. 在 `MainActivity.onCreate` 用 `SharedPreferences` 标记 `first_launch_done`，首次弹一个 `MaterialAlertDialogBuilder`：标题「为什么需要通知使用权」，正文复用 `about_privacy_body` + `about_boundary_body`，按钮「去开启权限」→ `PermissionHelper.openNotificationListenerSettings(this)`。约 20 行。
  2. 或把 `AboutActivity` 复用为引导页，首次启动直接 `startActivity(AboutActivity)` 并在其中加「去开启权限」按钮。
- 优先级建议：若主理人按 R-01 验收标准判定，本项可降级为 P2。

### P2（体验 / lint / 风险提示）

**P2-1 全角空格（U+3000）未纳入 normalize，且 `validateAdd` 用 `isEmpty()` 而非 `isBlank()`**

- 位置：`core/KeywordEngine.kt:24`（`Regex("\\s+")`）、`:44-53`（`normalize`）、`:62`（`if (n.isEmpty())`）
- 根因：JVM 默认 `\s` 只等于 `[ \t\n\x0B\f\r]`，`String.trim()` 只裁 `<= U+0020` 的字符，两者都**不涵盖 U+3000 全角空格**。中文输入法很容易打出全角空格。
- 可复现现象（Python 镜像已验证）：
  1. `normalize("\u3000红包\u3000")` = `"\u3000红包\u3000"` → 用户从聊天/通知里复制带全角空格的「关键词」时，`validateAdd` 的重复校验失效，可加入一条与「红包」近乎相同但**永不命中**的词；
  2. `validateAdd(list, "\u3000")` 返回 `null`（合法）→ 可以存进一条「只有全角空格」的关键词，而它在 `match` 里会把任何含全角空格的正文都判为命中（`nk` 非空 → `contains` 成立）；
  3. Kotlin 的 `String.isBlank()` 是 Unicode 感知的（`Character.isWhitespace('\u3000') == true`），所以这里 `isEmpty()` 与 `isBlank()` 的不一致是**实现内部自相矛盾**。
- 修复建议：

```kotlin
// core/KeywordEngine.kt:24 —— 把全角空格/不间断空格一并折叠
private val WHITESPACE_REGEX: Regex = Regex("[\\s\\u3000\\u00A0]+")

// core/KeywordEngine.kt:62 —— 与 Kotlin isBlank 语义对齐
if (n.isBlank()) return AddError.BLANK
```
  （`trim()` 建议同步改为 `trim { it.isWhitespace() }`，否则折叠后首尾仍可能残留 U+3000。完整写法：`WHITESPACE_REGEX.replace(sb.toString(), " ").trim { it.isWhitespace() }.lowercase(Locale.ROOT)`。）
- 备注：`CoreLogicTest` 无需改（现有断言都不涉及全角空格）；若修了，建议补一条 `assertEquals("红包", KeywordEngine.normalize("\u3000红包\u3000"))`。

**P2-2 Gradle wrapper 不完整，命令行无法构建**

- 位置：`AndroidApp/gradle/wrapper/` 只有 `gradle-wrapper.properties`，缺 `gradlew`、`gradlew.bat`、`gradle/wrapper/gradle-wrapper.jar`。
- 影响：Android Studio 打开工程可以按 `distributionUrl` 自行下载 Gradle 8.7 并 Sync（不依赖 wrapper jar），但终端 `./gradlew assembleDebug` 会直接失败；如果用户按 README 走命令行流程会踩坑。
- 修复建议：在有 JDK 的机器上执行一次 `gradle wrapper --gradle-version 8.7` 生成三件套后提交；或把 README 的构建说明改为「用 Android Studio 打开并 Sync」。

**P2-3 `tilKeyword` 定义了 id 但代码未引用**

- 位置：`res/layout/activity_keywords.xml:23`
- 影响：仅 lint `UnusedIds` 提示；不影响功能（`KeywordsActivity.kt:68` 直接取 `etKeyword`）。
- 修复建议：删掉该 `android:id`，或将来要用时再取。

**P2-4 `CooldownTracker` 两处边界行为（非阻断，但建议记录进注释）**

- 位置：`core/CooldownTracker.kt:29`、`:47`（`now - last < window`）与 `:63-67`（`pruneIfNeeded`）
- 现象：
  1. **系统时钟回拨**（用户改时间 / NTP 校正）时 `now - last` 为负，会被判为「仍在冷却」→ 该 key 在时钟追平前不再提醒（最长等于回拨量）；
  2. 条目数超过 `MAX_ENTRIES=256` 时 `map.clear()` 会把**刚写入**的记录一起清掉，极端场景（256 个不同 pkg+keyword 组合后）冷却态归零，可能多响一次。
- 修复建议（可选）：用 `SystemClock.elapsedRealtime()` 作为冷却时基（不受时钟回拨影响），或把 `pruneIfNeeded` 改成「按时间淘汰超过窗口的条目」而不是整体 clear。当前 `AppConfig.cooldownSeconds` 上限 120s、来源只有 2 个 + 用户自定义词，现实中很难触达 256 条，可作为已知风险接受。

**P2-5 `NotificationManagerCompat.notify` 未做 POST_NOTIFICATIONS 运行时判断（lint 警告级）**

- 位置：`alarm/AlarmNotifier.kt:158`
- 现象：Android 13+ 未授予通知权限时 `notify()` 静默丢弃（不崩溃），但 lint 会报 `NotificationPermission`（MissingPermission 类）警告；若将来开启 `lintOptions { warningsAsErrors = true }` 会构建失败。
- 修复建议：在 `postNotification` 开头加 `if (Build.VERSION.SDK_INT >= 33 && !NotificationManagerCompat.from(app).areNotificationsEnabled()) return`（`PermissionHelper.hasPostNotifications` 已有同款判断可复用/下沉到 core 之外的工具类）。

**P2-6 `Sources.SELF` 硬编码包名，若将来加 `applicationIdSuffix` 会失效（自通知不过滤 → 自激循环风险）**

- 位置：`core/Models.kt:82`、`service/RedPacketListenerService.kt:68`
- 说明：当前 `applicationId == namespace == "com.redpacket.alarm"`，完全正确；但 debug 构建若加 `.debug` 后缀，本 App 的提醒通知将不被识别为自身 → 每次提醒都会再次进入监听回调（虽然会被 `FLAG_GROUP_SUMMARY`/冷却挡住大部分，但会污染「最近收到通知」并浪费 CPU）。
- 修复建议：`handle()` 里改成 `if (pkg == packageName) return`（Service 自带上下文），`Sources.SELF` 仅保留给 UI 展示/测试用。

**P2-7 `AlarmNotifier.cancelAll()` 是死代码（无调用点）**

- 位置：`alarm/AlarmNotifier.kt:96-104`
- 影响：无功能影响；但「总开关关闭 / 清空记录」时旧提醒通知不会被撤掉（PRD 未要求，属可选打磨）。
- 修复建议：在 `MainActivity` 关闭总开关或 `clearHits()` 时调用；或删除该方法以免误导。

**P2-8 关键词以规范化小写形式落库并回显（体验细节）**

- 位置：`core/KeywordEngine.kt:72-73`（`addKeyword` 存 `normalize(input)`）、`ui/KeywordsActivity.kt:107-109`（Toast 用 `normalize(input)`）
- 现象：用户输入 `ABC红包` 会被存成 `abc红包`，列表与 Toast 都显示小写。功能无影响（匹配本身大小写不敏感），但与用户输入不一致。
- 修复建议：`addKeyword` 存 `display = input.trim()`（展示原样），比较时仍用 `normalize`（`validateAdd`/`match`/`remove`/`toggle` 均已按规范化比较，改动安全）。

**P2-9 `isDuplicateContent` 先记账、后被冷却丢弃（行为说明，非缺陷）**

- 位置：`service/RedPacketListenerService.kt:102-110`
- 说明：命中后先把 `title|text` 摘要记入 15s 窗口，再判 `evaluate`；若 `evaluate` 因冷却丢弃，摘要窗口仍被占用 → 同一文案后续即使命中别的关键词也不会单独提醒。这与架构「两层保护」的意图一致，记录备查。

**P2-10 检索到的「观察项」（不计分，供主理人决策）**

- `MainActivity` 状态卡的「监听服务：运行中」依赖同进程静态 `RedPacketListenerService.connected`；若系统单独重启服务进程，静态值可能滞后（代码加了 1s 后复检一次，缓解但不彻底）。
- 静默期命中仍会占用冷却/去重窗口（符合「静默期只记录」的语义，无需改）。
- 首页列表只在 `onResume` 与开关变更时刷新，前台停留期间新命中不会自动冒泡（PRD 未要求实时刷新）。

---

## 5. 未能验证项（全部标记「未验证」）

| 项 | 状态 | 原因 / 说明 |
| --- | --- | --- |
| 真实构建（`assembleDebug`、Kotlin 编译、AAPT 资源编译） | **未验证** | 本机无 JDK / Android SDK / Gradle |
| `./gradlew testDebugUnitTest` 真实运行 `CoreLogicTest.kt` | **未验证**（仅做语义重放，77 条断言一致） | 无 JDK |
| lint（`UnusedIds`、`NotificationPermission`、`Deprecated` 等） | **未验证**（仅静态推断） | 无 JDK |
| 依赖能否解析/下载（需首次联网） | **未验证** | 无 Gradle |
| 真机安装 + 通知使用权授权流程 | **未验证** | 无设备/无 APK |
| 真机震动与提示音（含勿扰/静音模式下的表现） | **未验证** | 无设备 |
| Android 12+ 悬浮通知（Heads-up）是否真的弹出（受用户「悬浮通知」总开关影响） | **未验证** | 无设备 |
| 点淘 / 手机淘宝真实通知字段（`EXTRA_TEXT` 还是 `EXTRA_BIG_TEXT`/`EXTRA_SUB_TEXT`；营销渠道是否被系统折叠导致收不到） | **未验证**（PRD §6 假设 1 已标注需真机） | 无设备 |
| OEM（MIUI/ColorOS/OriginOS）后台限制、电池优化、通知使用权被回收后的重绑行为 | **未验证** | 无设备 |
| 服务被系统回收后首次打开 App 时状态卡时序（`connected` 静态标志） | **未验证** | 需真机复现 |
| 深色模式实际渲染、大字号/长文案截断效果 | **未验证** | 需真机/AS 预览 |
| `NotificationListenerService.onNotificationPosted` 在高频通知（如群消息轰炸）下的耗时（PRD 要求 <100ms） | **未验证** | 需真机 + 性能采样 |
| 铃声选择器 `ACTION_RINGTONE_PICKER` 在某些 OEM 上是否可用 | **未验证** | 需真机 |
| UI 交互/E2E、Monkey 稳定性 | **未验证** | 无设备 |
| P2 需求 R-14（自定义包名）/ R-15（导入导出）/ R-16（重启提示） | **未实现**（非缺陷，PRD 标 P2） | 见 §2.F 表末行 |

---

## 6. 证据脚本与输出记录

三个脚本都放在 `docs/qa/`，**只读工程源码，不修改任何工程文件**。

### 6.1 `verify_core_vectors.py`（核心逻辑镜像验证）

```bash
cd C:/Users/23074/Desktop/抢红包
python docs/qa/verify_core_vectors.py
```

- 输出（尾部）：

```
=== A KeywordEngine ===  (54/54)
=== B QuietHours ===      (34/34)
=== C CooldownTracker === (23/23)
=== D AlarmPolicy ===     (14/14)
=== E Models ===          (20/20)

========================================================================
合计：145 项，PASS 145，FAIL 0
========================================================================
```

- 关键结论文本（脚本内以「↳」注释形式打印）：
  - `normalize 全角空格 U+3000（按源码实际行为）` → 源码未处理，见 P2-1
  - `validateAdd 仅全角空格 → 源码判为合法（非 BLANK）` → 见 P2-1
  - `addKeyword 新词插到列表头部` → PRD 4.2 满足
  - `evaluate 恰好等于冷却窗口 → true（源码用 <，边界放行）`
  - `isDuplicateContent 恰好等于窗口 → false（边界放行）`
  - `时钟回拨时仍判 false` / `257 条目触发整体 clear` → 见 P2-4

- 首轮脚本自身有 3 处断言写错（`removeKeyword` 双向切片、越界 `start` 向量取点、256 修剪期望值），**已自查修正**（属 QA 自修，非源码问题），修正后 145/145。

### 6.2 `verify_static.py`（静态合规/一致性）

```bash
python docs/qa/verify_static.py
```

```
静态检查合计：43 项 → PASS 40 / WARN 2 / FAIL 1

[WARN] S15b  activity_keywords.xml:23 的 `tilKeyword` 未被 KeywordsActivity.kt 引用   → P2-3
[WARN] S22   缺 gradlew / gradlew.bat / gradle-wrapper.jar                          → P2-2
[FAIL] S36   来源开关（:90）判定晚于 touchLastNotification（:79）                   → P1-1
```

### 6.3 `verify_core_test_parity.py`（第 H 项：单测断言 vs 实现）

```bash
python docs/qa/verify_core_test_parity.py
```

```
CoreLogicTest 断言重放：77 条断言，一致 77 条，冲突 0 条
结论：CoreLogicTest 的断言与 core/ 源码语义一致，将来在 Android Studio 里跑不会红
```

覆盖 `CoreLogicTest.kt` 全部 21 个 `@Test` 方法（`normalize_…`、`match_*`、`validateAdd_…`、`addKeyword_…`、`removeAndToggle_…`、`cooldown_*`、`quiet_*`、`policy_*`、`sources_whitelist`），**未发现断言与实现矛盾**。
注：该文件位于 `app/src/test/`，`junit:junit:4.13.2` 已在 `build.gradle.kts:45` 声明，属标准 JUnit4 单测，仅依赖 `core/`（`S1` 已证明 core 无 Android 依赖，故可在 JVM 单测中直接跑）。

### 6.4 额外一次性核对（未落脚本，命令见下）

```bash
# strings.xml 重复名 / 未转义单引号 / 裸百分号 / 占位符连续性
python - <<'PY' ... PY
→ strings count: 102, dups: [], 含未转义单引号: [], 裸百分号: [], 占位符不连续: 无

# getString(R.string.x, ...) 实参个数 ↔ 占位符个数 全量比对
→ getString 实参个数与 strings.xml 占位符全部匹配（0 处不匹配）
```

---

## 7. 给主理人的一句话结论

> 静态证据 265 项：**PASS 262 / WARN 2 / FAIL 1**；**无 P0**；
> 唯一 FAIL 是「来源开关关闭后仍 touch last」（`RedPacketListenerService.kt:79` vs `:90`，一行移动即可修），另有 1 项 P1 需求缺项（首次启动说明页）与 10 条 P2 建议；
> 核心逻辑（关键词匹配/静默时段/冷却去重/动作裁决/模型常量）**145 条向量全绿且与 PRD/架构一致**，`CoreLogicTest` 的 77 条断言与实现无矛盾；
> **路由：Send To Engineer（修 P1-1 + 顺带 P2-1），修完后无需再进第三轮测试**（改动局部、且已有向量与脚本可回归）。

---

## 修复记录（第 1 轮）

> 修复人：software-engineer（寇豆码）　日期：2025-12-23
> 原则：最小改动、不动其他逻辑、不引入新依赖、不改 QA 原文（本节仅为追加）。
> 行号均为**改动后**文件的当前行号。

| # | 对应问题 | 文件 | 行号 | 改动说明 |
| --- | --- | --- | --- | --- |
| 1 | S36 / P1-1（FAIL） | `app/src/main/java/com/redpacket/alarm/service/RedPacketListenerService.kt` | 77–91 | `handle()` 顺序调整为：`cfg = repo.load()` → **来源开关判定（:80–85）并 `if (!sourceEnabled) return`** → `repo.touchLastNotification(pkg)`（:88）→ `if (!cfg.masterEnabled) return`（:91）。来源关闭的包不再刷新「最近收到通知」，也不匹配/不记录/不提醒；总开关关闭时仍更新「最近收到通知」。`AlarmPolicy.decide(cfg, sourceEnabled, minuteOfDay())` 仍传 `sourceEnabled`，其后逻辑未改。 |
| 2 | R-01 / §5 首次启动说明（P1 缺项） | `app/src/main/java/com/redpacket/alarm/data/Prefs.kt` | 33 | 新增 key `FIRST_LAUNCH_DONE = "first_launch_done"`（沿用 `redpacket_alarm_prefs`）。 |
| 3 | 同上 | `app/src/main/java/com/redpacket/alarm/data/ConfigRepository.kt` | 88–108 | 新增 `isFirstLaunchDone()`（:90）与 `@Synchronized markFirstLaunchDone()`（:101），均 try/catch 兜底、失败降级为未完成/忽略。 |
| 4 | 同上 | `app/src/main/java/com/redpacket/alarm/ui/MainActivity.kt` | 18 | 新增 import `com.google.android.material.dialog.MaterialAlertDialogBuilder`（material 1.12.0 内已有类）。 |
| 5 | 同上 | `app/src/main/java/com/redpacket/alarm/ui/MainActivity.kt` | 81 | `onCreate` 末尾调用 `showFirstLaunchGuideIfNeeded(savedInstanceState)`（原有 `requestPostNotificationsIfNeeded()` 仍在 :79，未被破坏）。 |
| 6 | 同上 | `app/src/main/java/com/redpacket/alarm/ui/MainActivity.kt` | 357–395 | 新增 `showFirstLaunchGuideIfNeeded()`：仅当 `savedInstanceState == null` 且 `isFirstLaunchDone()==false` 时弹 `MaterialAlertDialogBuilder`；标题 `main_guide_title`、正文 `main_guide_body`（3 条要点）、正按钮 `main_guide_go`「去开启权限」→ `markFirstLaunchDone()` + `PermissionHelper.openNotificationListenerSettings(this)`、负按钮 `main_guide_later`「稍后」→ 仅 `markFirstLaunchDone()`；`setOnDismissListener` 里调 `refreshUi()` 刷新状态卡。全链路 try/catch。 |
| 7 | 同上（文案进资源） | `app/src/main/res/values/strings.xml` | 49–52 | 新增 `main_guide_title` / `main_guide_body` / `main_guide_go` / `main_guide_later`，代码内无硬编码中文；`\n` 为资源转义，无 `%`/`'` 需转义字符。 |
| 8 | P2-1 规范化加固 | `app/src/main/java/com/redpacket/alarm/core/KeywordEngine.kt` | 24–25 | `WHITESPACE_REGEX` 改为 `Regex("[\\s\\u3000\\u00A0]+")`，把全角空格（U+3000）与不换行空格（U+00A0）也纳入空白折叠。 |
| 9 | P2-1 空判定加固 | `app/src/main/java/com/redpacket/alarm/core/KeywordEngine.kt` | 63 | `validateAdd` 的 `if (n.isEmpty())` → `if (n.isBlank())`（仍然返回 `AddError.BLANK`）。 |
| 10 | P2-1 单测同步 | `app/src/test/java/com/redpacket/alarm/core/CoreLogicTest.kt` | 24–29 | 新增用例 `normalize_collapsesFullWidthSpaceAndNbsp`：`"\u3000红包\u3000\u3000雨\u3000" → "红包 雨"`、`"a\u00A0b" → "a b"`、`validateAdd(空列表, "\u3000\u3000") == BLANK`；`@Test` 总数 21 → 22。原有用例断言未变且仍成立。 |
| 11 | P2 清理（无引用函数） | `app/src/main/java/com/redpacket/alarm/alarm/AlarmNotifier.kt` | 95（原 95–104 已删） | 删除 `cancelAll()`；全工程 grep 确认 0 处调用（仅剩该定义本身），删除后 `Sources` / `NotificationManagerCompat` 仍被 `postNotification` 使用，import 不失效。 |
| 12 | P2 防御性加固 | `app/src/main/java/com/redpacket/alarm/alarm/AlarmNotifier.kt` | 117–124、153 | `postNotification()` 开头先取 `nmc = NotificationManagerCompat.from(app)`，当 `Build.VERSION.SDK_INT >= 33 && !nmc.areNotificationsEnabled()` 时 `L.d("notification skipped: POST_NOTIFICATIONS not granted")` 并 return（此时声音/震动已在同一任务里执行完毕，不受影响）；原 :146 的重复 `val nmc` 已删除，:153 复用同一个实例。 |

**未改（按主理人裁定）**：`tilKeyword` 未使用 id（P2-3）、`Sources.SELF` 硬编码（P2-1 中提及项）、缺 `gradlew`/`gradle-wrapper.jar`（P2-2，README 已写明补齐方式）。

**修复后静态自检（工程师侧，python3 机械检查）**

```
kt files: 20  括号/圆括号/方括号不平衡: 0      （剥离字符串/注释后计数）
xml files: 14 XML 良构错误: 0                  （xml.etree.ElementTree 解析）
R.id 引用 vs 14 个 layout 声明: 仅差 "content"(android.R.id.content, 系统内建) 与 "tilKeyword"(布局侧未用, P2-3 已知)
R.string / @string 引用 vs strings.xml: 双向零差异（无 used-not-defined，无 defined-not-used）
getString 实参个数 vs strings.xml 占位符个数: 0 处不匹配
core/ 下 import android.* 命中数: 0（core 仍为纯 Kotlin）
AlarmNotifier: 无 cancelAll 残留、无重复 nmc 声明、Sources 仍被引用
```

**结论：`IS_PASS: YES`** —— P1-1（FAIL）已修、P1-2 已补、P2-1/P2 三项清理已做；改动局部，未触碰 `AlarmPolicy.decide` 语义、未动 `registerForActivityResult` 与权限申请逻辑、未加依赖。


---

## 第 2 轮回归

> 验证人：software-qa-engineer（Edward / 严过关）　日期：2025-12-23
> 验证对象：工程师「修复记录（第 1 轮）」声称的 7 处改动（逐条打开源码核对行号，**不只信说明**）
> 环境限制不变：无 JDK / Gradle / Android SDK → 仍未做真实编译与 `./gradlew testDebugUnitTest`
> 本节为追加，**上文第 1 轮内容一字未改**（第 1 轮遗留问题会在本节标注处置结果）

### R2.1 第 2 轮统计（原 265 项 → 289 项）

| 组 | 第 1 轮 | 第 2 轮 | 变化说明 |
| --- | --- | --- | --- |
| A 静态合规/一致性（`verify_static.py`） | 43（PASS 40 / WARN 2 / FAIL 1） | **53（PASS 51 / WARN 2 / FAIL 0）** | +10 条 R2-1~R2-10 专项检查；**S36 FAIL → PASS**；WARN 仍为 S15b、S22 两条（按裁定未改） |
| B 核心逻辑镜像向量（`verify_core_vectors.py`） | 145（全 PASS） | **156（全 PASS）** | +11 条：全角空格 U+3000 / NBSP U+00A0 / `isBlank` 语义（A 组 54 → 65） |
| C `CoreLogicTest` 断言重放（`verify_core_test_parity.py`） | 77 条断言 / 21 `@Test` | **80 条断言 / 22 `@Test`** | +3 条（新增 `normalize_collapsesFullWidthSpaceAndNbsp`） |
| **合计** | **265（PASS 262 / WARN 2 / FAIL 1）** | **289（PASS 287 / WARN 2 / FAIL 0）** | 新增 24 项检查 |

### R2.2 工程师 7 处改动逐条独立核实（打开源码对行号）

| # | 声称的改动 | 核实结果 | 证据（当前行号） | 备注 |
| --- | --- | --- | --- | --- |
| 1 | `RedPacketListenerService.kt`：来源判定 → `touchLastNotification` → master | **成立** | `:77 val cfg = repo.load()`；`:80-84 val sourceEnabled = when(pkg)`；`:85 if (!sourceEnabled) return`；`:88 repo.touchLastNotification(pkg)`；`:91 if (!cfg.masterEnabled) return`；`:114 AlarmPolicy.decide(cfg, sourceEnabled, minuteOfDay())` | 顺序 **source(85) < touch(88) < master(91)**，`S36` 由 FAIL 转 PASS；`when` 的 `else -> false` **不可达**（`:70 !Sources.isMonitored(pkg)` 已挡），不会误伤 `com.taobao.live` / `com.taobao.taobao`；`decide` 仍以 `sourceEnabled` 入参，其后逻辑未动（`S35`/`S38` PASS） |
| 2 | `Prefs.kt:33` + `ConfigRepository` 两个新方法 | **成立** | `Prefs.kt:33 const val FIRST_LAUNCH_DONE = "first_launch_done"`；`ConfigRepository.kt:90-96 isFirstLaunchDone()`、`:99-107 @Synchronized markFirstLaunchDone()` | 均 try/catch、失败降级（读 false / 写忽略）；key 落在既有 `redpacket_alarm_prefs`，与 `HITS`/`CONFIG` 不冲突 |
| 3 | `MainActivity.kt`：首启引导 | **成立** | `:18 import ...MaterialAlertDialogBuilder`；`:81 showFirstLaunchGuideIfNeeded(savedInstanceState)`（在 `onCreate` 的 try 内、`refreshUi()` :78 与 `requestPostNotificationsIfNeeded()` :79 之后）；`:357-395` 方法体（KDoc 357，`fun` 361） | `:363 if (savedInstanceState != null) return`（配置变更重建不重复弹）、`:364 if (repo.isFirstLaunchDone()) return`（一次性）、正按钮 `markFirstLaunchDone()`+`openNotificationListenerSettings(this)`、负按钮仅 `markFirstLaunchDone()`、`setOnDismissListener { refreshUi() }`；**无 NPE 风险**（`repo` 在 :71 已初始化；`refreshUi()` 为普通成员调用且被 try/catch 包住）。`MaterialAlertDialogBuilder` 在 material 1.12.0 中确为该全限定名；本工程主题 `Theme.Material3.DayNight.NoActionBar` 满足其 Material 主题校验 |
| 4 | `strings.xml:49-52` 4 条 `main_guide_*` | **成立** | `strings.xml:49-52`；代码引用点 `MainActivity.kt:366/367/368/375` | 4 条均存在且**全部被引用**（`S12` 无冗余仍 PASS）；无未转义 `'`、无裸 `%`；正文用 `\n` 分 3 行，合法 |
| 5 | `KeywordEngine.kt`：正则 + `isBlank()` | **成立** | `:25 Regex("[\\s\\u3000\\u00A0]+")`；`:63 if (n.isBlank()) return AddError.BLANK` | 旧 `if (n.isEmpty()) return AddError.BLANK` 已不存在（脚本断言）；`trim()` 未改但**已足够**：正则先把 U+3000/U+00A0 折成半角空格，`trim()` 即可裁掉首尾 |
| 6 | `CoreLogicTest.kt:24-29` 新增用例，`@Test` 21→22 | **成立** | `CoreLogicTest.kt:24-29`；`@Test` 计数 = **22** | 3 条断言逐条重放**全部成立**（`"\\u3000红包\\u3000\\u3000雨\\u3000"→"红包 雨"`、`"a\\u00A0b"→"a b"`、`validateAdd(空列表,"\\u3000\\u3000")==BLANK`）；原 21 个用例断言未变且仍成立 |
| 7 | `AlarmNotifier.kt`：删 `cancelAll()`、`postNotification` 权限前置、`nmc` 复用 | **成立** | `cancelAll` 全工程 grep = **0 处**；`postNotification` `:117-158`：`:119 val nmc`（**全函数仅 1 次声明**）、`:121 SDK_INT>=33 && !nmc.areNotificationsEnabled()` → `L.d` + `return`、`:153 nmc.notify(...)`；`buildIntent` `:168-200` 未变 | 无重复声明/未定义；`NotificationManagerCompat`（:119）与 `Sources`（:126）仍在使用，删除 `cancelAll` 后无失效 import；**提前 return 不影响声音/震动**（`notifyHit` 顺序为 `SoundPlayer.play` → `vibrate()` → `postNotification()`，`:77-85`） |

### R2.3 第 2 轮静态专项检查（`verify_static.py` 新增 R2-1 ~ R2-10，全部 PASS）

| # | 检查项 | 结果 | 证据 |
| --- | --- | --- | --- |
| R2-1 | 来源判定块（`when` + `else -> false` + `if (!sourceEnabled) return`）在 `touchLastNotification` 之前 | PASS | `RedPacketListenerService.kt:77/80-84/85/88` |
| R2-2 | `AlarmPolicy.decide` 仍传 `sourceEnabled`（静默分支不会误伤） | PASS | 同上 `:114` |
| R2-3 | 引导方法：import 齐全 + `savedInstanceState` 守卫 + 一次性 + `MaterialAlertDialogBuilder` + `onDismiss` 刷新 | PASS | `MainActivity.kt:18, 361-395` |
| R2-4 | 引导在 `onCreate` 的 try 块内、`refreshUi`/权限申请之后调用 | PASS | `MainActivity.kt:67-83`（调用点 :81） |
| R2-5 | `PKeys.FIRST_LAUNCH_DONE` + `isFirstLaunchDone/markFirstLaunchDone`（`@Synchronized` + try/catch） | PASS | `Prefs.kt:33`；`ConfigRepository.kt:90-96, 99-107` |
| R2-6 | `cancelAll()` 已删除且全工程 0 引用 | PASS | grep = 0 |
| R2-7 | `postNotification`：`nmc` 单次声明、权限判断在 `notify` 之前、复用同一实例 | PASS | `AlarmNotifier.kt:119 / 121 / 153` |
| R2-8 | `KeywordEngine`：正则含 `\u3000\u00A0`；`validateAdd` 用 `isBlank()`（旧写法已消失） | PASS | `KeywordEngine.kt:25, 63` |
| R2-9 | `CoreLogicTest` 新增用例存在，`@Test` = 22 | PASS | `CoreLogicTest.kt:24-29` |
| R2-10 | 4 条 `main_guide_*` 已定义且全部被代码引用 | PASS | `strings.xml:49-52`；`MainActivity.kt:366/367/368/375` |
| （沿用）S17 | 20 个 Kotlin 文件括号/引号粗平衡 | PASS | 0 问题 |
| （沿用）S16 | 14 个 XML 全部良构 | PASS | ElementTree 0 错误 |
| （沿用）S11/S12/S13/S14 | 资源引用双向一致、无冗余/无缺失 | PASS | 缺失 0；`strings` 现有 106 条，全部被引用 |
| （沿用）S15/S15b | `R.id` 双向（代码→布局 PASS；布局→代码 WARN：`tilKeyword`） | PASS / **WARN** | 工程师按裁定未动（P2-3） |
| （沿用）S1/S2/S8/S9 | core 无 android import、Manifest 无 INTERNET 等、全工程无网络/点击/无障碍 API | PASS | 与第 1 轮一致，未被本轮改动影响 |
| （沿用）S22 | Gradle wrapper 三件套 | **WARN** | 按裁定未补（P2-2），README 已说明用 Android Studio Sync |

### R2.4 核心逻辑向量回归（全角空格 / NBSP / `isBlank` 语义）

镜像已按**新版 Kotlin 源码**同步三处：正则 `[\s\u3000\u00A0]+`、`isBlank()` 的 Kotlin/JVM 语义（`Character.isWhitespace() || Character.isSpaceChar()`，即 Java 空白集 ∪ 全部 Zs/Zl/Zp），其余不变。

| 场景 | 第 1 轮实际 | 第 2 轮实际 | 与 Kotlin 源码一致 | 符合 PRD |
| --- | --- | --- | --- | --- |
| `normalize("\u3000红包\u3000")` | `\u3000红包\u3000`（缺陷） | **`红包`** | ✔ | ✔ 已修 |
| `normalize("\u3000红包\u3000\u3000雨\u3000")` | — | **`红包 雨`**（与新增单测一致） | ✔ | ✔ |
| `normalize("a\u00A0b")` | — | **`a b`** | ✔ | ✔ |
| `normalize("a\u3000 \u00a0b\t\u3000c")` | — | **`a b c`** | ✔ | ✔ |
| `normalize("\u00A0\u00A0红包\u00A0")` | — | **`红包`** | ✔ | ✔ |
| `validateAdd(lst, "\u3000")` | `null`（可存入非法词） | **`BLANK`** | ✔ | ✔ 已修 |
| `validateAdd(lst, "\u00A0")` | — | **`BLANK`** | ✔ | ✔ |
| `validateAdd(lst, "\u2003")`（EM SPACE） | — | **`BLANK`**（`isBlank` 认 Zs，比仅改正则更强） | ✔ | ✔ |
| `validateAdd([], "\u3000\u3000")` | — | **`BLANK`**（与新增单测一致） | ✔ | ✔ |
| `validateAdd(lst=["红包"], "\u3000红包\u3000")` | `null`（**绕过重复校验**） | **`DUPLICATE`** | ✔ | ✔ 已修 |
| `match` 标题 `"\u3000限时红包\u3000"` | hit | **hit** | ✔ | ✔ |
| `match` 正文 `"限时\u00A0红包"` | hit | **hit** | ✔ | ✔ |
| `addKeyword(before, "\u3000秒杀\u3000")[0].text` | — | **`秒杀`** | ✔ | ✔ |
| `normalize("\u2003x")`（EM SPACE 在词内） | — | `\u2003x`（**仍不折叠**） | ✔ | ⚠ 残留边界，见 OBS-4 |

其余 145 条（首轮全部向量）**回归通过**，逐条结果与第 1 轮一致（关键词匹配顺序/`primaryKeyword`、静默跨午夜边界、冷却与去重边界、`AlarmPolicy` 优先级、`Sources`/`ActionTokens`/默认 10 词）。

### R2.5 修复后的处置结果（对照第 1 轮问题清单）

| 第 1 轮问题 | 状态 | 说明 |
| --- | --- | --- |
| **P1-1** 来源关闭仍 touch last（S36 FAIL） | **已修复并回归通过** | S36 PASS、S35 PASS、R2-1/R2-2 PASS |
| **P1-2** 首次启动说明页缺失 | **已修复（实现方式为一次性 AlertDialog 引导，非独立页面）** | 满足 R-01 描述中的「说明页/为什么需要」+ §5「3 步引导」的前两步（说明 → 授权）；第 3 步「设置关键词」仍靠首页关键词入口，属可接受降级。R2-3/R2-4/R2-5/R2-10 PASS |
| **P2-1** 全角空格 / `isEmpty` | **已修复** | R2-8 PASS；对应向量 6 条已由「缺陷」转为「符合 PRD」；`CoreLogicTest` 已补用例 |
| **P2-2** gradle wrapper 三件套 | 保留（WARN） | 按裁定未改，README 写明用 Android Studio Sync |
| **P2-3** `tilKeyword` 未使用 id | 保留（WARN） | 按裁定未改，仅 lint 提示 |
| **P2-4** CooldownTracker 时钟回拨 / 256 整体 clear | 保留（设计取舍） | 未改，仍为可接受风险（同第 1 轮结论） |
| **P2-5** `notify()` 无运行期权限判断 | **已修复** | R2-7 PASS；提前 return 不影响声音/震动（`notifyHit` 顺序） |
| **P2-6** `Sources.SELF` 硬编码包名 | 保留 | 按裁定未改；当前 `applicationId` 无后缀，无实际风险 |
| **P2-7** `cancelAll()` 死代码 | **已删除** | R2-6 PASS（全工程 0 引用） |
| **P2-8** 关键词存小写回显 | 保留 | 未改（体验细节，不影响功能） |
| **P2-9** isDuplicateContent 先记账 | 保留（行为说明） | 未改，与架构一致 |
| **P2-10** 观察项 | 保留 | 未改 |

### R2.6 第 2 轮新增观察项（均不阻断，仅登记）

| 编号 | 现象 | 位置 | 建议 |
| --- | --- | --- | --- |
| OBS-1 | Android 13+ 首启时 `requestPostNotificationsIfNeeded()`（:79）与引导 `show()`（:81）紧邻触发 → 系统通知权限弹窗与应用引导弹窗**可能同时出现**（观感问题，不崩溃，也不影响后续流程） | `MainActivity.kt:79,81` | 后续可把引导延后到 `postNotificationsLauncher` 回调里，或 `handler.postDelayed` 触发 |
| OBS-2 | 引导用的是普通 `AlertDialog`（非 `DialogFragment`）：横竖屏切换时对话框随 Activity 重建消失，而 `savedInstanceState != null` 守卫会阻止再次弹 → 需下次冷启才看到（`markFirstLaunchDone` 未写） | `MainActivity.kt:361-395` | 后续如需完美，改 `DialogFragment` 或把「已展示」与「已确认」分开记 |
| OBS-3 | 用户点对话框外部 / 返回键关闭 → 不写 `markFirstLaunchDone` → 下次启动再弹 | 同上 | 可接受（用户未确认），如不想重复可在 `onDismissListener` 里也标记 |
| OBS-4 | `normalize` 仍未折叠其它 Unicode 空白（U+2000–U+200A、U+202F、U+205F）；因 `validateAdd` 已用 `isBlank()`，**「纯此类空白」已被拦住**，残留仅「词内含这类空格」时匹配不到（概率极低） | `KeywordEngine.kt:25` | 可不改；若要彻底，用 `Char.isWhitespace()` 逐字符折叠 |
| OBS-5 | `S15b`（`tilKeyword`）与 `S22`（wrapper 三件套）两个 WARN 仍在 | 见 R2.3 | 按主理人裁定保留，交付后可随手处理 |

### R2.7 第 2 轮证据脚本执行记录

```bash
cd C:/Users/23074/Desktop/抢红包
python docs/qa/verify_core_vectors.py       # → 156 项，PASS 156，FAIL 0（exit 0）
python docs/qa/verify_static.py             # → 53 项，PASS 51 / WARN 2 / FAIL 0
python docs/qa/verify_core_test_parity.py   # → 80 条断言，一致 80，冲突 0
```

- `verify_core_vectors.py` 分组：A KeywordEngine **65/65**、B QuietHours 34/34、C CooldownTracker 23/23、D AlarmPolicy 14/14、E Models 20/20。
- 脚本自身的两处**转义失误**已自查修正（R2-8 正则字符串需 `\\\\` 才能匹配 Kotlin 源码里的双反斜杠；R2-9 需 raw string 才能匹配源码里的字面 `\u3000`）——属 QA 脚本问题，非源码问题（修正前 R2-8/R2-9 误报 FAIL）。

### R2.8 第 2 轮结论（最终路由）

> **第 2 轮 289 项检查：PASS 287 / WARN 2 / FAIL 0；P0 无。**
> 第 1 轮的 1 个 P1（S36）已修复并通过回归；P1-2 与 P2-1 / P2-5 / P2-7 已修；其余 P2 / 观察项按裁定保留，均不阻断。
> **路由判定：NoOne（全通过，放行）。** 无需第 3 轮。
>
> **仍未验证**（与第 1 轮 §5 相同，另加 2 条）：
> 真实编译 / `./gradlew testDebugUnitTest` / lint（无 JDK）；
> 首启引导在 Android 13+ 上与系统权限弹窗叠加的真机观感（OBS-1/OBS-2）；
> `MaterialAlertDialogBuilder` 在本工程主题下的真机样式；
> 真机链路、OEM 差异、点淘真实通知字段、静默/悬浮/提示音实际表现等（详见 §5）。
