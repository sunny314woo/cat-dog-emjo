# iPhone 自定义贴纸 App 首版需求与详细设计

2026-12-01 · v1.4 评审稿 · 适用于 My Pet Stickers

首发同时支持猫、狗和人物，已由产品负责人于 2026-12-01 确认。用户上传 1–3 张有权使用的同一主体原照，选一个个性化画风，得到九个不同表情。第一次可以任选两张，在 iMessage 的贴纸入口发送。喜欢这套作品的用户可以购买一套额度，解锁眼前这九张。首版成功的证据是另一台 iPhone 收到用户选中的透明贴纸，并且付款、换机和退款后仍能解释每一张贴纸的归属。

## 1. 首版范围与产品决定

| 项目 | 本稿建议采用的规格 |
|---|---|
| 平台与市场 | iPhone 主 App 和随包安装的 Messages 扩展。先按 iOS 17 及以上设计，验证最低支持系统与当前系统。按负责人决定，首发排除中国大陆 App Store。美国为当前准备地区，其他可售地区在提交前确认。 |
| 界面语言 | 首版支持简体中文、繁体中文和英文，默认跟随系统或用户为此 App 指定的语言。在任何已选的可售地区都提供这三种语言。后续语言沿用同一套字符串目录。 |
| 制作 | 开始时选择「猫狗」或「人物」。每次制作一只猫、一只狗或一个人。1–3 张同一主体原照 → 该主体的一张个性化四风格母图 → 选择其中一张 → 原照、单张参考和九项动作生成一张九宫格。沿用候选风格库，记录当次四项，选定后锁定。首版新作品默认无字。界面、错误及 VoiceOver 描述按用户语言显示。历史作品保留原配字。 |
| 身份与体验 | 看样例免登录。开始制作前验证邮箱，网页与 App 共用一次免费体验，人物和猫狗共用资格。首次成套后看九张保护预览，任选两张确认领取，之后可以重复使用这两张。允许直接解锁整套。 |
| 收费 | App 首发可重复购买 1、2 或 3 套消耗型额度，美元起价 $10.00。1 套可新做一份九张或解锁一份已完成作品。购买额度无到期日。单张多种尺寸只计一次。App 展示 StoreKit 的本地化价格。 |
| 使用与找回 | App 内查看作品、单张系统分享、下载已获权贴纸到本机。Messages 扩展默认展示最近一份已缓存作品，可以按作品切换。换机验证同一邮箱后可重新下载仍可交付的已购作品。 |
| 后续候选 | 动画、订阅、首次折扣、贴纸搜索、WhatsApp 整套导入和自定义键盘。H5 的既有权益和交付规则按原合同处理。 |

**产品范围与待评审项。** ① 双入口已经确认。首版提供简体中文、繁体中文和英文。静态无字和先按美国市场准备仍是设计默认值。② 建议首发可找回网站已购作品，网页未用套数继续按渠道显示。跨端消费单独决定，详见第 6 节。③ 建议已购成品在账号正常且作品仍保留时支持重新下载，具体云端保留期限、服务结束时的导出安排及售价须在对外销售前定稿。这些是设计默认值，仓库的 10 月已确认规则继续适用于已有订单。[原有作品与额度规则](ORDER_WORKS_2026-10-19.md) · [10 月 App 讨论稿](../reviews/APPLE_APP_PLAN_2026-10-26.md)

## 2. 四个 GitHub 项目分别学什么

以下链接固定到本次阅读的提交。前三个项目提供客户端设计参考。Apple 的 Python 库适合后端作为依赖引入，实施时选受支持的发布版并核对安全更新。

### polymorpher/sticker：主 App 写，Messages 扩展读

`StickerStore` 通过 App Group 找共享目录，先原子写贴纸，再写带版本的清单。扩展在 `willBecomeActive` 重新读库，按本地文件 URL 和本地化描述构造 `MSSticker`。它还在抽屉取得实际尺寸后重载网格，处理首次打开空白的问题。跨进程通知只告诉读者重新加载。**本项目借鉴写入顺序、刷新时机和原生网格。** 通知无需携带照片、邮箱或文件内容。[共享库写入](https://github.com/polymorpher/sticker/blob/945ed78dc2f624485cd62de87a4a7664200c4452/stickerize/StickerizeKit/Sources/StickerizeKit/StickerStore.swift#L309-L342) · [扩展激活与布局](https://github.com/polymorpher/sticker/blob/945ed78dc2f624485cd62de87a4a7664200c4452/stickerize/MessagesExtension/MessagesViewController.swift#L76-L143) · [跨进程变更通知](https://github.com/polymorpher/sticker/blob/945ed78dc2f624485cd62de87a4a7664200c4452/stickerize/StickerizeKit/Sources/StickerizeKit/StickerChangeObserver.swift)

原项目允许共享目录不可用时落到本地目录，清单丢失时也可以从图片重建。我们的库有免费两张、付费九张和多账户。共享容器配置失败时，主 App 应明确显示「iMessage 贴纸库暂不可用」，清单损坏时从当前账户的服务器授权重建。磁盘上发现的图片不能自行成为可发送项目。首版采用 Messages 会话入口。系统跨应用贴纸面板属于单独的宿主模式。仓库未发现明确的项目代码许可证，按行为独立实现。[容器选择](https://github.com/polymorpher/sticker/blob/945ed78dc2f624485cd62de87a4a7664200c4452/stickerize/StickerizeKit/Sources/StickerizeKit/StickerStore.swift#L189-L210) · [示例的展示模式](https://github.com/polymorpher/sticker/blob/945ed78dc2f624485cd62de87a4a7664200c4452/stickerize/Config/Messages-Info.plist) · [Apple 展示模式说明](https://developer.apple.com/documentation/messages/adding-sticker-packs-and-imessage-apps-to-the-system-stickers-app-messages-camera-and-facetime)

### Fluffcorn/ios-sticker-packs-app：作品顺序与无障碍描述

它从配置读取包与贴纸顺序，从应用包定位图片，给每张贴纸传本地化描述，再交给系统浏览器。主控制器负责切换分类及显示尺寸。**本项目用作品 ID 作分类，用服务器格位 1–9 排序**，免费选第 2、8 张，扩展就按 2、8 展示，解锁后回到完整 1–9。描述写动作语义，供 VoiceOver 朗读。源项目用固定素材，我们的文件来自有权限的本机下载。首版固定中号，省去尺寸滑杆。原代码标示 MIT，美术另标 CC BY-NC-ND，商用版本使用自己的图片和样例。[读取顺序和构造贴纸](https://github.com/Fluffcorn/ios-sticker-packs-app/blob/0a1b20c2bacfb7646fbbaca653db8ce9302a3c44/MessagesExtension/FluffcornStickerBrowserViewController.m#L41-L170) · [分类控制器](https://github.com/Fluffcorn/ios-sticker-packs-app/blob/0a1b20c2bacfb7646fbbaca653db8ce9302a3c44/MessagesExtension/MessagesViewController.m#L396-L430) · [代码许可证](https://github.com/Fluffcorn/ios-sticker-packs-app/blob/0a1b20c2bacfb7646fbbaca653db8ce9302a3c44/LICENSE.txt) · [美术授权](https://github.com/Fluffcorn/ios-sticker-packs-app/blob/0a1b20c2bacfb7646fbbaca653db8ce9302a3c44/README.md#L116-L122)

### WhatsApp/stickers：按目标应用单独导出

官方 iOS 示例把规格、贴纸、整套打包和交接分别处理。静态贴纸 512×512、每张至多 100 KiB，托盘图 96×96、至多 50 KiB，每包 3–30 张。导入时把包标识、名称、发布者、托盘图与贴纸序列化，通过限时、本机剪贴板交给 WhatsApp。方法成功返回只表示发起交接，用户仍需在 WhatsApp 确认。**免费两张不足一包。完整九张才适合后续做一键导入。** 本轮只给成品保留独立格式、字节数和顺序元数据。第二期再验证现有 WebP、包图标、目标 App 安装状态及真实接收，普通分享与整套导入分开呈现。[数量和大小限制](https://github.com/WhatsApp/stickers/blob/06144a1f6077bbb346e1230032fc4e0bce996d03/iOS/WAStickersThirdParty/Limits.swift#L12-L24) · [整套组装](https://github.com/WhatsApp/stickers/blob/06144a1f6077bbb346e1230032fc4e0bce996d03/iOS/WAStickersThirdParty/StickerPack.swift#L235-L270) · [iOS 交接](https://github.com/WhatsApp/stickers/blob/06144a1f6077bbb346e1230032fc4e0bce996d03/iOS/WAStickersThirdParty/Interoperability.swift#L20-L55) · [源码许可](https://github.com/WhatsApp/stickers/blob/06144a1f6077bbb346e1230032fc4e0bce996d03/LICENSE)

### apple/app-store-server-library-python：服务端验证，业务端记账

`SignedDataVerifier` 接收 Apple 根证书、环境、Bundle ID 等配置。生产构造器要求数字 App Apple ID。交易验签会检查 Bundle ID 和环境，通知验签还会核对相应的应用身份。交易模型提供 `transactionId`、`productId`、`appAccountToken` 等字段。API 客户端可查交易、历史通知并发送测试通知。**本项目复用官方验证器和查询客户端**。另由 FastAPI 核对商品、账户与退款状态，用 MySQL 记录谁买了一套、是否已用、用于哪份作品。验过外层通知后，涉及权益的内层签名交易也要独立验证。[签名验证器](https://github.com/apple/app-store-server-library-python/blob/e5ffded5c978668fdc1a0bba1c747c7a8017fd80/appstoreserverlibrary/signed_data_verifier.py#L29-L121) · [交易字段](https://github.com/apple/app-store-server-library-python/blob/e5ffded5c978668fdc1a0bba1c747c7a8017fd80/appstoreserverlibrary/models/JWSTransactionDecodedPayload.py) · [官方 API 客户端](https://github.com/apple/app-store-server-library-python/blob/e5ffded5c978668fdc1a0bba1c747c7a8017fd80/appstoreserverlibrary/api_client.py) · [通知类型](https://github.com/apple/app-store-server-library-python/blob/e5ffded5c978668fdc1a0bba1c747c7a8017fd80/appstoreserverlibrary/models/NotificationTypeV2.py) · [MIT 许可](https://github.com/apple/app-store-server-library-python/blob/e5ffded5c978668fdc1a0bba1c747c7a8017fd80/LICENSE.txt)

## 3. 现有项目怎样接上

本地和远端 main 上一轮核对均为 `7153c9f`。工作区另有风格、人物、场景和 GIF 实验。12 月 1 日公开检查中，线上 H5 使用已提交的 app.js，API 的 `pack_prompt_version` 是 `v0.9-human-silhouette`，缺少 H5 检查的 `order_workflow=work_bound_packs_v1`。当日当前工作区 demo 回归为 Python 104 项、JS 10 项通过。它们说明现有本地行为，生产订单与原生扩展仍需独立验收。[前端解锁判断](../../app.js) · [API 能力声明](../../server/main.py) · [部署和验收记录](../ai-handoff/claude-code-codex-2026-11-19.md)

| 模块 | 下一轮实施方式 |
|---|---|
| 新 iOS 客户端 | 拟在本仓库独立的 `ios/` 放两个 Xcode target。SwiftUI 主 App 管选图、会话、制作、作品和 StoreKit 2。UIKit／Messages 扩展负责浏览、选择和发送。两个 target 只共享清单模型、本地文件读取及账户切换信号。 |
| FastAPI／MySQL | 保留独立服务与 pymysql 原生 SQL。复用任务、归属判断、两张领取、套数预留与结算。先给 App 单独声明能力，避免根据网页 Paddle 配置推断 App 能否购买。授权仍以服务端为准。[业务与权益](../../server/service.py) · [原生 SQL 存储](../../server/store.py) |
| 图像处理 | 保留原照、选中风格、rembg、完整主体分离和 512 PNG 母版链路。服务端为已授权格位派生 408 PNG，原子缓存。旧作从尚存母版派生。文件缺失进入售后。当前母图截边检查仅测试模式启用，进入正式路径前要用授权样本校验误拒率。[图像导出](../../server/imaging.py) · [主体分离](../../server/slicing.py) |
| 上线基线 | 以明确提交和必要改动组装测试版本，先在独立测试环境验收旧作余额解锁、重复请求、退款与文件归属。上线时核对公网能力和完整路径。现有本机 image-test 会跳过登录与结账，只用于单独看图。 |
| 外部依赖 | 手机仅接自有 HTTPS API 与 Apple StoreKit。模型密钥、Apple 服务端私钥和邮件凭据只在服务端。原型直接读取本机的授权成品。真实生图阶段再选满足目标地区、延迟、保留条款与成本要求的供应商。 |

## 4. 页面、动作与异常状态

| 页面或入口 | 核心交互 | 中断、失败或空状态 |
|---|---|---|
| 首页／作品库 | 入口为「制作一套」「我的贴纸」。展示有使用权的样例、成品长什么样、在哪里发。已登录用户优先看到正在制作和最近作品。 | 样例可本地看。已缓存作品在离线时可浏览。远端首次同步失败保留重试。 |
| 制作对象、邮箱与选图 | 先选「猫狗」或「人物」，再使用现有邮箱验证码登录。用系统选图器选 1–3 张，预览与移除。纠正 HEIC 方向、转 JPEG、清除 EXIF，服务端再验证大小和解码像素。选择前说明单一主体，合照先裁出目标。 | 只选择了部分可读取图片时列出失败张数并允许替换。切换邮箱后重新读取该账号的免费资格与作品。 |
| 上传确认 | 显示接收照片的具体 AI 服务、用途和保留说明，取得明确同意后才开始上传。额外校准自愿且默认关闭，首版可省去该入口。 | 拒绝 AI 分享仍可看样例与本机贴纸。供应商变化涉及新接收方时重新告知并确认。 |
| 四种风格／制作中 | 显示本次原照生成的人物或猫狗四风格。选择其一后确认「制作九张」，相同选择重复提交回到已有任务。展示排队、生图、处理三个阶段。 | 进入后台保存作品 ID。重开先查服务端。预览允许在可取消阶段放弃。过期删除原照，重新制作需再选原照。 |
| 九张结果 | 展示九张保护预览。免费资格可点选两张，确认前显示格位，确认后固定。整套已解锁则显示九张可使用项。支持浅色／深色预览、下载进度和重试。 | 下载中断只补缺的文件。旧作品若源资产缺失，给出作品编号与支持入口，避免再次收费。 |
| 购买与用套 | 有余额直接「用 1 套解锁这份作品」。无余额可买 1、2 或 3 套，显示 Apple 当地价格。到账后回到同一作品，确认使用 1 套完成解锁。新制作开始前显示会预留 1 套。 | Ask to Buy／待确认显示处理状态，取消回到作品。商品加载失败保留免费领取、已购使用与重试入口。 |
| Messages 贴纸入口 | 最近作品优先，按格位展示合法缓存。使用系统贴纸交互，配当前语言的无障碍描述。主 App 中给出从 Messages 找到入口的简短指引。 | 无作品、未下载、共享容器不可用分别给出对应提示。退出或换号立即刷新。 |
| 设置／支持 | 提供同步作品与余额、退出、删除单份作品、删除账号、举报生成结果、联系支持和隐私政策。 | 删除前说明云端作品、余额、下载副本和已发送副本各自的处理方式。提供处理状态或支持编号。 |

**一个贯穿验收的例子。** 用户用两张猫照选了第 3 个画风。九宫格完成后，领取格位 2 和 8，Messages 出现两张。购买 1 套后，余额为 1。在这份作品点使用后余额为 0，扩展出现同一作品的九张。第 2、8 张与领取时来自同一母版，期间模型调用数仍为两次。若另一台设备已解锁该作，新到账的一套留给下一次制作。

## 5. 接口、状态和文件交付

下表是拟议接口合同。路径相对 `/sticker/api`。能向后兼容的改动沿用原路由，App 专用能力走新增路由。路由名称供实现时对齐，表中的新增项尚未部署。

| 操作 | 接口与服务端责任 |
|---|---|
| 启动与登录 | 复用 `POST /auth/code`、`/auth/verify`、`/auth/logout` 和 `GET /me`。主 App 使用独立、可撤销的 HTTPS 会话，首版可让 URLSession 沿用 Cookie 协议。登录时更新会话凭证、退出时服务端失效。扩展无需账户凭证。新增 `GET /mobile/config` 返回支持的流程、可售商品 ID、同意文本版本及资产规格。 |
| 创建与恢复制作 | 复用 `POST /style-previews`。请求包含原照、`request_id`、配图选项、AI 服务与披露版本。新增明确的 `subject_type`（`pet` 或 `human`），服务端按类型选风格和动作。服务端存同意时间、接收方、用途，校准另记。原生请求按稳定账户与请求 ID 去重，相同输入返回同一作品，不同输入返回 409。当前代码使用会话加请求 ID，须兼容旧 H5 请求。客户端在发请求前保存 ID。拟增 `GET /generation-requests/{request_id}`，在当前登录账户下找回作品 ID。 |
| 查状态与选图 | 复用 `GET /generations/{id}`、`GET /style-previews/{id}/{index}`、`POST /generations/{id}/style`、`DELETE /style-previews/{id}`。风格 ID 以本次返回为准。领取沿用 `POST /generations/{id}/claim`，服务端同一事务固定两个不同格位。 |
| 贴纸库与文件 | 为 `GET /account/history` 增加稳定游标或另设移动端分页，按创建时间和 ID 排序，保留旧 H5 响应。新增 `GET /generations/{id}/stickers` 返回作品版本和**可使用**格位的清单。保护预览与正式下载分别提供。扩展 `GET /files/{id}/{name}` 支持 408 PNG，每次下载重新判断作品归属及格位权限。 |
| 购买与使用 | 新增 `POST /apple/transactions` 接收 StoreKit 的签名交易，向当前账户返回持久入账状态与余额。新增 `POST /webhooks/apple` 接收 Apple V2 通知。使用 1 套沿用 `POST /generations/{id}/unlock`，明确余额的支付来源和作品目标。详情见第 6 节。 |
| 删除与支持 | 拟增 `DELETE /generations/{id}`、`DELETE /account` 和可查询的删除处理状态，删号需近期重新验证。原 `DELETE /generations/{id}/calibration` 仅处理校准。沿用并扩展 `POST /generations/{id}/feedback` 作为作品举报入口，提供工单编号。 |

**制作状态。** `PREVIEW_QUEUED → PREVIEW_GENERATING → STYLE_READY → QUEUED → GENERATING → PROCESSING → READY`。`CANCELLED`、`EXPIRED`、`FAILED` 各有用户提示及是否返还套数的结果。前台查询未结束任务，离开页面停止轮询，恢复时重新查同一 ID。临时断网只重试查询或带原请求 ID 的操作。会话失效重新验证后接回原作，余额不足返回购买或使用已有权益的选择，选项冲突刷新状态，已过期要求重新选照，达到预览限额显示下一次可用时间。上游已经接单但响应丢失时，先核实已有输出或请求记录。无法核实则进入明确的失败／人工处理状态。免费和付费预览均记录模型调用和取消成本。频控独立于额度返还。[现有状态和失败恢复](../../server/service.py)

**下载合同。** 每次返回 `work_id`、`asset_version`、`entitlement_revision` 和有序的 `items`。每项有 `cell`、`variant`、`width`、`height`、`bytes`、`sha256`、认证下载路径及无障碍描述。建议 iMessage 文件为 408×408 RGBA PNG，保留半透明边缘，编码后严格小于 500,000 字节。超限先优化编码，再按质量阈值评估。无法合格则标记本格待处理。服务端先做完整九张的可交付检查，再开放该作品付费解锁。旧作检查以既有母版和权属为依据。[Apple 文件规范](https://developer.apple.com/documentation/messages/mssticker/init%28contentsoffileurl%3Alocalizeddescription%3A%29) · [现有文件授权](../../server/service.py)

**设备缓存。** 主 App 是共享库唯一写入方。按账号 UUID／作品 ID／资产版本放文件，先下载到临时区，核对哈希、解码及大小，再原子发布清单。两张升级为九张期间仍可使用原两张。九张全部就绪后才显示「九张已下载」。账户、资产或权益版本变化都会使旧下载失效。退出先切断活动账号、清内存并通知扩展，再删除该账户缓存。扩展激活、收到变更及提供贴纸项时重读有效状态。离线可选已缓存素材。消息送达由网络和 Messages 决定。退款联网同步后撤下对应文件，已经发给朋友的消息和已主动导出的副本由持有人控制。

## 6. 账户、内购与兼容

**身份迁移。** 现状为会话签名与邮箱键共用密钥。本稿建议保留历史记录 ID，给每个用户添加不可变 UUID 和独立的邮箱查找映射，用该 UUID 作 `appAccountToken`。先在测试数据副本校验一对一映射、试用标记、订单数和各来源额度，再让邮箱登录优先查新索引，旧记录兼容读取。同一事务创建映射并处理并发注册。切换完成且对账一致后才安排会话密钥轮换。换邮箱、Apple 隐藏邮箱或 Apple 商店账号均不能仅凭相似字符串合并。[现有登录与用户创建](../../server/service.py)

**最小购买流程。** App 内只配置「加 1 套」这一个 Apple 商品。主 App 保存正在浏览的作品 ID 供到账后返回。用户点「用 1 套」才绑定作品。这个额外点选明确了钱买到什么，也消除了购买通知先到时猜测目标作品的问题。

1. StoreKit 返回商品及当地价格后才可购买。主 App 在启动时监听交易更新、补处理未完成交易，购买时传当前账户 `appAccountToken`。用户取消或处于 pending 均不增加余额。
2. 客户端向服务端提交签名交易。服务端验证证书链、签名、Bundle ID、销售环境、商品、签名数量、交易标识、账户归属及撤销状态。最小版只发起单件购买，对已收款的异常数量或归属缺失记录核验任务。Sandbox 与 Production 账本隔离。
3. 同一数据库事务写 Apple 交易、账户订单和来源 grant。唯一键取 `apple + 环境 + transactionId`。重复请求返回原结果。服务端确认已可靠入账后 StoreKit 才 `finish()`。服务端超时或 App 被杀时，重开后补交原交易。账户 B 收到 A 的待处理交易时保留原归属并引导切回正确账户。
4. 用套事务检查目标作品、全部可交付文件和可用来源。已解锁返回原结果。有余额则扣 1、写用途和来源、授予作品并排队原有交付。新制作先预留，成功结算，技术失败或允许的预览取消只返还一次。邮箱投递失败时，用户仍能在 App 取得有权使用的下载。
5. 通知以环境和 `notificationUUID` 去重，验签并可靠入队后才应答。已验签交易可先于客户端入账。迟到的客户端确认同一条记录。退款可能先于成交消息，应保存撤销状态，后到成交不得重新发放。`REFUND` 撤销相应未用额度或该来源授予的使用权，保留原有免费格位和其他有效来源。`REFUND_REVERSED` 对账后恢复对应权益。已在途制作遇退款，最终提交前核验来源。无法自动解释的情况标记核验。漏通知按历史补查。对消耗信息请求按当期 Apple 同意要求处理。[Apple 交易状态](https://developer.apple.com/documentation/storekit/transaction) · [Apple 通知类型](https://developer.apple.com/documentation/appstoreservernotifications/notificationtype)

**存储粒度。** 现有 MySQL 在 `emjo_records` 用 `(bucket, record_id)` 作主键，短事务用互斥行串行。首版可增加账户映射、Apple 交易、Apple 通知、AI 同意和删除任务几类记录，复用 `orders`、`grants`、`grant_uses`、`jobs`。交易记录至少存环境、交易 ID、商品、数量、账户 UUID、订单 ID、状态及签名时间。金额和币种来自已核实交易信息。通知保存可重试所需的最少信息，保存期限随隐私策略。验签联网、模型调用和图像编码均在数据库锁外执行。消费时在锁内再核对状态与来源，客户端不能指定任意渠道来绕过额度规则。[数据结构](../../server/schema.sql) · [数据库事务](../../server/store.py)

**网页老用户。** 建议首版可同步同邮箱的已购旧作品、有权使用的免费格位和试用状态。对网页买的未用额度，本稿的首发默认是分别显示「网页可用」「App 可用」，Apple 购买入 App，网页既有额度可继续在原购买渠道使用。实施前核对是否采用跨端共用，以及相应商品在首发地区的 IAP 配置和审核说明。必须同时改网页与 App 的余额统计、预留、选择 grant 和退款处理。现有代码会汇总本人全部有效 grant，单改界面会扣错来源。旧订单缺字段时按可追溯订单／赠送关系回填。来源无法确认时保留旧账和可核验入口。若批准跨端共用，只改服务器可用来源规则，历史支付来源与使用记录继续保留。Apple 入账的额度即使跨端消费暂缓，也可在 App 内用于新制作和旧作解锁。H5 已解锁的旧作品按作品权属共享。已有零元合法完成订单同样保有作品权益。[Apple 多平台服务规则 条款 3.1.3(b)](https://developer.apple.com/app-store/review/guidelines/#multiplatform-services) · [既有解锁与额度来源](../../server/service.py)

## 7. 质量、隐私与上架材料

- **图像验收。** 建议分批验收 12 组有使用权的猫狗照片与 12 组获授权的人物照片，首批先试猫、狗和人物各一份。猫狗覆盖黑白毛、长毛、细尾与近照。人物覆盖不同肤色、脸型和发质、眼镜、浅色衣物、头颈近照与半身。每组记录四风格、最终九张、成功／返还、用时和两阶段实际成本。九张要能看出同一主体、动作明显区分、非指定眨眼双眼协调。浅／深背景检查断耳、误删白毛和底色残留。单组发现明显破损即记失败。猫、狗、人物分别记录通过数及失败类别。人物另核对本人辨识度、年龄感、肤色、手势和衣物轮廓，两个入口均通过再提交首发。普通图片发送、Mac 微信 PNG 与 iMessage 原生贴纸分别验收。[既有质量标准](QUALITY_REVISION_2026-10-18.md)
- **成本与售价。** 同时记录预览后放弃、免费领取后未付、技术失败和成功付费。用试点期总生成及处理成本除以同期已成交且未退款套数，连同 Apple 实际佣金、退款和存储一起测算。免费用户同样产生两阶段成本。定价和预览限额采用试点数据，首次试点设经负责人确认的模型预算。[Apple 会员与费率](https://developer.apple.com/programs/whats-included)
- **照片、内容和删除。** 人物可上传本人或经授权者的照片，涉及儿童沿用监护人操作的说明。上传前说明实际 AI 接收方和用途，独立处理额外校准同意。应用和商店提供隐私政策、数据披露与支持地址。允许举报不当生成结果，制作链设置适用的输入／输出过滤、运营处理及封禁滥用账户的能力。原照保留至两阶段完成、取消或到期。异常中断进入可重试清理队列。作品删除撤销授权与分享链接，刷新设备缓存。删号撤销会话、终止在途交付并清理相关个人数据，依法须保留的最少财务记录隔离。删号后迟到的交易进入售后队列。重注册取得新 UUID，旧购买不得自动绑定新账户。备份到期与模型方保留期须按实际能力写入政策。此前约 30 天清理仍属计划，不能当成现况或借此批量处理历史作品。[Apple 审核指南 条款 1.2、条款 5.1](https://developer.apple.com/app-store/review/guidelines/) · [账户删除](https://developer.apple.com/help/app-review/guideline-reference/5-1-1-account-deletion/)
- **提交准备。** 在自有开发者团队下配置主 App 和扩展标识、相同 App Group、签名与商品。按商店页面选用的语言准备截图、实际发送的演示说明、审核可用账号和测试样例、支持网址、隐私披露，以及说明持续可用的测试后端。Sandbox、TestFlight、正式环境分别验证。首个消耗型内购随 App 版本一同送审。在 App Store Connect 明确选择可售地区，并核对内购地区及协议。[地区选择](https://developer.apple.com/help/app-store-connect/manage-your-apps-availability/manage-availability-for-your-app-on-the-app-store) · [首个内购提交](https://developer.apple.com/help/app-store-connect/manage-submissions-to-app-review/submit-an-in-app-purchase)

## 8. 最小开发顺序与交付证据

| 顺序 | 这一轮具体做什么 | 通过后再进入下一轮的证据 |
|---|---|---|
| 1 · iMessage 真机原型 | 准备两台可互发 iMessage 的 iPhone、可签 App Group 的开发团队、两张授权贴纸和一组九张样例。在独立 iOS 工程接通主 App、共享目录和 Messages 扩展。用本机样例模拟从 2 张升级到 9 张。 | 两台设备的发送／接收记录，含系统版本、文件尺寸和字节数。深浅背景、扩展重开、离线读库、共享清单损坏、模拟换账号均符合第 5 节。可独立开始，不依赖后端发布、真实付款或付费生图。 |
| 2 · 接真实制作与账户 | 在测试环境选定可追溯后台版本，补稳定身份、幂等请求、同意、试用限制、截边验收及文件授权。接原生照片、风格、任务恢复、两张领取和作品清单。用猫、狗和人物的授权原照分别跑完整两阶段。 | 三类主体各有从选照到对方收到贴纸的记录，并覆盖 HEIC 输入。免费第 3 张正式文件取不到。关 App 再开仍为同一任务。不同邮箱试用和缓存隔离。新旧账户、旧已购作品、超过 30 条历史均能正确读取。 |
| 3 · 接一套 Apple 内购 | 配置一个 Sandbox 商品、验签、核验队列、来源账和用套。跑通第 4 节的猫照例子，以及退款、断网、App 被杀、通知先到、交易重复、换机、旧作再次点解锁。 | 同一笔交易只加 1，目标作品最多用 1，新制作失败只还 1。给出订单、可用／预留／已用和作品的前后对账。测试订单与正式账隔离，原九张资产版本可核对。 |
| 4 · TestFlight 与上架 | 完成删号／作品删除、源图和备份清理验证、三种首发语言的界面文案、支持与举报处理、真实质量成本抽样。小范围 TestFlight 验收后提交约定地区。 | 可演示删除后老链接和设备库失效、迟到交易进入核验、重装找回与实际双机接收。附测试反馈、样本质量表、隐私披露与首个 IAP 的审核材料。 |

**发布与退回。** 测试环境与正式应用按交易环境隔离。先发布向后兼容的 API，再用服务端能力配置开放移动端新制作和销售。出现严重问题时可暂停新的制作／购买入口，继续处理已支付交易、退款和已购下载。按订单和作品 ID 对账。数据库迁移先在脱敏副本演练并验证备份恢复。现有 H5 已购包可下载、有效零元订单、网页余额和交付邮件属于发布回归范围。

**现在可准备的材料。** 猫狗和人物均已确定首发。评审仍需确定其他可售地区和旧余额的使用范围。售价和云端保留承诺可以在试点数据出来后、正式收费前确定。技术原型所需材料为一个可签名的开发团队、两台测试 iPhone 和可使用的透明贴纸。已有 Xcode 27 可用于起步。会员、真机签名、模型服务的具体保留条款和真实生成样本质量还要在相应阶段核实。

## 9. 第一阶段工作单：在两台 iPhone 之间发送同一份作品

**本阶段要回答的问题。** 在发送方 iPhone 的「信息」会话里点「＋」，打开本 App 的扩展，能否立即找到刚领取的两张贴纸，并让接收方看到透明效果？扩展拟采用 `MSMessagesAppPresentationContextMessages`。如果产品最终要把作品放进系统键盘的「贴纸」面板，应另验 `media` 模式。Apple 说明同时声明两个模式时，贴纸只在 media 模式呈现。原型的引导文字、录屏和验收均按实际入口命名。[Apple 展示模式说明](https://developer.apple.com/documentation/messages/adding-sticker-packs-and-imessage-apps-to-the-system-stickers-app-messages-camera-and-facetime)

### 可用于开工的本地基线

| 已实际核对 | 结果及用途 |
|---|---|
| 工具链 | 本机完整 Xcode 为 27.0，含 iPhoneOS 和 Simulator 27.0 SDK。已列出的 iOS 模拟器运行时是 26.3.1 和 26.5。系统默认开发目录指向 Command Line Tools，已用单次命令的 `DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer` 成功读取完整工具链。可在现有模拟器验证布局和生命周期。双机收发及签名留待设备阶段。 |
| 猫样例 | 仓库的猫九宫格为 1254×1254 RGBA。用现有 `prepare_pack` 导出无字 512 PNG，再用 Pillow 12.1.0 的 LANCZOS 缩放并优化 PNG 编码。9 张均为 408×408 RGBA，每张 159,660–215,208 字节，四条最外缘的 alpha 都为 0，也都保留了半透明像素。第 2 张 175,848 字节，第 8 张 167,038 字节。用这份仓库样例作内部技术验证，商店展示素材另核使用权。[猫九宫格](../../assets/cat-grid.png) · [现有导出](../../server/imaging.py) |
| 狗样例 | 仓库狗图为 1536×1024，现有导出器按方形九宫格约束拒绝它。保留为宽图输入的反例，第一阶段直接使用上面的猫样例。[狗样例](../../assets/dog-grid.png) |
| 当前后端的两张与九张 | 在独立临时 demo 中选择第 3 个画风并领取第 2、8 张。两张 512 PNG 下载成功，其余七张返回 403，改领另一组返回 409。注入 1 套测试额度后，连续两次请求解锁，结果为已用 1、余额 0，九张均可下载，第 2、8 张与解锁前逐字节相同。另一条无归属会话读取返回 404。这一结果覆盖本地权益逻辑；Apple 交易和设备端发送各有后续验收。 |

### 原型应该怎样操作

主 App 的调试构建只需一张作品详情页。首次打开显示一份猫作品和九张预览，点第 2、8 张后按「领取这两张」，成功后显示「2 张可在信息中使用」。测试人员可在调试菜单模拟整套已解锁或切到空账户。扩展调试版和主 App 指向同一 App Group。共享目录仅发布当前阶段可用的正式 PNG，九张预览放在主 App 的展示区域。调试切换入口只进入内部构建。

| 顺序 | 操作 | 通过条件与记录 |
|---|---|---|
| 1. 初装与领取 | 在发送方安装原型，首次打开扩展，再回主 App 领取第 2、8 张。 | 初次是可理解的空状态。领取后重开扩展直接出现两张，无需手动拖动抽屉才看见。记录系统版本、构建号和清单中的格位。 |
| 2. 双机收发 | 接收方先保持未安装原型。发送方从「信息 → ＋ → 本 App」选第 2 张并发送，再将第 8 张拖到已有消息气泡。 | 分别在发送方与接收方查看独立消息和贴在气泡上的效果。记录能否接收、边缘是否透明、是否出现白框；用浅色和深色外观各检查一次。接收侧结果以实机记录为准。 |
| 3. 从两张到整套 | 模拟解锁，先中断一次文件拷贝，再完整发布九张。 | 中断时扩展仍显示已完整发布的两张。完成后按 1–9 排序，第 2、8 张的文件哈希与领取时一致，再发一张新解锁项验证更新确实生效。 |
| 4. 重开与离线 | 结束主 App，重新打开扩展。暂时让测试手机离线后再打开已缓存作品，随后恢复联网。 | 本机可选到原有贴纸，恢复网络后做实际收发。分别记录本机可用性和对方收达状态。 |
| 5. 切号与旧下载 | A 的扩展已打开、A 的下载尚在进行时，在主 App 切到空账户 B，再完成 A 的旧下载并回到扩展。 | B 的活动清单为空，A 的旧任务无法发布。扩展重新激活时清空已有缩略图，B 无法从本扩展选取 A 的贴纸。已发出的历史消息仍由会话持有人控制。 |
| 6. 缺文件与损坏 | 移走一张已列入清单的文件，再把测试清单改为不可解析。 | 缺失文件跳过并给出回主 App 修复的提示。清单损坏时扩展展示不可用状态，主 App 按本地模拟授权重建。恢复后重新统计 2 张或 9 张，不能通过扫描散落 PNG 增加可用数量。 |

**交付证据。** 保存一段从领取到对方收到的双机记录、一张两次发布前后的格位／文件哈希表，以及中断、切号和清单损坏三项的结果。记录只使用测试会话，避开真实联系人和私聊内容。若出现白框，先核对发送入口、接收设备及该格文件哈希，再判断问题来自编码、共享库还是 Messages 显示。双机发送通过后，才有依据把「可在 iMessage 使用」写入对外卖点。

**设备与签名准备。** 开发阶段可先在模拟器运行主 App 和扩展。双机验收时，发送方需要能安装开发构建的 iPhone，以及能为主 App 和扩展配置同一 App Group 的开发团队。接收方只需能与发送方正常互发 iMessage 的 iPhone。阶段一无需配置商店售价或支付协议。[Apple App Groups 配置](https://developer.apple.com/documentation/xcode/configuring-app-groups)

## 10. 第二阶段工作单：猫狗和人物的真实制作与断点恢复

**完成演示。** 以三个独立测试账号，分别为一只猫、一只狗和一个获授权的人制作一套。用户先选制作对象和原照，看到该主体的四张个性化预览，选一张完成九宫格，再领取两张并到信息里发送。第四次演示用同一账号从猫狗切到人物，确认作品分别保存，免费资格与余额遵循同一账户规则。

### 制作对象与九张表情

| 用户选择 | 制作要求 | 验收时看什么 |
|---|---|---|
| 猫狗 | 使用猫狗风格目录，选中的四个候选随作品保存。主参考决定毛色、耳型、眼神和原照可见的构图。根据物种设计动作。 | 小尺寸仍认得这只宠物。深浅底色均无断耳、断尾、白毛被挖空。头颈近照不会凭空长出一对前爪。 |
| 人物 | 首发建议用现有社交九表情。四种候选为柔光人像插画、都市动画、3D 漫剧、复古彩漫。第一张原照定人物身份，自然美化保留脸型、肤色、眉眼关系、发际线、年龄感及已有穿戴。 | 本人或授权评审者能辨认同一人。九张有表情与视角变化，眼镜、白衣和发梢完整。头颈近照靠头姿和五官表达。有上半身时才按可见范围画简单手势。 |

人物社交套当前的九项语义依次为「哈喽、笑死了、爱你、抱抱、谢谢你、震惊、委屈了、好耶、晚安」。各语言界面和 VoiceOver 按**这份作品保存的格位语义**生成描述。猫狗与人物可共享同一个作品库和支付商品。只保存作品 ID 与格位而丢失动作版本，会让后续历史贴纸的描述错位。[人物画风与动作](../../server/human_prompts.py) · [社交九项语义](../../server/scene_packs.py)

**现有能力与拟改入口。** 常规提示词已经含人物规则。专用人物四风格和社交九张位于当前工作区的本地测试分支逻辑。`server/human_prompts.py` 尚未纳入当前提交。此次用 1、2、3 张原照数量分别组合四种人物画风，12 组提示词检查全部通过，每组包含九项动作和唯一选中画风。该检查覆盖文字组装。正式双入口和真实人像质量均待验证。[目录与提示词](../../server/catalog.py) · [制作与模式判断](../../server/service.py)

实施时由正式移动端配置返回支持的主体、各自的风格目录和许可版本。移动端显式传 `pet` 或 `human`。现有接口在常规模式下拒绝显式主体参数，须扩展正式请求合同，并保留旧 H5 省略字段时的解释。将人物动作和风格从测试模式单独接入正式登录、额度和文件授权流程。创建作品时冻结主体、动作、四个风格 ID、供应商和模板版本。两组之间切换后，已经生成的风格仍属于原作品，新来源输入需要新作品。两个入口同时进入首发验收。

### 上传与数据恢复

1. **选照片。** 用系统选择器选 1–3 张同一主体静态照片，用户可指定主参考、调整顺序和裁剪。iPhone 在本地按方向解码 HEIC／JPEG 等可读取静态照片，先等 iCloud 资源可用，再导出最长边至多 2048 像素的无 EXIF JPEG。超高像素原照先按目标尺寸解码，避免整张展开。API 当前接受 JPEG／PNG／WebP，像素上限 4,000 万、每张至多 15 MiB。服务端仍执行独立校验。选图、调整裁剪或拒绝提交均不占免费次数。[现有校验](../../server/imaging.py) · [后端限制](../../server/settings.py) · [Apple PhotosPicker](https://developer.apple.com/documentation/photosui/photospicker) · [按原图方向变换](https://developer.apple.com/documentation/imageio/kcgimagesourcecreatethumbnailwithtransform)
2. **提交。** 用户核对主体、接收照片的 AI 服务和用途后点「生成四种画风」。App 先在当前账户保存一个请求 ID、选项和用于本次重试的标准化临时文件，再上传一次。服务器按稳定账号与请求 ID 原子登记，指纹包含主体、照片顺序、配饰等生成选项和同意版本。首个已接受请求完成登记后才允许工作进程调用模型。取得作品 ID 或确认取消后清理设备暂存文件，失效草稿也要清理。
3. **丢失响应。** 已有作品 ID 时直接查询进度。只有请求 ID 时先调用拟增的 `GET /generation-requests/{request_id}`，同一邮箱重新验证后仍可查询。确认尚无记录且临时文件可用时，携带原 ID 和相同文件重发。即使两次请求交错提交，也只生成一个任务。若文件已丢失，先从账户恢复活动作品，再让用户重选原照。切换到其他账号时关闭旧请求与页面。
4. **选择与领取。** 选择第 3 个风格后，无论客户端发几次相同确认，第二阶段只使用原照和第 3 张参考。结果页分别呈现九张保护预览、已选格位和可发送文件。一次确认两张，断网重开读取同一选择。模型失败时告诉用户资格或预留套数的处理结果。贴纸已经生成但下载失败时只重试取文件。

### 本轮验证与实施验收

| 场景 | 本地实际结果 | 开发后的通过条件 |
|---|---|---|
| 同一会话重复上传 | 同照片、同选项、同请求 ID 返回同一作品。改选项再用相同 ID 返回 409。 | 同邮箱重新登录也能命中同一记录，主体或输入变化明确提示新建。 |
| 首次上传响应丢失，再用新会话登录原邮箱 | 重传相同请求时，已有任务进行中，当前接口返回 409 且响应未给原作品 ID。按已知 ID 可读，账户历史也能找到这项活动任务。 | App 凭已保存的请求 ID 找回原作品。在手指重复点击、换会话和杀进程三种情况下都只占用一次体验或额度。 |
| 选风格时网络重试 | 两个同邮箱会话重复确认风格 3，模拟提供商最终只收到一次成品调用。输入逐字节对应标准化原照与第 3 张风格参考。试图改成另一个风格返回 409。 | 在该机制上分别跑动物和人物真实样本，保留每阶段的调用次数、耗时和成品质量记录。 |
| 成品与恢复 | 成功后临时目录中的上传原照已清理，两会话读到同一作品，确认相同的两张可以重试。两阶段、保留与移动导出专项回归共 23 项通过。 | 当前账号从已领取项派生 408 PNG，另一账户看不到。断网恢复、取消／失败返还、原照清理与真机发送需在两类主体上分别验证。 |

质量试点的第一批只需各一份有权使用的猫照、狗照和人像。先看实际四风格和九张成品，再根据失败样本扩充到第 7 节建议的规模。每次真实试点把模型供应商、费用和素材用途记入记录。已删除的原照片需要重新取得授权原件，历史贴纸只用于发送和兼容测试。

## 11. 第一阶段原型实测（2026-12-01）

[打开 Xcode 工程](../../ios/MyPetStickers.xcodeproj)。选择 `MyPetStickers` scheme、iPhone 模拟器和 Debug 构建，运行后在九格中选两张，再点 **领取贴纸（已选 2/2 张）**（英文为 **Claim 2 of 2**）。进入「信息」的一条 iMessage 会话，点 **＋**，向上滑菜单找到 **我的贴纸**（繁体为 **我的貼圖**，英文为 **My Pet Stickers**）。右上角调试菜单提供模拟整套解锁和切换 A／B 账号。工程最低版本设为 iOS 17，本轮实际运行环境是 iPhone 17 Pro 模拟器、iOS 26.5。

| 检查 | 实际观察 |
|---|---|
| 初装与领取 | 系统加号菜单列出了扩展。初装打开时看到领取提示。主 App 领取第 2、8 张后，重新打开同一个抽屉，直接出现对应的两张。 |
| 解锁同一作品 | 调试解锁后九张按格位排列。逐格核对完整 SHA-256，第 2、8 张与免费时逐字节一致。关闭主 App 后，已打开的扩展仍能浏览九张。展开抽屉，在浅色与深色外观下都能看见背景透过猫的外轮廓。 |
| 切换与恢复 | 从有九张的 A 切到空账号 B 后，重新打开系统抽屉只出现领取提示。界面测试另覆盖切回 A 恢复九张，以及领取后重启主 App 保留两张。 |
| 缺文件与损坏 | 在专用模拟器移走第 2 张后，已打开的扩展只留下第 8 张并提示修复。破坏活动清单后，扩展清空贴纸并提示同步。重开主 App 重建的两项与原清单哈希一致。测试还在九张发布到一半时注入写盘错误，原两张和旧清单均可读。 |

四项 XCTest 和一项主 App 界面测试通过。复核材料保存在本机：[测试结果](../../test-results/ios-prototype/phase-one.xcresult) · [两张与九张的哈希表](../../test-results/ios-prototype/two-and-nine.csv) · [系统抽屉两张](../../test-results/ios-prototype/messages-two.png) · [九张深色外观](../../test-results/ios-prototype/messages-nine-dark.png)。这些文件位于仓库已忽略的测试结果目录。

**下一次验收。** 使用开发团队签名，为主 App 与扩展配置同一 App Group。发送方在 iPhone 上领取两张，接收方先不安装本 App。按第 9 节分别发送独立贴纸、拖贴到气泡，记录收发两侧的浅／深色效果，再离线重开已缓存的作品。通过后进入第 10 节，分别用授权的猫、狗和人物原照验收真实制作，随后再接 StoreKit。猫样例内置九张正式 PNG 便于重复测试；真实作品应由服务器按当前账号授权下载。正式登录、跨账号的异步下载隔离和 Apple 交易均属于后续实施。

**真机安装预检（2026-12-01）。** Xcode 27.0 已用 iPhoneOS SDK 构建 Debug 主 App 和内嵌的 Messages 扩展，两者均为 arm64，最低系统为 iOS 17，产物声明了相同的 App Group。此次构建关闭了签名。随后启用正常签名，两个 target 均因尚未指定开发团队而停止。Mac 上有两个开发团队的有效证书，设备清单中可用的实体 iPhone 为 0。下次由负责人指定开发团队并接入发送机，再验证签名、安装与双机收发。

**发送端真机安装（2026-12-01）。** 按负责人指定使用 Baby Player 的开发团队（尾号 V483）。发送方 iPhone 14 Pro 已配对并开启开发者模式，主 App 与 Messages 扩展通过开发签名，两份描述文件均包含测试设备及相同的 App Group。Debug 原型已安装，并从手机的已安装应用清单核实。双机发送、气泡贴附和接收端透明效果待实际操作验收。

**语言验收（构建 2）。** 主 App 与「信息」扩展共用英文、简体中文、繁体中文的字符串目录。三个语言版本覆盖作品页、领取数量、扩展空状态与修复提示、调试菜单和九张贴纸的无障碍描述。已有贴纸按显示时的语言读取描述。模拟器分别验证了三种语言的领取流程；已在 iPhone 14 Pro 上覆盖安装，并核实第 5、6 张的清单和哈希与更新前一致。

**发送端空白抽屉排查（构建 3）。** iPhone 14 Pro 实际反馈为点开小猫后没有看到已领取的贴纸。直接从真机共享目录读到第 5、6 张，均为 408×408 RGBA，文件与清单哈希及内置样例完全一致。将同一份清单和 PNG 放到 iPhone 14 Pro／iOS 26.3.1 模拟器，旧版也能显示两张，真机空白原因仍待确认。构建 3 改为直接布局系统贴纸网格，在面板显示后再读库，并在内部调试版记录最近一次贴纸数量、网格尺寸和取图数量。新版已覆盖安装到发送机，原领取记录保持一致。相同系统模拟器已核实[两张均显示](../../test-results/ios-prototype/26.3.1-build3-drawer.png)，且轻点第 5 张后可见[输入框中的待发送贴纸](../../test-results/ios-prototype/26.3.1-build3-draft.png)。真机显示、插入和接收端收达分别记录。

**最小本地回归：领取后进入待发送草稿。** 在有系统自带两条虚构会话的 iPhone 模拟器上，单独运行 `StickerUITests/StickerFlowTests/testClaimedStickersAppearInMessagesAndEnterAnUnsentDraft` 即可。测试从主 App 领取第 5、6 张，进入原生「信息」扩展核对两张，轻点第 5 张并核对输入框里的具名贴纸附件，最后移除该附件。本轮 iOS 26.3.1 连续两次通过，耗时约 28 秒和 27 秒，两次都执行到了草稿断言。[本机测试报告](../../test-results/ios-prototype/messages-draft-local-2026-12-01.xcresult)

**真机空白原因及复测（2026-12-01，构建 3）。** iPhone 14 Pro（iOS 26.3.1）上，从「信息 → ＋ → 我的贴纸」打开时，系统两次报告 `PlugInKit Code=4: no such plugin (uuid not found)`，扩展进程 ID 为 0。「信息」当时引用的扩展目录与手机上当前安装的 App 目录不同。完全退出并重新启动「信息」，确认进程已更换后，在同一构建复测通过。20:57 从「＋」进入贴纸面板，真机可访问性树中有第 5 张「小猫眼里含着泪」和第 6 张「小猫举着爪子跃起」。轻点第 5 张后在待发送框确认贴纸附件，随后点移除。复测后的共享清单包含第 1 至 9 张，扩展报告已加载并请求全部 9 张。此次验收到发送端草稿；双机收发和拖贴气泡另行验收。

## 12. 构建 4 · 用自己的照片制作

首页进入「制作」，可按同一邮箱查看作品历史。「样例」保留原来的猫贴纸。「已存贴纸」可离线查看已授权作品、切换预览底色并分享透明 PNG。「信息」优先打开最近加入的一份作品，多份已存作品可在面板顶部切换。主 App 与扩展按当前语言读取作品自己的表情描述。

制作步骤为邮箱验证码登录 → 猫狗或人物 → 选 1–3 张同一主体照片 → 调整主参考、移除或裁剪 → 确认配字、配饰及照片接收方 → 生成个性化四风格 → 选一种制作九张 → 确认领取两张。新作品默认无字、开启小配饰。验证码登录、历史、风格与领取沿用 H5 服务端规则。App 用独立 Cookie。待上传请求在本机加密保护的文件中保存，经服务器确认后清理；断网重试复用原请求 ID。支持取消未确认的四风格、查看制作状态及按作品提交质量反馈。

已缓存作品按 API 环境和邮箱隔离。登录恢复、回到前台及手工同步时，主 App 向服务端逐份核对已缓存格位。确认权利减少时移除相应内容，暂时断网时保留已验证缓存。新文件核对尺寸、字节数及 SHA-256 后才写入共享库。当前原生配置关闭购买和付费额度消费；同邮箱已经解锁的服务器作品可在权利和资产仍有效时再次下载。

**在开发机运行。** 模拟器可使用绑定本机回环地址的 FastAPI 演示服务和 Debug 环境变量 `EMJO_API_BASE_URL`。真机通过同一 Wi-Fi 连接 Mac 上的配对 HTTPS 服务。以下命令在仓库根目录执行。默认的 `--provider demo` 返回固定样图，不使用模型额度。指定 `openai` 或 `volcengine` 后，接口按选择的供应商处理用户确认上传的照片；本地测试邮箱显示测试验证码。真实模型与展示样图使用独立的数据目录。

```sh
python3 tools/run_ios_studio.py --host "$(ipconfig getifaddr en0)" --provider openai
```

启动器读取本机已有的图像测试配置，确认抠图模型可用，再输出 Debug 构建使用的 xcconfig 路径。配对凭据、证书和测试作品保存在 Git 已忽略的本机目录。构建时把该路径传给 `xcodebuild -xcconfig`，然后覆盖安装到发送机。Mac 和 iPhone 需要能在局域网互访，首次连接按系统提示允许本地网络。Mac 地址或证书更换后，用新配置重新安装。Release 仅连接正式 HTTPS API。

**本轮证据。** 本机后端分别跑通猫狗与人物的四风格、九格与授权导出。iPhone 14 Pro 模拟器从系统相册选取合成夹具，选择人物与第 3 种风格，领取第 5、6 张。待发送框报告 `Sticker: Thank you`，对应当前作品的「谢谢你」，测试结束后移除。此轮使用固定演示母图。另用普通 RGB 合成九宫格经过本机 rembg 和 ONNX 实际导出九张 408 透明 PNG。真实原照的模型相似度和两机收发效果仍需各自验收。

**交付状态。** 构建 4 已用与 Baby Player 相同的团队签名并覆盖安装至 iPhone 14 Pro，九张旧样例的共享清单与哈希保持一致。Debug 和 Release 均已构建，后端 111 项及 iOS 9 项自动测试通过。模拟器中运行的原生客户端已与配对 HTTPS 服务成功通信。新制作流程的真机网络权限、真实照片相似度与 Apple 内购另行验收。查看[本机 iOS 测试报告](../../test-results/ios-studio/build-4.xcresult)、[动态作品面板](../../test-results/ios-studio/simulator-messages.png)和[插入后的草稿](../../test-results/ios-studio/simulator-owned-draft.png)。

## 13. 构建 5 的本机账号、模拟交易和交付

iPhone 测试版连接独立的 Mac App 服务。账号、作品、订单、套数、测试邮箱和 OpenAI 设置写入本项目忽略的 `.local-data/ios-studio-openai/`。本轮沿用 H5 的业务口径和部分服务端代码，存储与会话独立。Release 需要显式配置独立的 HTTPS API。线上主机和域名待本地验收后确定。

| iPhone 操作 | 本机验收口径 |
| --- | --- |
| 邮箱登录，打开「账户」 | 显示购入、已用、可用和预留套数，可查作品和订单。简体中文、繁体中文、英文均有界面。 |
| 购买套数或从一份作品发起购买 | 创建待付款订单，离开后仍可继续或取消。模拟付款可重复提交，同一笔只入账一次；绑定一份已完成作品时消耗一套，解锁该作品原有九张。 |
| 找回历史作品 | 可查看已完成、未解锁等状态，免费选择两张、用余额解锁或查看关联订单。单张支持系统分享；已取得使用权的贴纸同步到「信息」。 |
| 查看交付 | 默认邮箱模式将验证码、交付通知和 ZIP 存入本机测试收件箱。作品可查看交付状态并在允许时重试。真实外部邮件投递另行验收。 |
| 制作风格 | 猫狗和人物都先做同一主体的四个候选，再选一格做一套九张。服务端未配置图片密钥时保留已有候选和额度；准备好后可以接着制作。 |

从仓库根目录运行 `python3 tools/studio_admin.py` 可启动 Mac 设置页。通过 Finder 打开其生成的 `.local-data/ios-studio-openai/App 服务设置.html`，密码框保存密钥后即时生效。该页也提供模型资料检查和本机收件箱。启动手机服务沿用上节命令，并为真实 OpenAI 制作明确选择 `--provider openai`。日常跑功能测试选 `--provider demo`。

**验收证据。** 与 Baby Player 相同的开发团队已将构建 5 签名安装到 iPhone 14 Pro，设备回读为 5，既有共享清单的九条记录与安装前逐字节一致。独立的 HTTP 测试账号先领取两张，再对一份作品模拟购入三套并重复确认，最终可用两套，九张 408 像素文件全部通过哈希校验，交付 EML 内的 ZIP 与作品原包一致。后端 120 项通过。原生端覆盖账户、订单、三语与 Messages 草稿。 [Xcode 测试记录](../../test-results/ios-studio/build-5.xcresult)

**当天真实模型验收。** 在 Mac 服务端用独立密钥向 OpenAI 提交一次本地孟加拉猫原照，收到 1024 像素四风格预览。用户要求节省额度，本轮止于该次调用。此项是独立的风格实验，未切换 App 的默认风格池。设备及接口的日常回归使用演示素材。 [风格实测与参考项目](../research/ios-sticker-style-evaluation-2026-12-01.md)

本轮模拟交易由本机订单和账本执行，不涉及真实扣款。Apple 的 Xcode 本地 StoreKit 环境和基于 App Store Connect 商品的沙盒交易可在接入 StoreKit 后分别验收。 [Apple 的 Xcode 本地测试说明](https://developer.apple.com/documentation/xcode/setting-up-storekit-testing-in-xcode) · [Apple 沙盒说明](https://developer.apple.com/documentation/storekit/testing-in-app-purchases-with-sandbox)

## 14. 构建 6 的 App 导航与交互

| 主标签 | 用户可以做什么 |
| --- | --- |
| 制作 | 先看样例、用邮箱验证码登录。选择猫狗或人物，再选 1–3 张同一主体照片；确认主参考、配字、配饰与上传同意后制作四个候选。放大或选中一个画风，再生成九张、领取两张、分享或解锁。 |
| 作品 | 同一页管理进行中、待解锁及已解锁的作品。可以继续选画风、打开成品、按套查看本机已保存的贴纸。联网时校验使用权，离线时仍可打开已缓存的授权副本。 |
| 账户 | 登录、查看邮箱、试用资格和剩余套数，购买测试套数，找回未付款订单或取消订单，查看已付款订单对应的作品和邮件交付。在开发版中还可体验本机示例包。 |

三个标签共用当前会话和作品状态。切换标签后能继续编辑，作品列表和 Messages 扩展共用同一份已授权的本机清单。制作页会随作品状态切换到选照片、选画风或领取贴纸。普通账户导航使用返回按钮，作品内发起的支付及邮件页面可以关闭并回到当前作品。

参考了 WhatsApp iOS 示例的一套一卡、列表进入单包详情的路径，以及 Signal 的已安装贴纸管理和点开单包浏览的交互。这里用独立的「作品」标签承接贴纸包，把使用权和本机可用数量显示在同一张作品卡上；购买、订单与登录则归入「账户」。 [WhatsApp 套装列表源码](https://github.com/WhatsApp/stickers/blob/main/iOS/WAStickersThirdParty/AllStickerPacksViewController.swift) · [Signal 贴纸管理源码](https://github.com/signalapp/Signal-iOS/blob/main/Signal/src/ViewControllers/Stickers/ManageStickersViewController.swift) · [Signal 产品说明](https://support.signal.org/hc/en-us/articles/360031836512-Stickers)

**本机验收。** 构建 6 已覆盖安装到 iPhone 14 Pro；设备回读了版本号，升级后的共享清单仍保有原来的九张。简体中文的模拟器用新账号完成了按状态筛选、从制作首页继续上一份作品、回到作品列表、领取两张和查看本机副本。模拟付款覆盖了创建、取消、从订单列表续付、余额和退出登录。用户确认照片后才进入风格生成，开发回归使用 4192 本机演示服务。 [三个主页面实拍](../../test-results/ios-studio/build-6/app-preview.jpg) · [作品恢复与领取测试](../../test-results/ios-studio/build-6/resume.xcresult) · [账户和订单测试](../../test-results/ios-studio/build-6/account.xcresult)

专用模拟器还通过系统照片选择器导入带唯一标识的合成图，确认上传后出现四种画风，选一种生成九格，再领取第 2 和第 5 张；第 3 张仍锁定。该验证用本机固定样图，全程无模型费用。 [制作流程的五张截图](../../test-results/ios-studio/creation-e2e-2026-12-01) · [原生制作测试](../../test-results/ios-studio/build-6/creation.xcresult)

## 15. 构建 7 的成品、领取和交付

- 待领取的九格底部固定显示领取按钮和选择数量。已领取或已解锁的格子优先使用本机校验通过的透明 PNG，锁定格继续使用预览。轻点已取得使用权的贴纸就能放大、分享或存 PNG。
- 作品详情用两项信息显示进度。一项是已获得两张还是全部九张，另一项是有权使用的全部文件是否都已同步到手机。点击「在信息中使用」可将这套设为「信息」扩展的默认作品并看到操作步骤。用户可从指引页手动重新同步。
- 领取后可在原作品上使用一套余额解锁余下七张，或通过绑定该作品的测试订单购买。模拟付款完成后，作品页同步可用的九张，邮件交付状态可以从同一页打开。
- 打开作品或重新同步时，会按服务端已确认的权限检查本机文件。其他作品失去部分权限时保留用户当前选中的默认作品。已打开的导出页会随作品权限减少而关闭。

构建 7 通过 Debug 签名和 Release 编译。iPhone 模拟器以本机演示服务验证英文的相册选图、四选一、领取两张、使用指引和导出页；用简体中文验证同一份作品模拟购套后同步九张并进入邮件交付，检查到本机测试邮件内的完整 ZIP。真机覆盖安装因 Xcode 连接不可用待复验。 [领取与使用指引实拍](../../test-results/ios-studio/build-7/result-preview.jpg) · [简体中文解锁与邮件测试](../../test-results/ios-studio/build-7/works-delivery.xcresult)

## 16. 多套购买、动物及合照

App 商店端使用三种消耗型内购，分别购买 1、2、3 套，定价见第 19 节。每套是一次九张贴纸的制作额度，也可以用于解锁一份已生成的九张作品。余额可分次使用。定价从 StoreKit 读取并显示用户所在商店的货币和价格。买套数后可返回作品，确认扣一套再解锁。App 的订单与额度由独立服务管理，并校验 Apple 签名、商品、商店环境和 App 账户。服务端确认入账后才结束 StoreKit 交易，重试同一签名只会读回原记录。

| Apple 商品 ID | 增加的可用套数 |
| --- | ---: |
| `uk.wisteriasoftware.emjo.pack.1` | 1 |
| `uk.wisteriasoftware.emjo.pack.2` | 2 |
| `uk.wisteriasoftware.emjo.pack.3` | 3 |

`uk.wisteriasoftware.emjo.pack.5` 保留用于核对历史交易和退款。

动物和人物仍可选 1–3 张同一主体照片。合照入口采用一张照片、2–4 位成员，可同框出现人物与动物。每个风格预览使用同一组成员，选中画风后每张作品都保留这组成员。合照九格会保留同一格内分开的多个主体，并拒绝跨格或空格。已解锁的作品可在 App 内保存完整 ZIP，也可查看邮件交付。当前合照验收使用合成照片、演示图和带分离主体的透明九格夹具。

### 从本机走到商店沙盒

1. 使用同一 Apple 开发团队确认 App Store Connect 记录和 Bundle ID，在该 App 下建立三种商品的消耗型内购与商店文案，按发行市场定价。审核前准备 App 内账户删除、隐私政策、第三方照片处理披露、审核账号和截图。发行时在 App Store Connect 的可售地区排除中国大陆，并保留简体中文、繁体中文、英文界面。
2. 为 App 单独部署 HTTPS API，使用与 H5、生产和沙盒隔离的数据库及存储。服务器安装 `server/requirements-apple.txt` 和抠图依赖，配置图像密钥、邮件发件人、会话签名以及 Apple 官方 DER 根证书。开启 `EMJO_STUDIO_ONLY=true` 和 `EMJO_APPLE_ENVIRONMENT=Sandbox`，填写 `EMJO_APPLE_BUNDLE_ID`、`EMJO_APPLE_ROOT_CERTIFICATES`；生产环境还需 `EMJO_APPLE_APP_ID`。专用 App 服务从其数据目录的私有 `openai.secret` 取 OpenAI 密钥。构建 9 的 Release 同时配置正式与沙盒地址，选路见第 17 节。Apple 通知地址使用该环境的 `/sticker/api/apple/notifications`。
3. 用 Apple Sandbox 实测购买、待确认、响应丢失后恢复、退款及余额变化。Xcode 的商品夹具用于读取商品和模拟系统交易；沙盒验签和 Apple 通知需使用商店产生的签名。

[Apple 内购与账号要求](https://developer.apple.com/app-store/review/guidelines/) · [Xcode 与沙盒测试说明](https://developer.apple.com/documentation/storekit/testing-at-all-stages-of-development-with-xcode-and-the-sandbox) · [Apple 服务端验证库](https://github.com/apple/app-store-server-library-python)

**构建 8 验收。** iPhone 14 Pro 已回读为构建 8，原有九条共享贴纸记录逐字节保持一致。模拟器通过单主体和人宠合照的选图、四个候选、九格、领取两张和导出。透明切图测试单独验证了同格两个分离主体。后端全量 129 项通过，更新隔离字段后 Apple 专项 6 项再次通过。Apple 官方 SDK 用 Apple 根证书初始化两种环境，均拒绝伪造交易和通知。 [合照入口实拍](../../test-results/ios-studio/build-8/group-preview.jpg) · [合照流程测试报告](../../test-results/ios-studio/build-8/group.xcresult)

StoreKit 客户端的商品配置和账本确认测试通过。收到绑定当前 App 账户且由服务端确认的回执后，客户端才结束交易。本机 StoreKit 模拟交易在两个 iOS 模拟器环境均返回 `notEntitled`，App Store Connect 沙盒交易与真实回调仍待实际验收。 [本机商品与账本确认测试](../../test-results/ios-studio/build-8/storekit-ledger.xcresult)

## 17. 构建 9 的本机验收与发布条件

### 第一次使用和三种语言

用户可以在登录前浏览一套九张猫咪成品。这是随 App 安装的示例，离线也能打开。示例说明「免费任选两张」和「一套额度解锁九张」。用户制作自己的照片时，确认页在生成按钮前说明本次是免费体验还是使用一套额度，上传同意与查看隐私说明各自可操作。人物、动物和合照继续共用四画风选一、再制作九张的流程。简体中文、繁体中文和英文均可从登录页、制作确认页和已登录账户打开隐私说明。[成品示例](../../test-results/ios-studio/build-9/sample-set-zh-Hans.png) · [隐私和数据](../../test-results/ios-studio/build-9/photo-privacy-zh-Hans.png)

登录验证码、删号验证码和作品邮件按 App 语言发送。作品记录只保存规范化语言码，使服务器重启和邮件重发后仍能使用制作时的语言。超过邮件附件限制的整套作品引导用户在「作品」中打开并保存 ZIP。需在确定的正式发件域名再测一次真实收件及垃圾邮件分类。

### 删号、退款和备份

用户在「账户 → 删除账户」查看会删除的作品及剩余套数，收取独立的六位邮箱验证码，再确认永久删除。旧会话立即失效。服务端持久保存清理任务以回收原照、生成文件和未完的上传。设备先撤下共享贴纸清单，再删除文件；磁盘清理中断可以重试。已发送的 iMessage、已交给邮件商的邮件和已导出的文件由持有人控制。旧 Apple 交易标识和购买令牌的最少防重记录与新账号隔离，迟到的旧交易不向新账号发套数。争议交易须凭用户的 Apple 购买凭证核对。技术记录的用途和保存期需与发行方最终的政策一致。[删除确认页](../../test-results/ios-studio/build-9/delete-account.png) · [模拟器与测试服务清理结果](../../test-results/ios-studio/build-9/deletion-cleanup.json) · [Apple 删号要求](https://developer.apple.com/help/app-review/guideline-reference/5-1-1-account-deletion/)

Mac 的临时 MySQL 8.0.44 实例只监听独立的 Unix 套接字。一次三套的测试凭证被并发提交十二次，实际只记一单三套。删除该测试账户后，从删号后的数据库快照恢复到另一个空库，另一账户的三套保留，旧交易也不能因迟到的退款撤回通知而重新入账。本次使用离线验签夹具。正式运营还需用生产同构文件存储演练数据库和作品一起恢复，尤其是从删号前的备份恢复时重放后来发生的删除和退款；在恢复验收前保持恢复环境与公网隔离。[MySQL 回读结果](../../test-results/ios-studio/build-9/mysql-ledger-restore.json)

### 上线后的套数与成本

1、2、3 套均为一次购买、分次使用。每套可制作一份新作品，或解锁一份已有作品。同一账户换设备或重装继续使用原余额。完整删号后，同邮箱重新注册是新账户，能再次试用。日预算限制所有免费试用的累计预估成本。[新版购买页](#19-三套推荐与十美元底价2026-12-03)

决定各档售价时，取拟发售地区在 App Store Connect 显示的预计开发者实收。保守测算按一单买到的套数全部用于新制作，计入两次模型调用、失败重试、处理、邮件及存储，再分摊免费试用成本和退款损失。按实际转化率、每次调用费用、退款和交付成功率复核价格。既有的 `EMJO_DAILY_FREE_BUDGET_CNY` 与 `EMJO_COST_PER_GENERATION_CNY` 计算免费试用预估值；同币种录入并计入可能只看四画风就退出的调用。设定前先测实际单套成本。预算耗尽只限制新免费制作，已购额度和已有作品仍可用。

### 同一安装包进入沙盒和正式商店

Release 使用 Apple 在本机验证的 AppTransaction 和 Bundle ID 选择 `EMJO_STUDIO_SANDBOX_ROOT` 或 `EMJO_STUDIO_PRODUCTION_ROOT`。两者使用独立 HTTPS 主机名、账户、数据库和文件目录。客户端先匿名读取 `mobile/config`，校对环境和 StoreKit 模式；服务端校验每次移动请求的环境头，再独立验签交易。公开隐私政策和支持页分别通过 `EMJO_STUDIO_PRIVACY_URL` 和 `EMJO_STUDIO_SUPPORT_URL` 填入主 App。主 App 与 Messages 扩展各附带自己的 `PrivacyInfo.xcprivacy`。发行方名称、支持邮箱、公开网址及线上主机按本轮决定稍后确定。[Apple 的 AppTransaction 说明](https://developer.apple.com/documentation/storekit/apptransaction) · [App 隐私披露项目](https://developer.apple.com/app-store/app-privacy-details/)

归档后可运行以下检查，`--bundle-id` 使用实际商店记录的主 App 标识。它检查归档中的端点、主 App 与扩展、隐私清单和三语资源。每个版本仍需实际打开公开网址，验签并安装分发包，核对后台和沙盒回调。

```sh
python3 tools/check_ios_release.py /path/to/MyPetStickers.xcarchive --bundle-id "$EMJO_BASE_BUNDLE_ID"
```

| 发布动作 | 通过条件 |
| --- | --- |
| 独立 App 服务和发布资料 | 确定发行主体、支持邮箱、隐私与帮助页面、备份过期和删除处理期限。沙盒与正式数据目录分离。完成一次真实邮件投递、数据库及作品恢复演练。 |
| 真实素材验收和定价 | 经授权的单人、动物、人宠同框样本在四画风和九格两个阶段均保留成员，缩到信息贴纸尺寸仍清晰。记录单套实际成本和每档实收。 |
| Apple 商品和财务 | 在选定开发团队核实会员和 App 记录。账户持有人处理付费协议、税务与收款信息，配置三档消耗型内购、地区价格、沙盒账号与通知。 |
| TestFlight 与送审 | 同一分发包通过 Apple 沙盒购买、恢复未完成交易、退款、换机登录和双机接收。首批内购随 App 提交。核对首发商店排除中国大陆及内购可售地区，保留三种界面语言。 |

[Apple 收款账户与协议](https://developer.apple.com/help/app-store-connect/manage-banking-information/enter-banking-information/) · [提交首个 App 内购买](https://developer.apple.com/help/app-store-connect/manage-submissions-to-app-review/submit-an-in-app-purchase/) · [管理 App 可售地区](https://developer.apple.com/help/app-store-connect/manage-your-apps-availability/manage-availability-for-your-app-on-the-app-store/)

**本机交付。** 构建 9 已安装并以简体中文启动在 Mac 的 `Sticker Studio QA` 模拟器。专用演示服务只监听本机 `127.0.0.1:4189`，使用固定样例、模拟付款和本地测试信箱。需要在 Mac 重启后恢复这套环境时，在项目根目录运行 `python3 tools/run_ios_studio.py --provider demo --host 127.0.0.1 --port 4189`，然后打开同一模拟器中的「我的贴纸」。配对配置和凭据只保存在本机。此次检查时 iPhone 14 Pro 未连接，真机上次核实为构建 8。iPhoneOS Release 已编译，本机归档配置检查列出的待填项是两个 API 地址及隐私、支持网址。独立 Python 测试环境安装官方 Apple 验签库后 153 项通过。[本机简体首页](../../test-results/ios-studio/build-9/create-zh-Hans.png) · [本机验收记录](../../test-results/ios-studio/build-9/local-verification.json)

## 18. 真实九张验收与美国区测试价（2026-12-03）

独立 Mac App 测试实例复用了 12 月 2 日的单人和人宠合照预览。后端核对了原照与选中裁片的哈希，各调用一次现有的 OpenAI 图像编辑接口，再走原有状态机和交付校验。测试使用本地邮箱和模拟套数。合照用五套余额起一份新作品，制作成功后用掉一套，剩四套。导出前验证九张 408 像素透明贴纸的哈希，并检验整套 ZIP 可读。跨账户下载仍被拒绝。[三组样张对照](../../test-results/ios-live-three-2026-12-03/delivery-comparison.jpg) · [合照交付记录](../../test-results/ios-live-three-2026-12-03/group/delivery.json)

| 样张 | 画风预览估算（美元） | 九格生成估算（美元） | 两步合计（美元） | 结果 |
| --- | ---: | ---: | ---: | --- |
| 单猫 · 黏土 | 0.0558 | 0.1146 | 0.1704 | 九张可导出。侧腹斑点在多格里变成条纹。 |
| 单人 · 复古彩漫 | 0.0555 | 0.1107 | 0.1662 | 保留人物特征和九格表情。肩、袖和画布外缘相接，切线也被占用，服务拒绝交付并退回制作机会。 |
| 人宠合照 · 黏土 | 0.0571 | 0.1120 | 0.1691 | 九格都保住一人一犬，拥抱、低头和依偎能分开，九张及 ZIP 可导出。 |

按 `gpt-image-2.6-flare` 标准未缓存单价计算，每一百万文本输入、图像输入、图像输出 token 分别为 5、8、30 美元。本轮两张九格新增约 0.2227 美元的模型用量。单人这次虽退回制作机会，已返回的模型输出仍计入生成成本。两步单套约 0.17 美元，包含已调用的模型费用。试点应独立跟踪预览后放弃、技术失败重做、邮件、存储和退款成本。[官方模型单价](https://developers.openai.com/api/docs/models/gpt-image-2.6-flare) · [计算底表与失败复验](../../test-results/ios-live-three-2026-12-03/run.json)

人物新版指令从四画风起要求每格留出可见外缘，在九格里把肩、手、衣袖收进格内，并明确只采用参考的画法。合照新版在原有四个画风内拉开 Q 版轮廓、都市动画明暗和复古彩印纹理。旧作品继续使用原来保存的提示词和版本。153 项本机回归通过。下一次缩到 96 像素，复核合照画风差异和已出深底贴纸的白边，并用真实人像检查四风格与九格都能完整裁切。[人物提示词](../../server/human_prompts.py) · [合照提示词](../../server/group_prompts.py)

### 美国区初稿测算

以下是一套起购的历史测算。当前套餐和美元底价见第 19 节。

建议 1 套 **$4.99**、3 套 **$12.99**、5 套 **$19.99**，App 继续取 StoreKit 报价。以下假设全部套数会被用掉，且按美国区 30% 抽成估算。小型企业计划获批后可按 15% 另算。实际各地区实收以 App Store Connect 报价和财务报告为准。[Apple 付费协议](https://developer.apple.com/support/terms/apple-developer-program-license-agreement/) · [Apple 小型企业计划](https://developer.apple.com/app-store/small-business-program/)

| 套数 | 美国区候选价 | 30% 抽成后每套估算 | 15% 抽成后每套估算 |
| ---: | ---: | ---: | ---: |
| 1 | $4.99 | $3.49 | $4.24 |
| 3 | $12.99 | $3.03 | $3.68 |
| 5 | $19.99 | $2.80 | $3.40 |

按每个开始试用的用户预留 **$0.30**，假设只成交 1 套，成交用户用这套解锁同一份已做作品。抽成后每单约 $3.49，至少需约 **8.6%** 免费试用转化为未退款订单，才覆盖这个情景里的可变成本。若转化 10%，每个未退款首单约剩 $0.49，可再负担固定服务、获客及税费。多套订单的第一套用于解锁试用，剩余套数按每套完整新做计提成本。定价后用同期的试用开始数、未退款的购买数及订单实收验证这组假设，冷启动阶段沿用现有每日免费预算开关。

## 19. 三套推荐与十美元底价（2026-12-03）

用户于 2026-12-03 确认将这套设计用于 H5 和 iOS 首发购买页。每笔新购的美元基准价从 $10.00 起。以下为购买页从上到下的顺序。

| 新购套餐 | USD 基准价 | 每套均价 | 购买页呈现 |
| --- | ---: | ---: | --- |
| 3 套 · 推荐 | $19.99 | 约 $6.66 | 首位大卡，突出套数和总价 |
| 2 套 | $18.99 | 约 $9.50 | 紧邻三套卡，可单独购买 |
| 1 套 | $10.00 | $10.00 | 解锁单份作品的入门价 |

两套作为近价对照。有可比报价时显示实际差价，美区文案表达「比 2 套多 $1，多 1 套」。三套卡标「推荐」。所有档位等用户点选后才进入购买确认，确认前展示总价与套数。上线后用真实购买和退款数据核算每次进入购买页产生的净收入，再评估这套排列。[诱饵效应原始研究](https://academic.oup.com/jcr/article-abstract/9/1/90/1839380)

从作品页购买三套时，推荐卡说明用 1 套解锁当前九张，另 2 套留在账户。已有余额也可以直接用 1 套解锁。H5 从作品发起的订单结算时解锁当前作品。Apple 内购先发放套数，由用户回到作品确认使用。两端各自使用原有的账号数据和账本。免费体验仍可任选两张。

本机已核对两端顺序与报价。H5 模拟完成购买和交付，iPhone 模拟器验证买 3 套、解锁 9 张后剩 2 套、再做一份后剩 1 套。正式收款前还需验收 Paddle 和 Apple 沙盒交易及退款。[H5 购买页回归](../../tests/test_payment_monitor.cjs) · [iPhone 作品购买回归](../../ios/UITests/StudioWorksTests.swift)

12 月 3 日只读核验 H5 公共目录与 Paddle 美区报价。旧目录的首单／一套参考价都写 $6.99，Paddle 对两个商品的美区报价均为 $10.00。三套和五套实际报价为 $19.99 和 $29.99。表中是新的本机价格，线上 Paddle 与 App Store Connect 需要配置各自的商品。

- Paddle 用当前贴纸 Product 下的三个一次性 USD Price ID。项目 API Key 要有价格读取权限，对应配置为 `PADDLE_PRICE_PACK_1_ID`、`PADDLE_PRICE_PACK_2_ID`、`PADDLE_PRICE_PACK_3_ID`。结账前读取实际 Price，核对活动状态、常规定价和美元基础金额。新商品使用 Paddle 本地化与税费计算。新结账隐藏优惠码入口，上线时核查新价格没有固定地区覆盖或叠加优惠。若支付商已完成意外低额实付，服务按签名确认的原交易交付，并留下核对记录。[读取 Paddle 价格](https://developer.paddle.com/api-reference/prices/get-price/) · [Paddle 结账设置](https://developer.paddle.com/paddle-js/methods/paddle-checkout-open/)
- Apple 提供 `uk.wisteriasoftware.emjo.pack.1`、`.pack.2`、`.pack.3` 三档。设置美国区基准价，并核对开放地区的本地价格。客户端按 StoreKit 返回的当地价格展示，美元商品须达 $10。旧 `.pack.5` 和已签名的历史低价交易继续支持到账和退款。适用时在 App Store Connect 下架停售商品。[Apple 的价格档位](https://developer.apple.com/in-app-purchase/) · [设置内购价格](https://developer.apple.com/help/app-store-connect/manage-in-app-purchases/set-a-price-for-an-in-app-purchase/)
- 旧 H5 订单保留作品关联、实付金额和额度。旧报价停售后可从历史打开原作品选新档，支付商已完成的交易按订单原始 Price ID 结算。仍在核验同一份作品的支付先完成核对，避免重复下单。合法的历史全额优惠继续按原凭证交付。

按 Paddle 标准 5% 加 $0.50 的交易费估算，一笔 $10 新购在税费等调整前剩 $9.00，$19.99 约剩 $18.49。Apple 若采用 30% 抽成，分别约剩 $7.00 和 $13.99。三套全部兑换时，首套用于解锁试用成品，剩两套按两次完整新做预留成本。各渠道实收以支付商报表为准。[Paddle 标准费率](https://www.paddle.com/pricing) · [Apple 付费协议](https://developer.apple.com/support/terms/apple-developer-program-license-agreement/)
