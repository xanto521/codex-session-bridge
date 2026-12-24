# codex-session-bridge

[English](README.md) | **简体中文**

可移植的 AI Agent Skill（`SKILL.md`）：让本机 Agent 通过命令行查询并接续 OpenAI Codex 桌面端与 CLI 会话。

Codex 桌面端（已并入 ChatGPT.app）与 `codex` CLI 共用 `~/.codex/sessions` 下的 rollout 存储。本 skill 把相关的操作方法——会话发现、生效参数核对、非交互式 `codex exec resume`、app-server 通道、限额字段与常见坑——整理成可移植的技能包，并附带一个只依赖 Python 3 标准库的辅助脚本（无第三方依赖）。

## 能做什么

- **列会话**：按最后活跃时间列出最近的 Codex 会话，区分 CLI 来源（`codex_cli_rs`、`codex-tui`）与桌面端来源（`Codex Desktop`）。
- **看参数**：读取任意会话当前生效的 `model`、`effort`、`approval_policy`、`sandbox_policy`、`cwd`。
- **用 CLI 接续桌面端会话**：桌面端与 CLI 共用同一份 rollout 文件，`codex exec resume <UUID>` 可原地续写桌面端对话；会话参数自动继承，并优先于 `config.toml` 默认值。
- **非交互优先**：解释为什么 TUI（`codex resume`）只适合人工交互、为什么脚本和 Agent 应该用 `codex exec resume`，并说明如何规避 `--last`、stdin、非信任目录等坑。
- **限额与 app-server 说明**：记录实测的 `rate_limits` 快照字段、app-server 入口，以及 5 小时额度重置后自动续跑的方案稿（探针 → 定时 → 只发一次 → 验收；**尚未在真实限额下验证**）。

## 环境要求

- macOS 或 Linux（已在 macOS `/bin/zsh` 上验证）
- 本机可用 Codex：ChatGPT.app 内置 Codex CLI，或独立安装的 `codex` CLI（已验证 `codex-cli 0.180.0-alpha.5.x`，已登录）
- Python 3（仅标准库）用于运行辅助脚本
- 类 `bash` / `zsh` 的 shell

## 安装

把整个目录 clone（或复制）到目标 Agent 的 skills 目录：

```bash
# 通用 / Codex CLI（本机实测从 ~/.agents/skills 加载 skill）
git clone https://github.com/xanto521/codex-session-bridge.git ~/.agents/skills/codex-session-bridge

# Claude Code
git clone https://github.com/xanto521/codex-session-bridge.git ~/.claude/skills/codex-session-bridge

# WorkBuddy
git clone https://github.com/xanto521/codex-session-bridge.git ~/.workbuddy/skills/codex-session-bridge
```

任何支持加载 `SKILL.md` 的 Agent 也可以直接手动复制该目录。

## 快速开始

```bash
# 最近 3 天 CLI 来源的会话
python3 scripts/codex_sessions.py list --source cli --days 3

# 最近 3 天桌面端来源的会话
python3 scripts/codex_sessions.py list --source desktop --days 3

# 查看某条会话的参数与最近消息
python3 scripts/codex_sessions.py show <SESSION_ID>

# 用 CLI 接续桌面端会话（非交互；参数自动继承）
cd "<会话原 cwd>"
codex exec resume --skip-git-repo-check <SESSION_ID> "<指令>" < /dev/null
```

脚本支持 `CODEX_HOME` 环境变量（默认 `~/.codex`）。完整流程、参数继承证据、app-server 细节与限额续跑方案见 [`SKILL.md`](SKILL.md) 与 [`references/codex-internals.md`](references/codex-internals.md)。

## 工作原理

### 共用的会话存储

| 用途 | 位置 |
| --- | --- |
| Rollout 转录（权威记录，桌面端与 CLI 共用） | `~/.codex/sessions/<YYYY>/<MM>/<DD>/rollout-*.jsonl` |
| 会话索引（有滞后，可能漏收 CLI 会话） | `~/.codex/session_index.jsonl` |
| 全局配置 | `~/.codex/config.toml` |
| 内置 CLI（ChatGPT.app） | `/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex` |

活跃时间按每个 rollout 文件内最后一条 `timestamp` 排序，而不是文件 mtime。会话来源看 `session_meta.originator`：

| originator | 含义 |
| --- | --- |
| `Codex Desktop` | ChatGPT.app 内的 Codex 桌面端 |
| `codex_cli_rs` | CLI，含 IDE 或第三方客户端以 CLI 方式启动的会话 |
| `codex-tui` | 终端 TUI 会话 |
| `hapi` 等 | 其它外部壳——不计入 CLI / 桌面端口径 |

### 参数继承

`codex exec resume` 会读取会话里最后一次 `turn_context`，并继承：

| 参数 | 是否继承 | 说明 |
| --- | --- | --- |
| `model` | 是 | 覆盖 `config.toml` 默认值 |
| `effort` | 是 | 如 low / medium / high |
| `approval_policy` | 是 | 如 `on-request` / `never` |
| `sandbox_policy` | 是 | 如 `workspace-write` / `danger-full-access` |
| `cwd` | 是 | 会话工作目录 |
| `active_permission_profile` | 是 | 新 `turn_context` 同步写回一致值 |
| `approvals_reviewer`、`summary`、verbosity | 未验证 | 不要依赖 |

显式命令行参数会覆盖继承值：`-m <model>`、`--effort <level>`、`-c key=value`；TUI 还支持 `-s <sandbox>` 与 `-a <approval>`。

### TUI 与非交互模式

- `codex resume <UUID>` 是全屏 TUI（alternate screen + ANSI 控制序列），会占满终端、在管道中输出无法解析、在非 TTY 环境中会阻塞；只适合人工交互。
- `codex exec resume <UUID> "<prompt>" < /dev/null` 输出答复后退出，是脚本与 Agent 的推荐方式；加 `--json` 可得 JSONL 事件流，加 `-o <file>` 可保存最终消息。

## 脚本参考

```text
python3 scripts/codex_sessions.py list [--days N] [--source cli|desktop|all]
                                       [--cwd SUBSTR] [--limit N] [--json]
                                       [--no-dedupe]
python3 scripts/codex_sessions.py show <SESSION_ID> [--messages N] [--json]
```

- `--days N`：只扫描最近 N 天内修改的 rollout 文件（`0` 表示不限；默认 `3`）。
- `--source`：`cli` = `codex_cli_rs` + `codex-tui`；`desktop` = `Codex Desktop`；`all` = 全部。
- 共享同一 `session_id` 的 fork rollout 默认去重保留最后活跃的一个文件；加 `--no-dedupe` 列出所有文件。
- `show` 打印元数据、最后一次 `turn_context` 参数与最近 user/assistant 消息；`--json` 输出完整解析结果。

## 安全提醒

- **full 权限会被继承**：桌面端会话若为 `approval_policy=never` + `sandbox_policy=danger-full-access`，用 CLI 续跑后同样无沙箱、无审批。接续前先用 `show` 核对参数，必要时显式传参收紧权限。
- **不要同时用桌面端和 CLI 写同一条会话**：并发写会导致冲突或会话分叉。
- **探测优先用一次性 / 验证会话**：失败或测试性的续跑可能往会话里追加真实 user 回合，绝不要拿目标会话当限额探针。
- 优先加 `--all` 或显式传 UUID，不要依赖受 cwd 过滤影响的 `--last`。

## 5 小时限额自动续跑（方案稿，待实测）

skill 里记录了一套「探针 → 定时 → 只发一次 → 验收」的流程，用于在 5 小时额度窗口重置后自动续跑目标会话：

1. 从 rollout 的 `event_msg → token_count → rate_limits` 读取最新快照：`primary`（5 小时窗口，含 `used_percent` 与 unix 秒的 `resets_at`）、`secondary`（每周窗口）与 `rate_limit_reached_type`。
2. 在 `resets_at` + 2~3 分钟处建一次性定时任务。
3. 先用一次性会话做探针；确认通过后再通过 `codex exec resume` 向目标会话发送指令，**只发一次**。
4. 回读目标 rollout 中新增的 assistant 回合与 `task_complete` 事件做验收。

该流程尚未在真实 Codex 限额下跑通；待实测清单见 [`references/codex-internals.md`](references/codex-internals.md) 第 9 节。

## 目录结构

```text
codex-session-bridge/
├── SKILL.md                       # Skill 主文件：流程、规则、故障排查
├── references/
│   └── codex-internals.md         # rollout 结构、实测证据、限额与 app-server 说明
├── scripts/
│   └── codex_sessions.py          # 会话列表 / 参数查看脚本（Python 3 标准库）
├── README.md                      # 英文 README
└── README.zh-CN.md                # 中文 README（本文件）
```

## 状态

- 事实核对时间：2026-12-24；对应 `codex-cli 0.180.0-alpha.5.x`（版本随 ChatGPT.app 自动更新变化）。
- 5 小时额度自动续跑流程为**待实测**设计稿；清单见 `references/codex-internals.md` 第 9 节。
