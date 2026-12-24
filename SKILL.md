---
name: codex-session-bridge
description: 在本机查询、读取并用 CLI 接续 OpenAI Codex 会话（ChatGPT 桌面端内置的 Codex Desktop 与 codex CLI 共用同一份会话存储），覆盖最近活跃会话列表、会话参数核对（model / effort / 审批与沙箱权限）、用 codex resume 或 codex exec resume 接续桌面端会话、app-server 通讯通道、常见故障排查，以及 5 小时额度用尽后的探针检测与定时自动续跑方案（待实测）。Use when asked to list recent Codex conversations, continue a Codex Desktop session from the command line, inspect a Codex session's settings, diagnose Codex CLI/Desktop communication, or set up auto-resume after a Codex usage limit resets on macOS.
agent_created: true
---

# Codex 本机通讯与会话接续

## 概述

Codex 桌面端（已并入 ChatGPT.app）与 `codex` CLI 共用同一份会话 rollout 存储（`~/.codex/sessions`）。因此本机程序/AI Agent 可以通过 CLI 读取桌面端会话、核对参数，并用 `codex exec resume` 或 `codex resume` 直接接续桌面端对话，默认自动继承原会话的模型、推理强度、审批与沙箱权限。

本 skill 提供一套可移植的操作流程和一个只依赖 Python 3 标准库的辅助脚本，适用于「查 Codex 会话 / 续跑 Codex 桌面端会话 / 排查 Codex 通讯」类任务。

## 适用场景

- 列出最近活跃的 Codex 会话（区分 CLI 来源与桌面端来源）。
- 从终端/脚本接续一条 Codex Desktop 会话并发送指令。
- 核对某条会话当前生效的 `model`、`effort`、`approval_policy`、`sandbox_policy`。
- 排查 `codex: command not found`、resume 卡住、非 git 目录报错、app-server / 限额查询等问题。

## 必读的七条结论（已实测）

1. 桌面端 = `/Applications/ChatGPT.app`，内置 CLI 在 `Contents/Resources/codex-cli/`（二进制 `CodexCLI.app/Contents/MacOS/codex`，官方入口 `bin/codex`）；桌面端与 CLI 共用 `~/.codex/sessions/<YYYY>/<MM>/<DD>/rollout-*.jsonl`。
2. 来源看 `session_meta.originator`：`Codex Desktop`、`codex_cli_rs`、`codex-tui`（另有 `hapi` 等外部壳，别混入 CLI/桌面口径）。
3. CLI 可以接续桌面端会话：`codex exec resume <UUID> "<prompt>"`（非交互/脚本）或 `codex resume <UUID>`（TUI）。
4. **参数自动继承**：resume 时默认沿用会话最后一次 `turn_context` 的 `model`、`effort`、`approval_policy`、`sandbox_policy`、`cwd`，优先于 `~/.codex/config.toml` 的全局默认；不需要也不应盲目重传。显式 `-m` / `--effort` / `-s` / `-a` 才会覆盖。
5. **权限照单全收**：桌面端会话若是 full 权限（`approval_policy=never` + `sandbox_policy=danger-full-access`），CLI 续跑后同样无沙箱、无审批。接续前先看参数，确认这是用户想要的权限；要收紧用 TUI 的 `-s read-only|workspace-write`。
6. 三个必带操作：`cd` 到会话原 `cwd`；命令加 `--skip-git-repo-check`（非 git / 非信任目录）；重定向 `< /dev/null` 关闭 stdin（否则停在 `Reading additional input from stdin`）。
7. **不要与桌面端同时写同一会话**（双写冲突/分叉）；用显式 UUID，别用 `--last`（它受 cwd 过滤影响，容易选错）。

## 标准流程

### 第 1 步：确认 codex 可用

```bash
command -v codex || ls -la /opt/homebrew/bin/codex /usr/local/bin/codex ~/.local/bin/codex
codex --version
```

- 若 `codex` 不在 PATH（精简 PATH / 非交互 shell 常见），直接用绝对路径 `/opt/homebrew/bin/codex` 或 `/usr/local/bin/codex`。
- 本机已建链接（2026-12-23）：`/usr/local/bin/codex` → 二进制（12-13 建）；`/opt/homebrew/bin/codex`、`~/.local/bin/codex` → 官方 `bin/codex` wrapper。
- 版本会随 ChatGPT.app 自动更新（2026-12-24 查为 `codex-cli 0.180.0-alpha.5.1`），路径结构稳定。

### 第 2 步：找会话

用随附脚本（相对于本 skill 目录；任何 cwd 均可执行，遵守 `$CODEX_HOME`，默认 `~/.codex`）：

```bash
# 最近 3 天 CLI 来源（codex_cli_rs + codex-tui）
python3 scripts/codex_sessions.py list --source cli --days 3
# 最近 3 天桌面端来源
python3 scripts/codex_sessions.py list --source desktop --days 3
# 全部来源 / 机器可读 / 按 cwd 过滤 / 只看一条
python3 scripts/codex_sessions.py list --source all --days 3 --json
python3 scripts/codex_sessions.py list --cwd my-project --limit 5
python3 scripts/codex_sessions.py show <SESSION_ID> --messages 6
python3 scripts/codex_sessions.py show <SESSION_ID> --json
```

- 排序依据是**会话文件内最后一条 `timestamp`**，不是文件 mtime，也不是 `~/.codex/session_index.jsonl` 的 `updated_at`（索引滞后、且常漏 CLI 会话）。
- 脚本默认按 `session_id` 去重（fork 的 rollout 会有同一 ID 的多个文件，保留最后活跃的那条）；加 `--no-dedupe` 保留全部文件。
- `list` 的 `--days 0` 表示不按天数过滤；`--source` 可选 `cli` / `desktop` / `all`。
- 没有脚本时，用最小 Python 片段扫描 `~/.codex/sessions/*/*/*/rollout-*.jsonl` 的 `type=session_meta`（取 `session_id`/`originator`/`cwd`）与最后一条 `timestamp`。

### 第 3 步：核对参数

```bash
python3 scripts/codex_sessions.py show <SESSION_ID> --messages 0
```

关注 `last params:` 一行的五项：`model` / `effort` / `approval` / `sandbox` / `permission_profile`。

- `approval=never` + `sandbox=danger-full-access`（`permission_profile=:danger-full-access`）= 桌面端「Full access」，CLI 续跑同样全放开。
- `approval=on-request` + `sandbox=workspace-write` = 受控沙箱（仅会话 cwd 与 /tmp 可写）。
- 需要更细的字段（`file_system_sandbox_policy`、`approvals_reviewer` 等）直接读该会话 rollout 里的 `turn_context` 行。

### 第 4 步：接续会话

```bash
# 非交互（推荐给自动化；已实测可写回桌面端 rollout 并收到回复）
cd "<会话原 cwd>"
codex exec resume --skip-git-repo-check <SESSION_ID> "<指令>" < /dev/null
```

- 交互式 TUI：`cd "<cwd>" && codex resume <SESSION_ID>`；浏览全部（关掉 cwd 过滤）：`codex resume --all`。
- **TUI 不是给脚本 / AI Agent 用的**：`codex resume` 是占满终端（alternate screen + ANSI 控制序列）的交互式界面，在非 TTY / 管道 / 子进程里会卡住，输出也无法解析成最终答复（2026-12-24 PTY 试验：6 秒仅输出 967 字节且全是 ANSI、Ctrl+C 两次未退出）。自动化一律用 `codex exec resume`；TUI 只留给人机交互。
- `codex exec resume` 常用选项：`-m <model>`、`--effort <low|medium|high>`、`-c key=value`、`--json`（JSONL 事件）、`--ephemeral`（不落盘）、`--remote <ADDR>`（接已有 app-server）、`--skip-git-repo-check`、`--dangerously-bypass-approvals-and-sandbox`。它**没有** `-s/-a`；要收紧权限用 TUI 的 `-s <read-only|workspace-write|danger-full-access>` / `-a <approval>` 或 `-c` 覆盖。
- 显式覆盖优先级：命令行 flag > 会话继承 > `config.toml` 默认。
- 桌面端会话被 CLI 写入后，桌面端需要重新打开/刷新才能看到新回合；确认桌面端当前没有开着同一条会话再 resume。

### 第 5 步：汇报

- 说明使用了哪条会话（UUID + 原 cwd）、实际生效的 model / effort / 权限（尤其是是否 full access）。
- 任何测试性质的续跑都要如实告知「往哪条会话追加了几轮什么内容」。
- 如果只是验证参数继承，选一条**与默认值不同**的会话（例如 `gpt-6.3-astra` + `high` + full access），否则与 `config.toml` 默认值撞车会误判。

## 参数继承规则

| 参数 | 是否自动继承 | 说明 |
| --- | --- | --- |
| `model` | 是 | 以会话最后 `turn_context` 为准；覆盖 config.toml |
| `effort`（推理强度） | 是 | low / medium / high |
| `approval_policy` | 是 | on-request / never 等 |
| `sandbox_policy` | 是 | workspace-write / danger-full-access 等 |
| `cwd` / `workdir` | 是 | 沿会话原路径 |
| `active_permission_profile` | 是 | 写入新 `turn_context` 保持一致 |
| `approvals_reviewer` / `summary` / verbosity 等 | 未逐项验证 | 不要依赖 |
| 工具实际执行效果 | 未实测 | 已有验证均为文本回复（OK），未跑过越界写文件命令 |

## 安全与并发

- **Full access 警告**：接续 full 权限会话前先向用户确认；不要默认以为 CLI 更安全。近 3 天 18 条桌面端会话中 15 条是 full 权限（2026-12-24 快照）。
- **双入口冲突**：桌面端窗口与 CLI 同时写同一 thread 会冲突或分叉。桌面端开着该会话时先关/等空闲。
- **测试选会话**：优先用一次性验证会话（如只回 OK 的会话）；必须用旧会话时只发无害消息，并在汇报里写明测试副作用。
- **`--last` 陷阱**：`codex resume --last` / `exec resume --last` 受 cwd 过滤；全局最近常是别处（如 Paseo 工作区）的会话。始终用显式 UUID。
- **不要用 `--ephemeral` 期待写回**：它不持久化会话文件。

## app-server 通道（涉及限额/守护进程时）

- 命令：`codex app-server [daemon|proxy|generate-ts|generate-json-schema]`、`codex remote-control [start|stop|pair]`、`codex resume --remote <ws://|wss://|unix://>`。
- 守护状态：`~/.codex/app-server-daemon/`（`daemon.pid`、`daemon.stderr.log`）；控制套接字 `~/.codex/app-server-control/app-server-control.sock` → `/private/tmp/codex-daemon-501/<hash>`（2026-12-23 14:25 起；用前先确认仍存在）。
- 限额：JSON-RPC 方法 `account/rateLimits/read`（响应 `rateLimits` 与 `ordinaryUsageAllowed` / `rateLimitReachedType`；`rateLimitReachedType` 枚举见 schema）。更直接的实测数据来自 rollout 的 `event_msg → token_count → rate_limits`：`primary` 为 5 小时窗口（`window_minutes: 300`），`secondary` 为每周窗口（`10080`），各自带 `used_percent` 与 `resets_at`（unix 秒）；`rate_limit_reached_type` 为 null 表示未受限。实测样例：`primary {used_percent: 2.0, resets_at: 1798087501}` = 2026-12-24 12:45:01 CST 窗口末。
- 新版桌面端不因 `[features] remote_control=true` 生成 control socket；remote_control 通道失效时需自起 app-server 兜底。细节见 `references/codex-internals.md`。

## 5 小时限额自动恢复续跑（方案稿，待实测）

状态说明：框架沿用「探针 → 定时 → 只发一次 → 验收」流程（Claude Desktop 侧已验证；Codex 侧**尚未在真实限额下跑通**，遇到额度限制后再逐项实测，清单见 `references/codex-internals.md` 第 9 节）。

1. **采集限额状态**：限额发生时读最近 rollout 的 `event_msg → token_count → rate_limits`（`primary.used_percent`、`primary.resets_at`（unix 秒）、`rate_limit_reached_type`），并记录 `codex exec resume` 的退出码与报错原文（待实测）。可选：通过 app-server 调 `account/rateLimits/read`（`ordinaryUsageAllowed` 为权威受限标志）。
2. **定时**：按 `resets_at`（或限额文案里的重置时间）+ 2~3 分钟缓冲建一次性定时任务；拿不到可靠时间就用「首次确认限额时刻 + 5 小时 + 缓冲」。
3. **探针**：只用一次性 / 闲置会话（如只回 OK 的验证会话）：
   ```bash
   codex exec resume --skip-git-repo-check <PROBE_ID> "Reply only with OK. Do not call tools." < /dev/null
   ```
   退出码 0 且输出不含限额提示 → 才动目标会话。失败尝试可能往该会话写入一条 user 消息，**绝不能用目标会话探额**。
4. **正式续跑（只发一次，原话原样）**：
   ```bash
   cd "<目标 cwd>" && codex exec resume --skip-git-repo-check <TARGET_ID> "<原话>" < /dev/null
   ```
   模型 / 推理强度 / 权限会自动继承（与 Claude 需显式传 `--model`、`--effort`、跳过权限不同）；不要因超时或误判重发第二次。
5. **有界重试**：探针每隔 5 分钟重试，最多 6 次或到 deadline 截止；仍未恢复就如实报告「额度到 XX:XX 仍未恢复」。
6. **验收**：回读目标 rollout，按发送时间（UTC）或 ordinal 切分，检查新增 assistant 文本、`task_complete.last_agent_message`、`error` 事件与 token 记录。
7. **风险**：桌面端可能在重置时刻自行续跑，造成双入口（参考 Claude 案例）；正式续跑前确认桌面端没有开着目标会话。full 权限会话的无人值守续跑需要用户明确授权；参数报错禁止擅自降级。

## 故障排查

| 现象 | 处理 |
| --- | --- |
| `zsh: command not found: codex` | 换交互式 shell；或用绝对路径 `/opt/homebrew/bin/codex`；检查精简 PATH |
| 脚本/子进程里调 `codex resume` 卡住或输出是控制字符 | 那是 TUI（占满终端、读 TTY）；改用 `codex exec resume ... < /dev/null` |
| 停在 `Reading additional input from stdin` | 命令末尾加 `< /dev/null` |
| `Not inside a trusted directory ... --skip-git-repo-check` | 命令加 `--skip-git-repo-check` |
| `codex resume` 列表里看不到目标会话 | 加 `--all`（关 cwd 过滤）或直接传 UUID |
| `session not found` | 确认 UUID 正确、`$CODEX_HOME` 正确、会话在 `~/.codex/sessions/` 下（脚本按文件名子串匹配） |
| resume 后模型/权限不是预期的 | 用 `show <ID>` 看最后 `turn_context`；显式 `-m` / `--effort` / `-s` / `-a` 覆盖 |
| 桌面端看不到 CLI 写入的回合 | 重新打开/刷新桌面端会话；避免同时双写 |

## 资源

- `scripts/codex_sessions.py`：`list`（按最后活跃排序列会话，支持来源/天数/cwd 过滤、去重、JSON）与 `show`（参数 + 最近消息 + JSON）。
- `references/codex-internals.md`：路径地图、rollout 行类型与字段、实测证据表、时效快照、app-server 与限额查询细节。

## 移植说明（复制到其他 AI Agent）

- 把整个 `codex-session-bridge/` 目录复制到目标 agent 的 skills 目录：WorkBuddy `~/.workbuddy/skills/`；Claude Code `~/.claude/skills/`；Codex CLI 本机实测从 `~/.agents/skills/` 加载（也可看 `~/.codex/skills/`）。
- 脚本仅用 Python 3 标准库，macOS / Linux 通用；`CODEX_HOME` 环境变量可改数据目录（默认 `~/.codex`）。
- 机器特定事实（路径、版本、会话快照）截至 2026-12-24；ChatGPT.app 自动更新后版本会变，若脚本输出异常先重跑 `list` 与 `codex --version` 复核。
