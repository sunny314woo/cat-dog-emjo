# 贴纸完整性、透明导出与参考项目核查

核查日期：2026-10-17。范围：当前本地代码、既有猫咪样例九张、历史真实生成备份、平台官方文档及开源仓库。没有新增付费生图，没有修改业务代码或部署，没有上传用户照片到竞品。

> 2026-10-19补充：用户已实测PNG在iMessage透明、GIF在微信透明、PNG在微信仍不透明。下文“尚未实机测试”描述的是10月17日当时的状态；现行证据与未解决项以[质量修订记录](../product/QUALITY_REVISION_2026-10-18.md#2026-10-19-用户补充实测)为准。微信PNG目标仍未通过，不能用GIF通过或原文件alpha完整替代。

## 结论

1. 当前方案按 alpha 轮廓提取，再放入独立画布，已避免直接九等分的一类截断，但**不能承诺耳朵、脑袋、尾巴完整**。本次复现了源图触边、低 alpha 尾巴被删、白底残留仍通过的情况。
2. 本地文件可以真实透明。已检查的九张样例 PNG、240 PNG/GIF、WebP 均有透明通道/透明索引。透明文件合格不等于抠图边缘合格，更不等于手机导入聊天软件后仍然透明。
3. 推荐以 RGBA PNG 为正式母版，按平台另做导出。GIF 只有二值透明，不能保留 PNG 的半透明毛发边缘。转换 GIF 不会修复主体缺失。
4. 最值得优先研究的是 **rembg/BiRefNet 的抠图实现、sticker-convert 的平台导出配置，以及 Sticker.ly 的导入体验**。未验证任何参考项目能自动保证九宫格主体完整。

## 一、当前实现与已复现问题

### 实际链路

`server/imaging.py:84` 的 `prepare_pack`：全图透明比例检查 → 必要时 rembg → `extract_subjects` → `fit_subject` → 叠字 → PNG/GIF/WebP → ZIP。

`server/slicing.py:8` 的提取基于半分辨率 alpha、阈值 128（rembg 后 160），大连通区域作为九个主体，小区域按最近中心归属。掩模恢复仅使用固定 `MaxFilter(7)`。`fit_subject` 等比缩放后排入透明画布，主体原则上留约 7% 边距。

### 复现结果

以下为人工构造的回归输入，不冒充真实模型结果。三个输入都完整运行了 `prepare_pack(..., strict_boundaries=True)`，均返回九张成功结果。

| 回归输入 | 实测 | 说明 |
| --- | --- | --- |
| 第一个主体的头部连接到母图上边缘 | 母图上边缘有 41 个明显前景像素，仍成功；最终成品重新出现外边距 | 重新排版会掩盖源图已经触边的事实，外边距不能作为完整性证明 |
| 连接在身体上的 alpha=120 细尾巴 | 原有 976 个尾巴像素只保留 108 个，丢失 868 个，仍成功 | 高阈值核心加固定膨胀会截短低置信度部位；丢失的像素未必都是背景噪声 |
| 第一格主体带完整白色矩形背景，其余八格透明 | 全图透明检查、九主体提取均成功；第一张保留白色背景块 | 全图透明比例只证明“有一些透明”，不证明每张主体外部全部透明 |

`strict_boundaries` 参数当前没有在函数体中使用；`validate_grid_boundaries` 函数也没有被调用。这不能通过简单恢复三等分线校验解决：完整尾巴跨逻辑格线但没有粘连，原本就应该被保留。

另外，第一阶段 `prepare_styles` 仍然直接四等分风格母图，缺少轮廓完整性检查；选中的风格参考本身也有裁断风险。

### 抠图模型的处理尺度

本项目 `server/matting_worker.py` 固定 `u2netp`，`server/requirements-matting.txt` 固定 rembg 2.0.67。该版本官方源代码的 [u2netp 输入是 320×320](https://github.com/danielgatis/rembg/blob/v2.0.67/rembg/sessions/u2netp.py)。整张九宫格一起处理时，每格在模型输入里仅约 107×107 像素，细节随后放大回原图。这是细毛、耳尖、尾巴不稳的合理原因之一，尚未通过换模型对照确认其贡献。

同版本 [BiRefNet-General 适配器使用 1024×1024 输入](https://github.com/danielgatis/rembg/blob/v2.0.67/rembg/sessions/birefnet_general.py)，可作为对照。不能据此承诺在本项目样例上一定更好或适合当前共享服务器的资源限制。

## 二、既有九张文件检查

本地 mobile-qa 的 provider-output 与 `assets/cat-grid.png` 文件哈希一致，是固定样例，不是本次或最新线上生成。逐张检查结果如下。

| 编号 | PNG512 完全透明像素 | 成品最小透明边距 | GIF240 完全透明像素 | WebP 字节数 |
| --- | ---: | ---: | ---: | ---: |
| 1 | 56.83% | 15 px | 59.09% | 62,486 |
| 2 | 58.39% | 15 px | 60.65% | 59,056 |
| 3 | 58.34% | 17 px | 60.49% | 61,192 |
| 4 | 50.28% | 29 px | 52.47% | 71,494 |
| 5 | 54.63% | 17 px | 56.70% | 63,350 |
| 6 | 61.59% | 16 px | 63.90% | 57,740 |
| 7 | 56.55% | 23 px | 58.52% | 61,084 |
| 8 | 61.72% | 36 px | 63.80% | 67,504 |
| 9 | 57.34% | 22 px | 59.33% | 58,266 |

九张当前导出没有被最终 512 画布边缘再次切断；目视可见的主要耳朵、脑袋、身体、尾巴和爱心均在各自成品中。母图上排耳尖留白很少；边缘存在低 alpha 像素，不能仅凭触边像素就断言耳朵已缺失。

对猫咪源图和轮廓保留范围比对：97,522 个非零 alpha 像素在提取后丢失，其中原 alpha>128 的为 84 个。大量低 alpha 丢失可能包括背景噪声，也可能包括细毛，**此数值不能直接解释为丢失了 97,522 个有效主体像素**。

历史真实人像备份按当前提取逻辑重放，九张头顶与左右发辫没有发现新的明显截断；下方衣服的水平收尾已存在于原始九宫格构图中，不是单张画布新增的截断。绿色底检查仍可见部分底部白边/碎片，说明真实透明与干净抠图需要分开验收。

2026-10-11 留存的真实 PNG512：46.46% 像素 alpha=0，3.12% 为半透明，50.42% alpha=255，最小透明边距 17px。合成到绿色和深色底后，外围真实透明，白色描边和白衣仍可见。对应 GIF 解码后也有透明背景；iPhone/微信实际保存与发送链路本轮未测试。

局部验证：`python3 -m pytest tests/test_gif_encoding.py tests/test_mobile_exports.py tests/test_mvp.py tests/test_style_workflow.py -q`，35 项通过。这些测试不能替代真实生成质量验收。

本轮指标和诊断图片位于被忽略的 `.local-data/quality-audit-20261017/`，只作本地核查，原图未覆盖。私有备份及包含人像的诊断图不应复制到公开网站。

## 三、格式与平台要求

表中区分制作源文件、平台贴纸格式和导入流程，避免把“能下载图片”写成“自动进入表情面板”。

| 平台/用途 | 静态 | 动态 | 关键要求或限制 |
| --- | --- | --- | --- |
| 项目正式母版 | RGBA PNG | 当前不生成动态 | 支持平滑半透明边缘；当前 512×512 |
| WhatsApp 贴纸包 | WebP | 动态 WebP | 精确 512×512；静态≤100KB，动态≤500KB；每包3–30张，静态与动态分包；需对应导入流程。[官方要求](https://github.com/WhatsApp/stickers/tree/main/Android#sticker-art-and-app-requirements) |
| Telegram 贴纸 | PNG 或 WebP 上传 | TGS 矢量动画 / WebM 视频 | 静态至少一边精确512，另一边≤512；通过贴纸编辑器或 @Stickers 导入，不把普通GIF当作正式动态贴纸格式。[官方说明](https://core.telegram.org/stickers) |
| iMessage 原生贴纸包 | 透明素材优先 PNG | APNG / GIF 等 | Apple 接受 PNG/APNG/GIF/JPEG/HEIC/HEICS；单文件<500KB；原生包推荐@3x：300、408、618px。[官方文档](https://developer.apple.com/documentation/messages/adding-your-sticker-packs-to-messages) |
| Instagram Stories/Reels | Cutouts 从照片/视频创建自定义贴纸 | GIPHY 路径使用透明动画 GIF | Meta 未在已核实页面给出一个通用本地贴纸包导入格式；GIPHY要求至少2帧、首帧至少20%透明、循环；当前单帧GIF不满足该动态要求。[Meta](https://about.fb.com/news/2024/05/new-stickers-in-instagram-stories/)、[GIPHY规格](https://support.giphy.com/hc/en-us/articles/360019683472-Sticker-Best-Practices)、[Instagram使用流程](https://support.giphy.com/hc/en-us/articles/360020330271-How-To-Use-Stickers-in-Instagram-Stories) |
| LINE Creators Market | PNG | APNG，见单独动画规范 | 静态最大370×320，每张≤1MB，透明背景；数量规格与我们的九张商品不同。[静态官方规范](https://creator.line.me/en/guideline/sticker/)、[动态官方规范](https://creator.line.me/en/guideline/animationsticker/) |
| Signal | PNG / WebP | APNG | 每张≤300KB，缩放至512×512，动画≤3秒；官方明确不上传GIF。[官方规范](https://support.signal.org/hc/en-us/articles/360031836512-Stickers) |

### 微信：不能把格式和发送通道混为一谈

- 文件层面：PNG 和 GIF 都能表示透明。PNG 能保留0–255的 alpha；GIF只有透明/不透明两种状态，且调色板有限，转换后细毛或水彩边缘可能变硬。
- 当前项目同时导出 PNG512、PNG240、单帧透明 GIF240。GIF仍然是静态图，不是动态表情。
- “相册中发送一张普通图片”“导入自定义表情后发送”“微信表情开放平台上架”是三种不同流程。不能拿其中一种流程的格式要求或成功经验替代另一种验收。
- 本次微信官方制作规范页无法完成核实，浏览器访问被站点安全策略拦截。网上关于主图/缩略图、大小及专辑数量的资料存在冲突，本报告不将第三方汇总写成当前官方规则，也不声称微信只接受GIF。
- 本项目建议保留 PNG 母版，并提供 GIF 兼容导出；以实际 iPhone/Android 的自定义表情导入与聊天接收效果确认微信交付方案。不得把当前240px导出尺寸说成所有微信使用场景的统一限制。

## 四、开源参考及采用顺序

| 项目 | 与本项目有关的能力 | 建议 |
| --- | --- | --- |
| [rembg](https://github.com/danielgatis/rembg) + [BiRefNet](https://github.com/ZhengPeng7/BiRefNet) | 多模型抠图，BiRefNet面向高分辨率精细分割；当前依赖版本已有适配器 | 第一优先级：与u2netp跑同一批失败母图，对比耳尖/尾巴、白衣、残留背景、耗时和内存。BiRefNet仓库为[MIT](https://github.com/ZhengPeng7/BiRefNet/blob/main/LICENSE)，具体模型权重仍应按来源核对 |
| [transparent-background / InSPyReNet](https://github.com/plemeri/transparent-background) | 开源背景移除，提供Python接口；仓库为[MIT](https://github.com/plemeri/transparent-background/blob/main/LICENSE) | 第二候选抠图基线，先验证，不直接替换线上 |
| [SAM 2](https://github.com/facebookresearch/sam2) | 图像/视频主体分割，开放可本地部署的交互演示；代码和checkpoint为Apache 2.0 | 可研究九主体分离、定位或调试纠错；它不是专门的毛发alpha抠图工具，也不能恢复母图没画出的耳朵/尾巴。不据此新增用户逐张修图产品流程 |
| [sticker-convert](https://github.com/laggykiller/sticker-convert) | Python，多平台转换/压缩，透明静态/动态贴纸，支持生成iMessage工程 | 最值得研究平台导出；[compression.json](https://github.com/laggykiller/sticker-convert/blob/master/src/sticker_convert/resources/compression.json) 可参考尺寸、格式、大小与压缩参数结构。仓库GPL-2.0，不能当MIT直接复制合并 |
| [WhatsApp/stickers](https://github.com/WhatsApp/stickers) | 官方Android/iOS示例，文件要求及贴纸包导入 | 导入机制和文件验收的首选基准；H5下载一个WebP不等于完成原生包导入 |
| [StickerBaker](https://github.com/cbh123/stickerbaker) | 公开AI贴纸应用，生成队列、回调、结果存储和实时展示 | 可读其产品实现；它是文本生贴纸、Phoenix/Elixir技术栈，不是本项目两阶段原照九宫格的直接替代。已查看根目录和README，未确认明确LICENSE，不直接移植代码 |

以上均为代码/文档核查，没有安装或运行新模型；不能给出“哪一个已解决本项目失败图”的性能结论。

## 五、竞品与适合分析的问题

以下能力来自官网或开发者商店描述，均不是本轮付费生成、下载和导入的实测结果。

| 产品 | 公开能力 | 适合分析 |
| --- | --- | --- |
| [Sticker.ly](https://apps.apple.com/us/app/sticker-ly-sticker-maker/id1458740001) | 自动抠图、文字、WhatsApp/Telegram导出、可分享表情包 | 优先看完成切图后的预览确认和导入体验；不能由公开界面推断其内部算法 |
| [KakaMeme](https://www.kakameme.com/whatsapp-sticker-maker) | 一张参考照片生成12张反应图，透明PNG源文件；明确将下载和WhatsApp导入分开 | 与我们的原照身份一致性、批量生成、透明单图、导入说明相关 |
| [StickerPackAI](https://stickerpackai.com/) | 一张宠物图→3×3→九张PNG→ZIP | 流程与本项目最接近；应重点实测其切图是否仅等分、跨格尾巴如何处理、下载是否真透明。官网FAQ提及本地默认mock，成熟度未证实 |
| [Stickfur](https://stickfur.com/) | 六张同一只猫的不同动作、透明PNG及打印物料 | 观察轮廓、白色描边和单张交付，但其定位含打印，不是纯聊天贴纸产品 |
| [FurEver Stickers](https://fureverstickers.com/) | 宠物照片、六主题预览、实体乙烯基贴纸 | 适合参考上传与付费前预览；实体商品不是透明聊天格式和自动导入的主要对标 |

“逆向分析”在这里优先指对照公开产品体验、公开样例、原始下载文件及公开代码。公开展示九宫格不能证明其内部切图方法，也不能证明其交付没有裁断。

## 六、针对当前问题的执行建议

1. 将过去断耳、断头、断尾的实际母图和对应切图组成失败样本集；分别标注“母图已缺失”“抠图误删”“主体分离误归属”“最终排版切断”，不要仅统计是否有九张。
2. 增加母图外边缘主体触边检测、提取前后有效前景损失检测、每张外围背景检查和相邻主体污染检查。低置信度细尾巴不能只靠提高阈值和固定膨胀处理。
3. 改进完整轮廓恢复和归属，再在同样样本上比较u2netp、BiRefNet/InSPyReNet。可研究扩大主体检测区域后的局部精细抠图，不能先硬等分截掉跨格部位；这仍是本地后处理，不增加逐张AI生图调用。
4. PNG作为唯一正式母版，各平台导出增加尺寸、体积、alpha、帧数的独立验收。当前WebP固定quality=80，没有自动保证任意结果都≤100KB。
5. 微信以真实手机按“下载原文件→导入自定义表情→发送→接收端浅/深色背景”的完整路径验收。仅浏览器预览、文件扩展名或ZIP字节一致不足以代表微信通过。

这组建议保留目前两次生图、不逐张AI补画的产品约束。源图已经缺失的部位只能判定不合格，增加画布留白或更换PNG/GIF无法恢复。
