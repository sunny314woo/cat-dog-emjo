# 自助表情包生成器 · My Pet Stickers

[简体中文](README.md) · [English](README.en.md)

用 1–3 张同一人物或宠物的原照片制作一套九张表情。先生成个性化四风格预览，再按选中的单一画风生成九宫格，经过透明处理、完整主体分离、排版和文案叠加后交付。

- 正式 H5：[wisteriasoftware.uk/sticker/](https://wisteriasoftware.uk/sticker/)
- 正式 API：`https://api.wisteriasoftware.uk/sticker/api`
- 独立仓库：[sunny314woo/cat-dog-emjo](https://github.com/sunny314woo/cat-dog-emjo)，主分支为 `main`。Git 操作在本目录执行，与外层 Wisteria Suite 仓库分别管理。

## 目录

- [当前状态](#当前状态2026-10-26-文档整理)
- [产品流程与规则](#产品流程与规则)
- [本地运行](#本地运行)
- [测试](#测试)
- [技术结构](#技术结构)
- [API 入口](#api-入口)
- [正式配置与部署](#正式配置与部署)
- [文件交付与透明验收](#文件交付与透明验收)
- [常见问题](#常见问题)
- [隐私与仓库边界](#隐私与仓库边界)
- [文档入口](#文档入口)

## 当前状态（2026-10-26 文档整理）

以下生产状态来自截至2026-10-20的交接记录，本次整理未重新核查生产服务。作品与订单关系修复已通过本地测试；官网前端已于2026-10-20发布，当时正式三文件与本地逐字节一致。后台已备份上传，新增订单接口最后记录仍待重启；此前 v0.9 重启已成功。部署状态、已补齐的旧 ZIP 与待确认交付见 [本轮交接](docs/ai-handoff/order-work-fulfillment-2026-10-19.md)。

2026-10-20公网 API 的 `order_workflow` 尚缺失，因此新前端会阻止余额解锁和绑定作品结账。代码具备这些功能，不代表正式环境已完整启用；确认加载应以 API 返回 `order_workflow=work_bound_packs_v1` 为准。

| 项目 | 状态与验收范围 |
| --- | --- |
| 邮箱与免费体验 | 正式制作前先验证邮箱；同一规范化邮箱一次免费体验，任选两张正式贴纸下载、分享。 |
| 两阶段制作 | 原照生成一张四风格母图；选中后，由原照加一张风格参考生成九宫格，共两次生图。 |
| 原套解锁 | 用 1 套余额解锁已有的九张。由作品发起新购时使用 1 套，其余留在账户。历史合法优惠订单照常交付。 |
| 套数额度 | 新购 1／2／3 套额度，美元基准价 $10.00／$18.99／$19.99。每份作品九张，可以用 1 套余额制作或解锁。绑定作品购买时先解锁该作品，其余额度保留。缺少支付配置或实时报价的套餐隐藏。 |
| 设置与分享 | 作品显示缩略图、编号、独立解锁状态及来源订单；订单显示实际结算金额、已购／已用／剩余套数和关联作品。零余额不影响已解锁作品下载；分享底色用于检查透明区域。 |
| 交付 | 同一套九张的多尺寸 PNG、静态 GIF、WebP、整套 ZIP 与邮件交付。 |
| 提示词 | 当前执行版本 `v0.9-human-silhouette`，强化人物辨识、动作与视角差异、双眼协调、衣物完整轮廓。部署不等于实图质量验收。 |
| 素材保留 | 当前保留未付款生成作品，`EMJO_DEBUG_RETAIN_ASSETS=true`；约30天清理仅为后续计划，尚未启用。上传原照仍按隐私规则处理。 |
| 已知质量限制 | 历史付费九张已完成一次保留全部 RGB 的 alpha 返修；通用自动抠图、Mac 微信普通 PNG 消息白底显示及新版动作实图仍需验收。 |

2026-10-19 17:04:39（北京时间）后台已成功重启；随后通过 loopback 与公网 API 核实，常驻服务已加载 `v0.9-human-silhouette`、邮箱前置与素材保留配置。代码、网站发布、服务器加载和返修证据见 [最新交接](docs/ai-handoff/quality-v09-matting-repair-2026-10-19.md)。

3／5 套的支付配置与公开实时报价已核对，报价成功不等于本轮对两种套餐重新做过真实扣款验收。金额、币种与税费以 Paddle 结账页为准。

## 产品流程与规则

1. 验证邮箱，上传 1–3 张同一主体原照片；合照须指定一个主体，可按需要裁剪。
2. 一次生成 2×2 四风格预览，程序裁成四张供选择。十三种候选风格全部保留，当前界面展示其中四种。
3. 以原照片和选中的单张风格参考生成一张九宫格；不同时注入四种画风，不开放自由 Prompt，不逐张 AI 补画。
4. 本地处理透明背景、分离完整主体、缩放排版，按配字选项叠加固定文案，提供保护预览。
5. 首次体验可任选两张，确认后锁定选择。用 1 套余额或从作品页购买套餐，解锁同一套全部九张并排队邮件交付。
6. 后续新制作使用 1 套额度，技术失败退回。账户可多次购买 1／2／3 套。每笔额度订单记录已用、预留、剩余及使用去向。同邮箱换设备、重新登录或清除浏览器记录不会重置免费资格。

需求基线为 [V2.3 整理稿](docs/PROJECT_OVERVIEW.md)，冲突处依次采用后续明确决定：[两阶段制作](docs/product/IMPLEMENTATION_2026-10-03.md)、[邮箱前置与保留策略](docs/product/DECISIONS_2026-10-18.md)、[透明与表现力要求](docs/product/QUALITY_REVISION_2026-10-18.md)。历史文档中匿名生成、固定样例代替个性化预览、未付款24小时删除等旧规则不作为当前流程。

主要单位统一用“套”，1 套＝9 张不同表情；多格式与尺寸不重复计套数。当前一次制作实际为 1 套，尚无可直接交付的 27 种不同表情库。多套商品表示可分次使用的制作额度，不能理解为付款后立即出现 27／45 张新图片。详细关系见 [作品、订单与套数](docs/product/ORDER_WORKS_2026-10-19.md)。

## 本地运行

需要 Python 3.10 或更高版本及 pip；前端无需 npm 安装或构建。首次获取代码：

```bash
git clone git@github.com:sunny314woo/cat-dog-emjo.git
cd cat-dog-emjo
```

已有工作区直接进入本仓库，不要在外层 Wisteria Suite 仓库执行本项目 Git 操作。以下命令在项目根目录执行：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r server/requirements.txt
EMJO_DATA_DIR=.local-data EMJO_PUBLIC_URL=http://127.0.0.1:4173/sticker .venv/bin/python tools/run_local.py
```

打开 [http://127.0.0.1:4173/sticker/](http://127.0.0.1:4173/sticker/)。本地示例验证码为 `123456`。

`tools/run_local.py` 默认使用 `demo`，用固定样例验证交互。数据写入私有 `.local-data/`。完整流程依赖 FastAPI 接口。

样例导出也需要中文字体。macOS 可使用系统 PingFang／STHeiti，Linux 可安装 Noto CJK；其他环境通过 `EMJO_FONT_PATH` 指向可用中文字体文件。缺少字体时导出会报错，不能用缺字图片交付。

本地示例不需要 MySQL、服务密钥或抠图模型。请勿让本地进程沿用生产数据目录。

使用 `Ctrl+C` 停止服务。需要保留本地生成的调试素材时，可在启动命令前增加 `EMJO_DEBUG_RETAIN_ASSETS=true`；这仅影响当前进程，不会修改服务器设置。

### 本机真实生图

```bash
.venv/bin/python tools/run_local.py --test --provider openai
```

打开 [本机生图测试](http://127.0.0.1:4174/sticker/)。启动器读取 Git 忽略的 `.env.image-test`，OpenAI 使用其中的 `OPENAI_API_KEY`。选择火山方舟时将参数换成 `--provider volcengine`，并提供对应的 `VOLCENGINE_*` 设置。每家服务商使用自己的本地测试数据目录和浏览器会话。

测试时上传 1–3 张照片，先生成四风格母图，再用原照片和选中的一张风格参考生成九宫格。完成后直接下载九张和 ZIP，跳过邮箱验证、下单和套数扣减。两阶段各调用一次所选服务商的 API，放弃风格预览时也可能已经产生第一阶段费用。

制作人像时，将「制作对象」选为「人物 · 自然美化」。社交套会先建立统一的人像美化基准，再给出柔光人像插画、都市动画、3D 漫剧和复古彩漫四个画风。宠物入口提供自己的四种画风，包括写实原照感。

本机测试的「作品档案」按制作时间显示每套已生成的素材，包括四风格母图、单张预览、模型九宫格、透明母图、成品和 ZIP。取消、失败或预览到期时，已生成的图片继续保留。素材位于对应服务商的私有 `.local-data/image-test-<provider>/jobs/<作品 ID>/`，网页档案按当前浏览器会话查看。上传原照在制作结束、取消或预览到期后清理。

可用「照片与套组」「四个画风」「成品」往返查看已有步骤。画风确认后，点任一预览可看原尺寸大图。点「再做一套」会回到第一步，同一页面仍可使用当次上传的照片。刷新或关页后，制作新套需重新上传原照。

OpenAI 本机测试的成品页可另选「生成 9 张动态 GIF」。每格以对应静态 PNG 为唯一图片参考，直接请求 768×768、十帧的透明 GIF。预览和单张高清下载使用 API 原始画幅，聊天版 ZIP 使用 240×240。两种导出保留源帧时长，启用文案时逐帧叠加。原始动画和提示词随作品保存在 `animations/`，原始画幅大于聊天版的已有动画也能直接提供高清下载。整套首次最多额外发起九次计费调用。 [OpenAI GIF 输出说明](https://developers.openai.com/api/docs/guides/image-generation#generate-animated-gif-output)

OpenAI 默认使用 `gpt-image-2.6-flare`，四风格 1024×1024，九宫格 2048×2048，均为 medium。按官方计算器，输出两张母图约 $0.13179，再加上提示词与参考图输入费用。文字输入、图片输入和图片输出分别为每百万 token 5、8、30 美元。API 返回用量后，测试页会显示当前作品的估算。已有火山 Flash 2K 流程两次出图合计 ¥0.24。 [OpenAI 生图计费计算器](https://developers.openai.com/api/docs/guides/image-generation#calculating-costs) · [OpenAI API 定价](https://developers.openai.com/api/docs/pricing) · [火山方舟定价](https://docs.volcengine.com/docs/ark/model-pricing?lang=zh)

已激活的 ChatGPT Pro API 赠额优先抵扣对应 API 组织的用量。实际调用成本与赠额余额分别在 [OpenAI 用量](https://platform.openai.com/usage)和 [API 赠额](https://platform.openai.com/settings/organization/billing/credit-grants)查看。

## 测试

`pytest` 是开发测试依赖；付款监控使用 Node.js 内置测试，无需安装 npm 包。

```bash
.venv/bin/python -m pip install pytest
EMJO_MODE=demo .venv/bin/python -m pytest tests -q
node --test tests/test_payment_monitor.cjs
```

2026-10-19交接记录为 89 项 Python 测试和 10 项 JavaScript 测试通过，覆盖两阶段状态、领取权限、付款通知幂等与恢复、指定作品解锁、额度来源与退款、保留策略、透明导出、受控返修和失败恢复。该轮浏览器使用公开样例与真实 demo API 验证两份作品独立解锁、余额3→2及订单关联；不把样例邮件状态当成生产发送成功。这是历史验证记录，不代表每次文档更新都重新执行全量测试。

自动测试主要使用示例存储与模拟提供商，不代表真实 MySQL 压测、每种支付套餐实际扣款或真人生成质量已全部验收。

2026-10-26文档更新已检查两版 README 的本地链接、目录锚点和 shell 示例语法，并实际运行本地启动器，核对页面、四种风格及 catalog 工作流字段；未重跑上述全量回归。启动核查使用隔离临时数据，没有触发真实生图、付款或邮件。

## 技术结构

前端为原生 HTML／CSS／JavaScript；后端为 Python／FastAPI。正式数据使用独立 MySQL 数据库，通过 pymysql 和原生 SQL 访问，不使用 ORM。本地 demo 使用私有 JSON 状态。

| 路径 | 用途 |
| --- | --- |
| `index.html`、`styles.css`、`app.js`、`config.js` | H5 界面、状态交互及公开 API 地址。 |
| `config/catalog.json` | 十三种风格、九项动作语义和商品权益定义。 |
| `server/catalog.py` | 两阶段 Prompt 组装及执行版本。 |
| `server/main.py`、`server/service.py` | API、账户、任务、领取、订单、权益及交付队列。 |
| `server/providers.py` | 火山图片、Paddle 与 Resend 服务端适配。 |
| `server/imaging.py`、`server/slicing.py`、`server/matting*.py` | 透明处理、完整主体分离、多格式导出。 |
| `server/store.py`、`server/schema.sql` | 本地存储与正式 MySQL 原生 SQL。 |
| `deploy/` | 独立服务配置、启动检查、部署和受控资产返修工具。 |
| `tests/`、`tools/` | 回归测试、本地运行和目录同步工具。 |
| `docs/product/`、`docs/ai-handoff/` | 产品决定、验收边界与部署交接。 |

当前低并发 MVP 使用短数据库互斥事务处理账户权益与通知；外部服务请求和图片处理在事务外执行。扩容前需要验证数据库与工作队列并发，不直接增加多个 worker。

后端在同一独立服务中运行制作、付款处理／维护和邮件三个后台循环。任务与通知状态由存储持久化；当前不依赖 Redis 或 Celery。Prompt 活动规范为 `PET_STICKER_PROMPTS.md` 前半部 v0.5，实际适配在 `server/catalog.py`，版本标识为 `v0.9-human-silhouette`。改文档或运行 `tools/sync_catalog.py` 不等于已验收新模型输出；后者会重写 catalog，使用前必须检查差异。

## API 入口

正式基础地址为 `https://api.wisteriasoftware.uk/sticker/api`，本地为 `http://127.0.0.1:4173/sticker/api`。下表路径相对该基础地址；账户身份使用 `HttpOnly` 会话 Cookie，正式模式启用 `Secure`。生成、作品、订单和文件下载仍执行服务端归属与权益检查。Swagger／OpenAPI 页面当前关闭。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /catalog` | 公开风格、商品可用性、当前身份及工作流版本。 |
| `GET /me`、`GET /account/history` | 账户权益、作品及订单记录。 |
| `POST /auth/code`、`POST /auth/verify`、`POST /auth/logout` | 邮箱验证码登录和退出。 |
| `POST /style-previews` | multipart 上传 `photos`（1–3张）和 `request_id`，可传配字、配饰及校准同意选项。 |
| `GET /generations/{jid}` | 查询制作任务及可用结果。 |
| `GET /style-previews/{jid}/{index}` | 读取本人风格参考图。 |
| `POST /generations/{jid}/style` | JSON `{ "style": "<catalog 中的风格 ID>" }`，选定单一风格并继续制作。 |
| `DELETE /style-previews/{jid}` | 取消预览。 |
| `POST /generations/{jid}/claim` | JSON `{ "cells": [1, 2] }`，锁定有资格的免费两张。 |
| `POST /generations/{jid}/share` | 按可用单张与格式生成分享链接。 |
| `POST /generations/{jid}/unlock` | 用一套可用额度解锁本人已完成作品。 |
| `POST /checkout`、`GET /orders/{oid}` | 创建／恢复订单和查询结算状态；可绑定 `generation_id`。 |
| `GET /files/{jid}/{name}` | 经权益或签名链接校验后交付单图、预览或 ZIP。 |
| `POST /webhooks/paddle` | Paddle 签名通知入口，真实通知仅在 live 模式接收。 |
| `POST /generations/{jid}/feedback` | 提交作品反馈。 |
| `DELETE /generations/{jid}/calibration` | 撤回该作品校准同意并执行相应清理。 |

旧 `POST /generations` 保留兼容；正式开启 `EMJO_REQUIRE_STYLE_PREVIEW=true` 后会拒绝绕过四风格预览的请求。`POST /demo/unlock/{jid}` 仅示例模式可用，不能作为正式付款接口。

无需登录即可查看本地工作流标识：

```bash
curl --fail --silent http://127.0.0.1:4173/sticker/api/catalog \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print({k:d.get(k) for k in ("workflow","order_workflow","pack_prompt_version","generation_requires_email","debug_retain_assets")})'
```

## 正式配置与部署

部署步骤见 [deploy/README.md](deploy/README.md)，以顶部最新状态和交接为准；下方保留的旧路径及单阶段说明属于安装历史。现有服务为独立 `emjo.service`，使用独立数据库、数据目录和 loopback 8013 端口；不修改或重启同台账号、语音、Outline 等其他服务。旧 `pet.wisteriasoftware.uk` 是历史站点。

配置以 [.env.example](.env.example) 为参数参考，真实值由服务进程环境注入。程序不自动读取项目 `.env`；正式 systemd 使用其 `EnvironmentFile`，手动启动须显式加载所需环境。

| 配置组 | 关键变量 |
| --- | --- |
| 运行与地址 | `EMJO_MODE`、`EMJO_PUBLIC_URL`、`EMJO_ASSET_URL`、`EMJO_DATA_DIR`、`EMJO_SESSION_SIGNING_SECRET` |
| 独立数据库 | `EMJO_MYSQL_HOST`、`EMJO_MYSQL_PORT`、`EMJO_MYSQL_DATABASE`、`EMJO_MYSQL_USER`、`EMJO_MYSQL_PASSWORD` |
| 生图 | `EMJO_IMAGE_PROVIDER`（默认 `volcengine`，可选 `openai`）、所选服务商的密钥和模型配置、`EMJO_REQUIRE_STYLE_PREVIEW` |
| 支付 | `PADDLE_ENVIRONMENT`、`PADDLE_CLIENT_TOKEN`、`PADDLE_API_KEY`、`PADDLE_PRODUCT_ID`、各商品 `PADDLE_PRICE_*_ID`、`PADDLE_WEBHOOK_SECRET` |
| 邮件 | `RESEND_API_KEY`、`MAIL_FROM`；发件域名须在 Resend 验证。 |
| 抠图、配字与保留 | `EMJO_BACKGROUND_REMOVAL_MODE`、`U2NET_HOME`、`EMJO_FONT_PATH`、`EMJO_DEBUG_RETAIN_ASSETS` |

正式 Paddle 环境值为 `live`。结账前核对 Paddle 的美元基础报价，再打开 Paddle.js。签名通知入队后，后端通过交易读取接口复核完成状态、订单、价格、商品、数量和优惠，确认后授予权益并交付。[套餐与部署条件](docs/product/IOS_APP_DESIGN_2026-12-01.md#19-三套推荐与十美元底价2026-12-03)

正式环境可在服务的 `EnvironmentFile` 设置 `EMJO_IMAGE_PROVIDER=openai` 和 `OPENAI_API_KEY`，新任务即使用 OpenAI 生图，继续依照邮箱、付款及套数规则授予权益。已创建任务沿用其保存的供应商和模型参数，待原服务商任务完成后再移除其凭据。若启用了免费制作日预算，切换服务商时按实测用量更新 `EMJO_COST_PER_GENERATION_CNY`。

线上目前使用本地 rembg／u2netp，不宣称图片模型原生输出透明。启用抠图时另安装 `server/requirements-matting.txt` 并预先配置本地模型；不要让请求临时下载未验收的大模型。正式资源与质量限制见最新交接。

官网只发布前端允许清单和公开 `assets/`，后端代码、环境文件、上传原照与订单资产不进入静态站点。独立仓库推送与官网前端发布是两条流程，`git push` 不会自动完成服务器服务重启。

更新现有后台后，在服务器终端逐行执行，每行按一次回车：

```bash
sudo systemctl restart emjo.service
sudo systemctl is-active emjo.service
```

两条命令之间不要加中文顿号。`active` 只表示服务运行，还应核对正式 `/sticker/api/catalog` 的 `pack_prompt_version`、`generation_requires_email` 和 `debug_retain_assets`，确认实际加载版本。

## 文件交付与透明验收

每套 ZIP 包含47项，同一套九张导出为：

| ZIP 内路径 | 格式与尺寸 |
| --- | --- |
| 根目录 `sticker-1.png` 至 `sticker-9.png` | 512×512 RGBA PNG 母版，保留半透明边缘。 |
| `PNG-256/` | 九张256×256 PNG。 |
| `PNG-240/` | 九张240×240 PNG。 |
| `GIF-240/` | 九张240×240静态透明GIF，二值透明，不是动画。 |
| `WebP-512/` | 九张512×512 WebP。 |
| `grid.png`、`README.txt` | 整套九宫格及使用说明。 |

分享预览的蓝／深色底只用于检查，底色不写进文件。存在 alpha 通道不能证明衣服、头发或配饰完整；应检查内部不误透明、外部无残纸、主体无截断，并分别验证目标聊天软件的发送效果。

用户补充实测：PNG 在 iMessage 正常透明，GIF 在微信正常透明，PNG 在微信仍显示白底；结论仅限已测路径。同一 PNG 从微信另存后与原文件逐字节相同、alpha 完整，因此不把白底等同于源文件永久失去透明度。Mac 微信 PNG 消息显示仍未解决；GIF 可用不能替代 PNG 用户端验收，尚不能断言白底具体来自缩略图、消息容器或绘制阶段。证据见 [质量修订](docs/product/QUALITY_REVISION_2026-10-18.md)。

对明确审核过的历史资产，可使用 `deploy/repair_pack_assets.py` 做仅 alpha 变化的返修。工具要求准确审核哈希、尺寸及全部 RGB 像素相同，先完整备份，再重导出并记录素材版本；不生图、不扣制作次数、不发邮件。操作方法与已应用记录见最新交接，不能将本套人工标注规则自动应用于未知图片。

## 常见问题

| 现象 | 检查方式 |
| --- | --- |
| 直接打开 HTML 后无法制作 | 使用 `tools/run_local.py` 同时启动页面和 FastAPI，而非只启动静态文件服务器。 |
| 本地导出报中文字体缺失 | 安装中文字体，或设置 `EMJO_FONT_PATH` 指向字体文件后重启本地进程。 |
| 本地照片没有改变生成样例 | demo 为固定样例；真实照片生图需要单独配置 live 提供商。 |
| 填写 `.env` 后没有变化 | 程序不自动读取该文件；把变量传入进程环境，正式服务使用自己的 `EnvironmentFile`。 |
| 套餐没有显示 | 检查价格、商品、服务端凭据、webhook secret、client token 及 Paddle 实时报价；缺配置或报价失败的套餐会隐藏。 |
| 余额存在但无法解锁旧作品 | 核对本人 READY 作品、真实 ZIP、有效窗口和后台 `order_workflow`；不要直接改数据库解锁状态。 |
| 已付款但未收到邮件 | 分别核对订单结算复核、作品解锁和邮件队列；纯充值订单没有新作品时不应发送图片。 |
| 服务 active 但界面仍提示后台未更新 | 检查公网 catalog 的版本字段；服务存活不证明新代码已加载。 |
| PNG 在微信显示白底 | 对照同文件的 alpha 与实际发送路径；保留 PNG 母版，已测微信路径可先用 GIF，但 PNG 问题仍需独立验收。 |
| 需要重新制作但原照已删除 | 请重新上传原照；不从已生成贴纸反推原照，不用示例替代。 |

## 隐私与仓库边界

- `doubao/`、`UI/` 是本地实验或设计参考，可能含凭据，整个目录不得提交或发布。
- `.env`、`.env.production`、`.local-data/`、`.local-backups/`、真实用户图、生成素材和模型文件留在私有目录；`.env.example` 只放空值或占位符。
- 生成作品当前暂不删除；后续约30天清理需单独实施并给旧作品过渡窗口，不直接关闭保留开关触发旧过期时间。
- 暂停成品清理不等于无限保存上传原照。原照仍按既有隐私规则删除；重新生成需要原照，不用现有贴纸或固定样例替代。

## 文档入口

- [本轮作品、订单与交付修复交接](docs/ai-handoff/order-work-fulfillment-2026-10-19.md)
- [最新部署与返修交接](docs/ai-handoff/quality-v09-matting-repair-2026-10-19.md)
- [邮箱、免费体验、全额优惠及保留策略](docs/product/DECISIONS_2026-10-18.md)
- [作品、订单、套数余额与交付关系](docs/product/ORDER_WORKS_2026-10-19.md)
- [透明图片与九格表现力要求](docs/product/QUALITY_REVISION_2026-10-18.md)
- [完整主体分离与排版合同](docs/product/IMAGE_LAYOUT_CONTRACT.md)
- [Prompt v0.5 模块库及执行补充](PET_STICKER_PROMPTS.md)：历史 v0.1 附录不注入活动模板。
- [十三种候选风格研究](docs/research/sticker-styles-2026-10-02.md)
- [贴纸完整性、透明导出及平台研究](docs/research/sticker-quality-and-platform-formats-2026-10-17.md)：2026-10-17核查及后续实测补充，不作为所有平台导入均已通过的证明。
- [独立服务部署说明](deploy/README.md)
