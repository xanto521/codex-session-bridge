# codex-session-bridge

可移植的 AI Agent Skill：让本机 Agent 通过 `codex` CLI 查询并接续 OpenAI Codex 桌面端（ChatGPT.app 内置的 Codex Desktop）与 CLI 会话。

> Portable agent skill (SKILL.md) for inspecting and resuming OpenAI Codex Desktop/CLI sessions locally.

## 能做什么

- **列会话**：按最后活跃时间列出 Codex 会话，区分 CLI 来源（`codex_cli_rs` / `codex-tui`）与桌面端来源（`Codex Desktop`）。
- **看参数**：读取某条会话当前生效的 `model`、`effort`、`approval_policy`、`sandbox_policy`、`cwd`。
- **CLI 接续桌面端会话**：桌面端与 CLI 共用 `~/.codex/sessions` 的 rollout 存储，`codex exec resume <UUID>` 可直接续写桌面端对话；参数默认自动继承（覆盖 `config.toml` 默认值）。
- **非交互优先**：明确 TUI 只适合人工交互，脚本 / Agent 一律走 `codex exec resume`，并给出规避 `--last`、stdin、非信任目录等坑的做法。
- **限额与通道**：记录 `rate_limits` 快照字段、app-server 通道信息，以及 5 小时额度重置后的「探针 → 定时 → 只发一次 → 验收」自动续跑方案（待实测）。

## 安装

把整个目录复制（或 clone）到目标 Agent 的 skills 目录：

```bash
# 通用
git clone https://github.com/xanto521/codex-session-bridge.git ~/.agents/skills/codex-session-bridge

# Claude Code
git clone https://github.com/xanto521/codex-session-bridge.git ~/.claude/skills/codex-session-bridge

# WorkBuddy
git clone https://github.com/xanto521/codex-session-bridge.git ~/.workbuddy/skills/codex-session-bridge
```

要求：本机装有 Codex（桌面端 ChatGPT.app 内置 CLI 或独立 CLI 均可）；脚本只依赖 Python 3 标准库；macOS / Linux。

## 快速开始

```bash
# 最近 3 天 CLI 来源会话
python3 scripts/codex_sessions.py list --source cli --days 3

# 最近 3 天桌面端会话
python3 scripts/codex_sessions.py list --source desktop --days 3

# 查看某条会话的参数与最近消息
python3 scripts/codex_sessions.py show <SESSION_ID>

# 用 CLI 接续桌面端会话（非交互；参数自动继承原会话）
cd "<会话原 cwd>"
codex exec resume --skip-git-repo-check <SESSION_ID> "<指令>" < /dev/null
```

脚本支持 `CODEX_HOME` 环境变量（默认 `~/.codex`）。完整流程、参数继承证据、app-server 细节与 5 小时限额续跑方案见 [`SKILL.md`](SKILL.md) 与 [`references/codex-internals.md`](references/codex-internals.md)。

## 目录结构

```text
codex-session-bridge/
├── SKILL.md                       # Skill 主文件（流程、规则、故障排查）
├── references/
│   └── codex-internals.md         # rollout 结构、实测证据、限额与 app-server 细节
└── scripts/
    └── codex_sessions.py          # 会话列表 / 参数查看（Python 3 标准库）
```

## 安全提醒

- 桌面端会话若是 full 权限（`approval_policy=never` + `sandbox_policy=danger-full-access`），CLI 续跑后同样无沙箱、无审批；接续前先用 `show` 核对参数，必要时显式收紧。
- 不要与桌面端同时写同一条会话（双写冲突 / 分叉）。
- 不要把 CLI 接续产生的额外回合误当成用户输入；自动化测试优先用一次性验证会话。

## 状态

- 事实核对时间：2026-12-24；Codex CLI 版本 `0.180.0-alpha.5.x`（随 ChatGPT.app 自动更新）。
- 5 小时额度自动续跑方案为**待实测**设计稿，清单见 `references/codex-internals.md` 第 9 节。
