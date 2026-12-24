# codex-session-bridge

**English** | [简体中文](README.zh-CN.md)

A portable Agent Skill (`SKILL.md`) that lets AI agents inspect and resume OpenAI Codex Desktop and CLI sessions from the command line.

Codex Desktop (bundled inside ChatGPT.app) and the `codex` CLI share the same rollout store under `~/.codex/sessions`. This skill packages the operating knowledge — session discovery, effective-parameter inspection, non-interactive `codex exec resume`, app-server channels, rate-limit fields, and pitfalls — together with a zero-dependency Python helper script.

## Features

- **List sessions**: show recent Codex conversations sorted by last activity, separating CLI-originated (`codex_cli_rs`, `codex-tui`) from desktop-originated (`Codex Desktop`) sessions.
- **Inspect parameters**: read the effective `model`, `effort`, `approval_policy`, `sandbox_policy`, and `cwd` of any session.
- **Resume Desktop sessions from the CLI**: because Desktop and CLI share the same rollout files, `codex exec resume <UUID>` continues a desktop conversation in place; session parameters are inherited automatically and override `config.toml` defaults.
- **Non-interactive first**: explains why the TUI (`codex resume`) is for humans only and why scripts/agents should use `codex exec resume`, including how to avoid `--last`, stdin, and untrusted-directory traps.
- **Usage limits & app-server notes**: documents the real `rate_limits` snapshot fields, app-server entry points, and a design draft for auto-resuming after the 5-hour usage window resets (probe → schedule → send once → verify; **not yet verified against a real limit**).

## Requirements

- macOS or Linux (verified on macOS with `/bin/zsh`)
- Codex available locally: ChatGPT.app with its bundled Codex CLI, or a standalone `codex` CLI (tested with `codex-cli 0.180.0-alpha.5.x`, signed in)
- Python 3 (standard library only) for the helper script
- A `bash`/`zsh`-like shell

## Installation

Clone (or copy) the whole directory into your agent's skills directory:

```bash
# Generic / Codex CLI (skills are loaded from ~/.agents/skills on this setup)
git clone https://github.com/xanto521/codex-session-bridge.git ~/.agents/skills/codex-session-bridge

# Claude Code
git clone https://github.com/xanto521/codex-session-bridge.git ~/.claude/skills/codex-session-bridge

# WorkBuddy
git clone https://github.com/xanto521/codex-session-bridge.git ~/.workbuddy/skills/codex-session-bridge
```

Any agent that loads `SKILL.md` bundles can also copy the directory manually.

## Quick start

```bash
# CLI-originated sessions active in the last 3 days
python3 scripts/codex_sessions.py list --source cli --days 3

# Desktop-originated sessions active in the last 3 days
python3 scripts/codex_sessions.py list --source desktop --days 3

# Inspect one session's parameters and recent messages
python3 scripts/codex_sessions.py show <SESSION_ID>

# Continue a Desktop session from the CLI (non-interactive; parameters inherited)
cd "<session cwd>"
codex exec resume --skip-git-repo-check <SESSION_ID> "<instruction>" < /dev/null
```

The script honors `CODEX_HOME` (default `~/.codex`). For the full workflow, inheritance evidence, app-server details, and the usage-limit playbook, see [`SKILL.md`](SKILL.md) and [`references/codex-internals.md`](references/codex-internals.md).

## How it works

### Shared session store

| What | Where |
| --- | --- |
| Rollout transcripts (authoritative, shared by Desktop and CLI) | `~/.codex/sessions/<YYYY>/<MM>/<DD>/rollout-*.jsonl` |
| Session index (lagging; may miss CLI sessions) | `~/.codex/session_index.jsonl` |
| Global config | `~/.codex/config.toml` |
| Bundled CLI (ChatGPT.app) | `/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex` |

Activity is sorted by the last `timestamp` recorded inside each rollout file, not by file mtime. Session origin is read from `session_meta.originator`:

| originator | Meaning |
| --- | --- |
| `Codex Desktop` | Codex inside ChatGPT.app |
| `codex_cli_rs` | CLI, including IDE or third-party clients launching `codex` |
| `codex-tui` | Terminal TUI sessions |
| `hapi` (etc.) | Other external wrappers — excluded from CLI/Desktop counts |

### Parameter inheritance

`codex exec resume` reads the last `turn_context` from the session and inherits:

| Parameter | Inherited | Notes |
| --- | --- | --- |
| `model` | Yes | Overrides `config.toml` default |
| `effort` | Yes | e.g. low / medium / high |
| `approval_policy` | Yes | e.g. `on-request` / `never` |
| `sandbox_policy` | Yes | e.g. `workspace-write` / `danger-full-access` |
| `cwd` | Yes | Session working directory |
| `active_permission_profile` | Yes | Written back consistently to the new `turn_context` |
| `approvals_reviewer`, `summary`, verbosity | Not verified | Do not rely on them |

Explicit flags override inherited values: `-m <model>`, `--effort <level>`, `-c key=value`; the TUI also accepts `-s <sandbox>` and `-a <approval>`.

### TUI vs. non-interactive mode

- `codex resume <UUID>` is a full-screen TUI (alternate screen + ANSI sequences). It occupies the terminal, cannot be parsed reliably from a pipe, and blocks in non-TTY contexts. Use it only for human interaction.
- `codex exec resume <UUID> "<prompt>" < /dev/null` prints the answer and exits; this is the supported path for scripts and agents. Add `--json` for a JSONL event stream or `-o <file>` to capture the final message.

## Script reference

```text
python3 scripts/codex_sessions.py list [--days N] [--source cli|desktop|all]
                                       [--cwd SUBSTR] [--limit N] [--json]
                                       [--no-dedupe]
python3 scripts/codex_sessions.py show <SESSION_ID> [--messages N] [--json]
```

- `--days N`: only consider rollout files modified within N days (`0` = no limit; default `3`).
- `--source`: `cli` = `codex_cli_rs` + `codex-tui`; `desktop` = `Codex Desktop`; `all` = everything.
- Forked rollouts that share a `session_id` are de-duplicated to the most recently active file by default; pass `--no-dedupe` to list every file.
- `show` prints metadata, the last `turn_context` parameters, and recent user/assistant messages; `--json` emits the full parsed detail.

## Safety notes

- **Full access is inherited.** If a desktop session runs with `approval_policy=never` and `sandbox_policy=danger-full-access`, resuming it from the CLI is equally unsandboxed and unprompted. Check with `show` first and pass explicit flags if you want to tighten permissions.
- **Do not write to the same session from the Desktop app and the CLI at once** — concurrent writers can conflict or fork the thread.
- **Prefer throwaway/verification sessions for probing.** A failed or test resume can append a real user turn to the session; never use the target session as a quota probe.
- Choose `--all` or pass an explicit UUID instead of relying on `--last` (which is filtered by cwd).

## Usage-limit auto-resume (design draft, not yet verified)

The skill documents a "probe → schedule → send once → verify" playbook for resuming a target session after a 5-hour usage window resets:

1. Read the latest `event_msg → token_count → rate_limits` snapshot from a rollout: `primary` (5-hour window, `used_percent`, `resets_at` in Unix seconds), `secondary` (weekly window), and `rate_limit_reached_type`.
2. Schedule a one-time run at `resets_at` + 2–3 minutes.
3. Probe with a disposable session first; only after it succeeds, send the target instruction **exactly once** via `codex exec resume`.
4. Verify by reading the new assistant turn / `task_complete` event from the target rollout.

This flow has not been exercised against an actual Codex rate limit yet; the open checklist lives in section 9 of [`references/codex-internals.md`](references/codex-internals.md).

## Repository layout

```text
codex-session-bridge/
├── SKILL.md                       # Main skill: workflow, rules, troubleshooting
├── references/
│   └── codex-internals.md         # Rollout schema, evidence, usage limits, app-server notes
├── scripts/
│   └── codex_sessions.py          # Session list / inspection helper (Python 3 stdlib)
├── README.md                      # English README (this file)
└── README.zh-CN.md                # Chinese README
```

## Status

- Facts verified on 2026-12-24 against `codex-cli 0.180.0-alpha.5.x` (versions change with ChatGPT.app auto-updates).
- The 5-hour usage-limit auto-resume flow is a design draft pending verification; see `references/codex-internals.md` section 9 for the checklist.
