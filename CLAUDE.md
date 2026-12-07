# My Pet Stickers · Claude Code 项目入口

@AGENTS.md

## 工作位置

- 在 `/Users/wufengyu/Projects/wisteria-suite/apps/emjo` 启动 Claude Code 和 Codex。这里是独立 Git 仓库，`origin` 为 `git@github.com:sunny314woo/cat-dog-emjo.git`，主分支为 `main`。本项目的 Git 命令和文件写入都在此目录进行，中文沟通。
- 正式 H5 为 `https://wisteriasoftware.uk/sticker/`，正式 API 为 `https://api.wisteriasoftware.uk/sticker/api`。`pet.wisteriasoftware.uk` 是历史站点。
- 首次接手读 [项目状态与开发交接](docs/ai-handoff/claude-code-codex-2026-11-19.md)，然后用 `git status --short --branch` 和 `git diff --stat` 核对眼前的工作区。发布状态以当次实测和部署证据为准。
- V2.3 中的早期流程以之后的用户决定更新。正式制作已改为邮箱验证前置，未付款生成作品继续保留。各项决定的出处见交接稿。
- 用户的网络约束同样适用于委派任务。保持当前 VPN、TUN、系统代理和流量模式。若确需调整，先向用户说明目标域名、规则、配置位置和影响，得到明确授权后只改对应的最小范围规则。

## 分工与交付

1. **Claude Code 主持开发。** 与用户对齐目标和优先级，查阅现有实现和产品决定，把任务写成可验收的小改动。每次委派带上工作目录、现有改动、文件范围、目标行为、边界场景和验证命令。
2. **Codex 负责实现。** 按委派范围核查入口和调用方，修改代码并跑针对性测试。交回修改文件、行为变化、测试命令和结果，以及仍需实测的事项。发现与现有改动冲突时，保留现场并向 Claude Code 说明。
3. **Claude Code 负责复核。** 委派后等待本轮结果，查看实际 diff，区分任务前已有改动和本轮变化，复跑关键验证。复核发现的问题继续交给 Codex 修正，验收后用中文向用户说明结果。
4. 共享工作区里由 Codex 完成一轮写入，Claude Code 再复核。接手时记录并保留已有改动和未跟踪文件，涉及同一文件时通过实际 diff 确认边界。推送、发布、生产重启、生产订单或发信操作按用户本次授权执行。

## 从 Claude Code 调用 Codex

Claude Code 用 Bash 调用本机 `codex exec`。两端共享同一份工作区文件，各自保存会话。用任务说明、实际 diff 和测试结果交接上下文。`codex` 不在 Bash 的 `PATH` 时，可用本机路径 `/Users/wufengyu/.npm-global/bin/codex`。

首次做只读核查时，可直接运行以下命令。

```bash
codex exec --cd /Users/wufengyu/Projects/wisteria-suite/apps/emjo \
  --sandbox read-only - <<'CODEX_TASK'
先读 AGENTS.md 和 docs/ai-handoff/claude-code-codex-2026-11-19.md。
仅查看本仓库的 Git 状态、相关代码与文档。按「已提交、未提交、生产实测」汇报现状，
给出一个可独立验收的下一步任务及其验证命令。保持本地和生产状态，使用中文。
CODEX_TASK
```

委派实现时用 `--sandbox workspace-write`，把正文换成下面的任务内容。长任务可通过 Claude Code 的后台 Bash 运行，拿到结果后再复核或开启下一轮写入。任务正文只传工作所需的项目上下文，敏感配置仅引用变量名。

```text
任务与预期行为：……
已有改动和须保留的行为：……
可修改范围：……
验收场景与验证命令：……
交回文件、改动摘要、命令及结果、待验证项，并报告会影响验收的冲突。
```

调用方式参考 [Claude Code 项目指令](https://code.claude.com/docs/en/memory#import-additional-files) 和 [Codex 非交互模式](https://developers.openai.com/codex/noninteractive)。
