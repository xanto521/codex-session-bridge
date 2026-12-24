# Codex 本机通讯内部细节（参考）

> 时效：数据截至 **2026-12-24 07:50（Asia/Shanghai）**，macOS，默认 shell `/bin/zsh`。
> 环境快照：ChatGPT.app `26.1218.51550`，内置 `codex-cli 0.180.0-alpha.5.1`。
> 下面「已实测」均为本机跑过的最小验证；版本/路径可能随 ChatGPT.app 自动更新变化，用前可用 `scripts/codex_sessions.py list` 与 `codex --version` 复核。

---

## 1. 路径地图

| 用途 | 路径 |
| --- | --- |
| Codex 桌面端（已并入 ChatGPT.app） | `/Applications/ChatGPT.app` |
| 内置 codex CLI 二进制 | `/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex` |
| 官方 CLI 入口 wrapper | `/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex`（内部 exec 上面的二进制；配套 `codex-cli/codex-package.json` 的 layout：`entrypoint: bin/codex`） |
| `codex` 快捷链接 | `/usr/local/bin/codex`（→ 二进制，12-13 建）；`/opt/homebrew/bin/codex`、`~/.local/bin/codex`（→ `bin/codex` wrapper，12-23 建） |
| 全局配置 | `~/.codex/config.toml`（快照默认：`model = "gpt-6.2-sol"`、`model_reasoning_effort = "medium"`、`service_tier = "default"`） |
| 会话 rollout（权威记录） | `~/.codex/sessions/<YYYY>/<MM>/<DD>/rollout-*.jsonl`（Desktop 与 CLI 共用） |
| 会话索引（滞后） | `~/.codex/session_index.jsonl`（`id` / `thread_name` / `updated_at`；CLI 会话常缺失） |
| 输入历史 | `~/.codex/history.jsonl`（`session_id` / `ts` / `text`） |
| 归档会话 | `~/.codex/archived_sessions/*.jsonl.zst` |
| 状态库（未深挖） | `~/.codex/.codex-global-state.sqlite`、`thread_history_1.sqlite`、`logs_2.sqlite` |
| app-server 守护目录 | `~/.codex/app-server-daemon/`（`daemon.pid`、`daemon.stderr.log`、各类 lock） |
| app-server 控制套接字 | `~/.codex/app-server-control/app-server-control.sock` → `/private/tmp/codex-daemon-501/<hash>` |
| 其它套接字 | `~/.codex/ipc/ipc.sock`（用途未核实） |

---

## 2. rollout 文件行类型与字段

每行一个 JSON：顶层 `timestamp`（UTC ISO）、`ordinal`、`type`、`payload`。

| `type` | 关键字段 |
| --- | --- |
| `session_meta` | `session_id`、`cwd`、`runtime_workspace_roots`、`originator`、`source`、`cli_version`、`model_provider`、`thread_source`、`history_mode`、`context_window` |
| `turn_context` | `model`、`effort`、`approval_policy`、`approvals_reviewer`、`sandbox_policy`、`file_system_sandbox_policy`、`permission_profile`、`active_permission_profile`、`cwd`、`summary`、`turn_id` |
| `response_item`（`payload.type = "message"`） | `role` = `user` / `assistant`；`content[]` 里取 `text`。用户消息常先有一条 `# AGENTS.md instructions` 注入；CLI resume 时还会先写一条 `<environment_context>` |
| `token_usage_record` | `model`、`usage`、`turn_id`、`thread_id`、`session_id` |
| `event_msg` | 子类型 `task_started` / `task_complete`（带 `last_agent_message`、`duration_ms`）/ `token_count` / `error` |

`originator` 取值：

| originator | 含义 |
| --- | --- |
| `Codex Desktop` | 桌面端（ChatGPT.app 内 Codex） |
| `codex_cli_rs` | CLI（含 IDE 或第三方客户端以 CLI 起的会话，`source` 常见 `vscode`） |
| `codex-tui` | 终端 TUI 起的会话 |
| `hapi` | 外部壳（12 月仅见 1 条，勿计入 CLI/Desktop 口径） |

**活跃时间**：取文件内最后一条带 `timestamp` 的行；不要用 mtime，也不要信 `session_index.jsonl` 的 `updated_at`。

**同一会话多文件**：fork 会产生同 `session_id` 的多个 rollout（例：同一 `session_id` 既有主 `rollout-*.jsonl`，也有带 `_<newid>` 后缀的 fork 文件）；`codex_sessions.py list` 默认按 `session_id` 去重保留最后活跃的一件，`--no-dedupe` 看全部。

---

## 3. 参数继承：实测证据（2026-12-24 07:44–07:49）

`config.toml` 默认值：`gpt-6.2-sol` / `medium` / `on-request` / `workspace-write`。

| 会话 | 原桌面端 turn_context | CLI resume 横幅 | 续跑写回的新 turn_context |
| --- | --- | --- | --- |
| 会话 A（任务型会话，effort=high） | gpt-6.3-astra / high / never / danger-full-access | gpt-6.3-astra / high / never / danger-full-access | model=gpt-6.3-astra, effort=high, approval=never, sandbox=`{"type":"danger-full-access"}`, profile=`{"id":":danger-full-access"}` |
| 会话 B（任务型会话，effort=medium） | gpt-6.3-astra / medium / never / danger-full-access | gpt-6.3-astra / medium / never / danger-full-access | 同上（effort=medium） |
| 会话 C（验证会话，参数与默认值相同） | gpt-6.2-sol / medium / on-request / workspace-write | gpt-6.2-sol / medium / on-request / workspace-write | 同步保持（与默认值相同，不能区分继承/默认） |

测试命令（三次）：

```bash
cd "<会话原 cwd>"
codex exec resume --skip-git-repo-check <SESSION_ID> "Reply only with OK. Do not call any tools or read any files. Verification reference: <tag>." < /dev/null
```

结果：三次均返回 `OK`；会话 C 的 rollout 文件 159,446 → 198,054 字节，新增回合写入同一 rollout（`task_complete`，2026-12-24 07:45:02 本地）。

**测试副作用**：上述三条会话各被追加了一轮 "Reply only with OK" 的 user/assistant 消息。

**误判教训**：会话 C 的参数恰好等于 config 默认值，曾据此错误判断「权限不自动还原」；换用与默认值不同的会话 A / B 才测出真实继承行为。验证继承必须挑参数与默认值不同的会话。

**未验证**：`approvals_reviewer`（如 `auto_review`）、`summary`、verbosity 是否继承；模型在 full 权限下实际执行越界读写命令的效果（目前测试只回了文本 `OK`，未触发工具调用）。

---

## 4. 2026-12-24 07:42 会话快照（近 3 天）

23 个 rollout 文件（去重前）：`Codex Desktop` 18、`codex_cli_rs` 3、`codex-tui` 1、`hapi` 1。

- 最新 CLI：`<session-cli-latest>`（12-23 18:38，第三方客户端工作区目录，普通问答，`gpt-6.2-sol`）。
- 最新桌面端：`<session-desktop-latest>`（12-23 14:41:42，只回 OK 的验证会话）。
- 桌面端 18 条中 **15 条 full 权限**（`never` + `danger-full-access`），3 条受控（`on-request` + `workspace-write`：两条验证会话 + 一条自我介绍会话）。
- 18 个文件对应 17 个唯一 session_id（有一对 fork 文件共享同一 ID）。
- 主题构成：以普通问答、问题排查、文档改写和文件查找为主（清单可用 `codex_sessions.py list --source desktop --days 3` 自行查看）。

> 快照会过期，仅用于判断「当时的常态」（如 full 权限比例）；新任务一律重跑脚本。

---

## 5. 命令行要点（help 核对于 2026-12-24）

`codex resume`（TUI）：

- `codex resume [OPTIONS] [SESSION_ID] [PROMPT]`；`--last`、`--all`、`--include-non-interactive`、`-m/--model`、`-s/--sandbox`、`-a/--ask-for-approval`、`-C/--cd`、`-c/--config`、`--remote`。

`codex exec resume`（非交互）：

- `codex exec resume [OPTIONS] [SESSION_ID] [PROMPT]`；`--last`、`--all`、`-m/--model`、`--effort`、`-c/--config`、`--reasoning-summary`、`--verbosity`、`--json`、`--ephemeral`、`--ignore-user-config`、`--skip-git-repo-check`、`--trust`、`--dangerously-bypass-approvals-and-sandbox`、`--remote`、`-o/--output-last-message`。
- **没有** `-s/--sandbox` 与 `-a/--ask-for-approval`（help 未列出）；需收紧时用 TUI 或在 `-c` 里覆盖配置（键名以实际 `--help` 为准）。
- `PROMPT` 缺省或为 `-` 时从 stdin 读；stdin 是打开管道时必须关闭（`< /dev/null`），否则停等。

报错样例（实测）：
- `Reading additional input from stdin. Close stdin to start the turn.` → 未关 stdin。
- `Not inside a trusted directory and --skip-git-repo-check was not specified.` → 非 git/非信任目录。

---

## 6. app-server 通道与限额查询背景

`codex app-server --help`（0.180.0-alpha.5.1）列出子命令：`daemon`、`proxy`（stdio ↔ control socket 代理）、`generate-ts`、`generate-json-schema`。

`codex remote-control --help`：`start`（起带远程控制的 app-server daemon）、`stop`、`pair`（生成短期配对码）；`--no-daemon` 前台嵌入运行。

2026-12-23 14:25 观察到的守护状态：
- `~/.codex/app-server-daemon/daemon.pid` → `pid: 11285`、`processStartTime: Wed Dec 23 14:25:12 2026`；
- `~/.codex/app-server-control/app-server-control.sock` → `/private/tmp/codex-daemon-501/0e53083717df42df8d1034e389fb276d3459ffdb6463c7f30ce49334d81ca260`；
- `daemon.stderr.log` 有 Statsig / 模型刷新超时等噪声日志，排障时可查。

12-13 历史排查得到的限额/通道经验（只保留接口结论）：
- Codex 桌面端已并入 ChatGPT.app，不再是独立 `Codex.app`；内置 CLI 位置同上；`/usr/local/bin/codex` 软链是 12-13 建的。
- 新版不再因 `[features] remote_control=true` 生成 `~/.codex/app-server-control/app-server-control.sock`，remote_control 通道失效；可用 `codex app-server daemon` 等自起独立 app-server 兜底。
- 限额数据：
  - rollout 的 `event_msg → token_count → rate_limits` 快照（2026-12-24 抽样）：`{"limit_id":"codex","primary":{"used_percent":2.0,"window_minutes":300,"resets_at":1798087501},"secondary":{"used_percent":58.0,"window_minutes":10080,"resets_at":1798378445},"credits":{"has_credits":false,"unlimited":false,"balance":"0"},"plan_type":"plus","rate_limit_reached_type":null}`。`primary` = 5 小时窗口，`secondary` = 每周窗口，`resets_at` 为 unix 秒；2026-12-24 12:16 CST 查询时 `primary.resets_at`=12:45:01 CST（即当前窗口结束时刻，不是每次查询都 now+5h）。`rate_limit_reached_type` 未受限时为 `null`。
  - app-server JSON-RPC `account/rateLimits/read`（schema 0.180.0-alpha.5.1）：响应含 `ordinaryUsageAllowed`（权威受限标志）、`rateLimits`、`rateLimitsByLimitId`；`RateLimitReachedType` 枚举：`rate_limit_reached` / `workspace_owner_credits_depleted` / `workspace_member_credits_depleted` / `workspace_owner_usage_limit_reached` / `workspace_member_usage_limit_reached`。`RateLimitWindow` 字段：`usedPercent`、`windowDurationMins`、`resetsAt`（int64）。
  - 限额发生时的实际取值（`used_percent` 是否 100、`rate_limit_reached_type` 命中哪个、`codex exec resume` 退出码与报错文案）**尚未实测**，见第 9 节清单。

> app-server 一节除「命令存在 / 套接字与 pid 文件存在」外，未在 12-24 重新实测协议交互。

---

## 7. PATH 与 shell 环境

- 交互式 zsh（`zsh -ilc`）、登录 bash（`bash -lc`）均可 `which codex` → `/usr/local/bin/codex`。
- 精简环境（`env -i HOME=$HOME PATH=/usr/bin:/bin:/usr/sbin:/sbin /bin/zsh -c 'which codex'`）**找不到** codex（`zsh: command not found: codex`）；非登录交互 shell（`env -i ... /bin/zsh -i -c`）因 `.zshrc` 加载了 PATH 而能找到。
- `/usr/local/bin` 在 `/etc/paths` 中；但非交互非登录脚本环境不一定带上。
- 兜底：使用绝对路径 `/opt/homebrew/bin/codex`（→ wrapper）或 `/usr/local/bin/codex`（→ 二进制）。

---

## 8. 坑与注意（补充）

1. `--last` 与 picker 默认按 cwd 过滤；全局最近会话往往在别的 cwd（如第三方客户端的工作目录）；显式 UUID 最稳，或加 `--all`。
2. 桌面端正在看/写某条会话时不要用 CLI 续写同一条（双写分叉风险）；CLI 写入后桌面端要刷新/重开才可见。
3. full 权限会被继承；接续前用 `show` 确认 `approval` / `sandbox`。
4. `codex exec resume` 无 `--sandbox` flag；如需在自动化里强制收紧，用 TUI 或 `-c` 覆盖（实测/文档对照前先 `--help`）。
5. 测试续跑会真实写入用户会话文件（多一轮 user/assistant 消息并计 token）；优先用验证/一次性会话，并如实汇报。
6. `session_index.jsonl` 漏收 CLI 会话，且 `updated_at` 可能滞后；查列表要扫 `sessions/`。
7. `codex resume` 的 picker 是交互式 TUI，无法在无 TTY 的脚本里直接列举；脚本请用 `codex_sessions.py list` 或 `exec resume` 带 `--json`。

---

## 9. 5 小时限额自动恢复 + CLI 续跑（方案稿，待实测）

状态（2026-12-24）：框架参考 Claude Desktop 已验证方案（探针会话验额度 → 定时触发 → 只发一次 → 回读转录验收）；Codex 侧**尚未在真实限额下验证**，等实际遇到额度限制时按 9.4 清单逐项实测。

### 9.1 与 Claude 方案对照

| 环节 | Claude（已验证） | Codex（本方案，待实测） |
| --- | --- | --- |
| 探针 | `claude -p --resume <探针会话> "额度探针..."`；限额时 exit 1 + 单行 `You've hit your 5-hour limit · resets 4:10am (Asia/Shanghai)`；失败会往探针写一条 user 消息 + apiError | 退出码 / 文案待实测；同样只用一次性会话探，**绝不探目标** |
| 目标续跑 | `claude -p --resume <目标> --dangerously-skip-permissions --model ... --effort max --settings '{"ultracode":true}' "<原话>"`（参数要显式还原） | `cd "<cwd>" && codex exec resume --skip-git-repo-check <目标> "<原话>" < /dev/null`；参数自动继承，无需显式传 |
| 重置时间 | 限额文案里的 `resets 4:10am` | 优先 `rate_limits.primary.resets_at`（unix 秒）或限额文案；再 +2~3 分钟缓冲 |
| 定时 | 一次性定时，写死：完整命令、探针→确认→只发一次、有界重试、参数报错不降级 | 同框架 |
| 验收 | 回读会话 jsonl，按 UTC 切点取 assistant 文本与错误 | 回读 rollout：新增 assistant 文本、`task_complete.last_agent_message`、`error` 事件、token 记录 |

### 9.2 限额数据的读取路径

1. **rollout 快照（最快）**：每条 `event_msg → token_count` 都带 `rate_limits`（字段与样例见 6 节）。直接读目标/探针最近一次 `token_count` 即可看到 `primary.used_percent`、`primary.resets_at`、`rate_limit_reached_type`、`plan_type`。
   - 注意：只有产生 token 用量的回合才会写 `token_count`；限额失败是否仍写该事件待实测。
2. **app-server JSON-RPC `account/rateLimits/read`（不经模型，不耗额度）**：协议 schema 由 `codex app-server generate-json-schema --out <dir>` 导出（本次验证在 `/tmp/codex_schema_check`，含 `v2/GetAccountRateLimitsResponse.json`）；实际通过 `codex app-server proxy` 或既有 daemon socket 发 JSON-RPC 的握手与请求行**尚未实测**。
3. **CLI 探针（兜底）**：用一次性会话跑 `codex exec resume --skip-git-repo-check <PROBE_ID> "Reply only with OK. Do not call tools." < /dev/null`，以退出码与输出判断是否仍受限；需先实测限额时的输出原文。

### 9.3 标准执行流程（限额到来时）

1. 用户指定目标会话 `<TARGET_ID>` 与要续跑的指令 `<原话>`；先 `python3 scripts/codex_sessions.py show <TARGET_ID>` 记录 model / effort / approval / sandbox / cwd，确认是否 full access（并确认用户已授权无人值守）。
2. 记录限额事实：`codex exec resume` 的退出码、stdout/stderr 原文、当时 rollout 的 `rate_limits` 快照（used_percent、resets_at、rate_limit_reached_type）。
3. 在 `resets_at`（本地时区转换）+ 2~3 分钟建一次性定时任务（automation，`scheduleType: once`），任务描述里写死：
   - 完整探针命令与判定（退出码 0 且输出无限额提示 = 恢复）；
   - 「先探针 → 确认 → 只向目标发一次」流程；
   - 有界重试（如每 5 分钟一次，最多 6 次或到 deadline，超时如实汇报「额度到 XX:XX 仍未恢复」）；
   - 参数报错兜底：不擅自降级，停下来贴完整报错；
   - 只触发续跑，不改代码、不另起新会话。
4. 探针通过后向目标发送 `<原话>`（原样，不加引号、不改写），只发一次；命令放后台等自然结束。
5. 验收：回读目标 rollout，按发送时刻切分（UTC 比较），检查新增 assistant 文本与 `task_complete`；有限额/报错事件即如实报告。
6. 双入口检查：桌面端可能在重置时刻自行续跑（Claude 侧曾出现），续跑前确认桌面端没有在跑目标会话；若出现两条 user 消息，按来源与时间区分。

### 9.4 待实测清单（额度限制出现时逐项打勾）

- [ ] 限额时 `codex exec resume` 的退出码与 stdout/stderr 原文（是否含 `resets ...` 时间；是否与 Claude 的 `You've hit your ... limit` 类似）
- [ ] 限额失败是否往会话 rollout 写入 user 消息 / error 事件（若会写，探针必须用一次性会话）
- [ ] 限额时 `rate_limits`：`primary.used_percent` 是否 100、`rate_limit_reached_type` 具体取值、`resets_at` 是否固定窗口末（或滑动）
- [ ] `account/rateLimits/read` 的实际调用：daemon 存活时 `codex app-server proxy` 的 initialize → `account/rateLimits/read` 请求/响应 JSON 行格式；无 daemon 时 `codex app-server --no-daemon`/`codex app-server daemon` 的起法与握手
- [ ] 恢复后首条 resume 是否正常：response、`task_complete`、用量是否计入新窗口（`used_percent` 变化）
- [ ] 桌面端是否在重置时刻自动续跑（双入口风险）
- [ ] 定时任务到点执行探针循环的成功率与超时边界
