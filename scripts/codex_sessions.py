#!/usr/bin/env python3
"""List and inspect local Codex sessions (shared by Codex Desktop and codex CLI).

Stdlib only. Honors $CODEX_HOME (default: ~/.codex).

Usage:
  codex_sessions.py list [--days N] [--source cli|desktop|all] [--cwd SUBSTR]
                         [--limit N] [--json] [--no-dedupe]
  codex_sessions.py show <SESSION_ID> [--messages N] [--json]

`list` reads ~/.codex/sessions/**/rollout-*.jsonl and sorts by the last
timestamp recorded INSIDE each file (not file mtime). Desktop and CLI sessions
share this store; `originator` tells them apart.
"""
import argparse
import collections
import datetime
import glob
import json
import os
import sys


def codex_home():
    return os.path.expanduser(os.environ.get("CODEX_HOME", "~/.codex"))


def to_local(ts):
    if not ts:
        return ""
    try:
        dt = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ts


def session_files(days=None):
    base = os.path.join(codex_home(), "sessions")
    files = glob.glob(os.path.join(base, "*", "*", "*", "rollout-*.jsonl"))
    if days is not None:
        cut = (datetime.datetime.now() - datetime.timedelta(days=days)).timestamp()
        files = [f for f in files if os.path.getmtime(f) >= cut]
    return files


def parse_session(path):
    meta = {}
    model = ""
    tcs = []
    users = []
    assts = []
    first_ts = ""
    last_ts = ""
    with open(path, "r", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            ts = d.get("timestamp") or ""
            if ts:
                if not first_ts:
                    first_ts = ts
                last_ts = ts
            t = d.get("type")
            p = d.get("payload") or {}
            if not isinstance(p, dict):
                continue
            if t == "session_meta":
                meta = p
            elif t == "turn_context":
                tc = {
                    "model": p.get("model"),
                    "effort": p.get("effort"),
                    "approval_policy": p.get("approval_policy"),
                    "approvals_reviewer": p.get("approvals_reviewer"),
                    "cwd": p.get("cwd"),
                    "summary": p.get("summary"),
                }
                sp = p.get("sandbox_policy")
                tc["sandbox_policy"] = sp.get("type") if isinstance(sp, dict) else sp
                app = p.get("active_permission_profile")
                tc["permission_profile"] = app.get("id") if isinstance(app, dict) else app
                tcs.append(tc)
                if p.get("model"):
                    model = p.get("model")
            elif t == "token_usage_record":
                if p.get("model") and not model:
                    model = p.get("model")
            elif t == "response_item" and p.get("type") == "message":
                role = p.get("role")
                content = p.get("content") or []
                txt = " ".join(
                    x.get("text", "") for x in content if isinstance(x, dict)
                ).strip()
                if not txt:
                    continue
                if role == "user":
                    skip = txt.startswith("# AGENTS.md") or txt.startswith("<")
                    if not skip:
                        users.append((ts, txt))
                elif role == "assistant":
                    assts.append((ts, txt))
    return {
        "path": path,
        "meta": meta,
        "model": model,
        "tcs": tcs,
        "users": users,
        "assts": assts,
        "first": first_ts,
        "last": last_ts,
    }


def summarize(s):
    meta = s["meta"]
    tc = s["tcs"][-1] if s["tcs"] else {}
    return {
        "session_id": meta.get("session_id") or "",
        "originator": meta.get("originator") or "",
        "source": meta.get("source") or "",
        "cwd": meta.get("cwd") or "",
        "model": s["model"] or tc.get("model") or "",
        "effort": tc.get("effort") or "",
        "approval_policy": tc.get("approval_policy") or "",
        "sandbox_policy": tc.get("sandbox_policy") or "",
        "permission_profile": tc.get("permission_profile") or "",
        "first_active": to_local(s["first"]),
        "last_active": to_local(s["last"]),
        "turns": len(s["tcs"]),
        "last_user": s["users"][-1][1].replace("\n", " ") if s["users"] else "",
        "last_assistant": s["assts"][-1][1].replace("\n", " ") if s["assts"] else "",
        "file": s["path"],
    }


def matches_source(originator, source):
    if source == "all":
        return True
    if source == "desktop":
        return originator == "Codex Desktop"
    if source == "cli":
        return originator in ("codex_cli_rs", "codex-tui")
    return True


def cut(text, n):
    text = text or ""
    return text if len(text) <= n else text[: n - 1] + "…"


def cmd_list(args):
    parsed = []
    for f in session_files(days=args.days):
        try:
            parsed.append(parse_session(f))
        except Exception as e:  # unreadable file: skip but report on stderr
            print("skip %s: %s" % (f, e), file=sys.stderr)

    rows = [summarize(s) for s in parsed]
    rows = [r for r in rows if matches_source(r["originator"], args.source)]
    if args.cwd:
        rows = [r for r in rows if args.cwd.lower() in (r["cwd"] or "").lower()]

    if args.no_dedupe:
        pass
    else:
        # Same thread can appear in multiple rollout files (forked rollouts);
        # keep the most recently active file per session_id.
        keep = {}
        for r in rows:
            sid = r["session_id"] or r["file"]
            if sid not in keep or r["last_active"] > keep[sid]["last_active"]:
                keep[sid] = r
        rows = list(keep.values())

    rows.sort(key=lambda r: r["last_active"], reverse=True)
    if args.limit:
        rows = rows[: args.limit]

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0

    counts = collections.Counter(r["originator"] or "?" for r in rows)
    print("originators: %s | total: %d (source filter=%s, days=%s)"
          % (dict(counts), len(rows), args.source, args.days if args.days else "all"))
    if not rows:
        print("no matching sessions")
        return 0
    for i, r in enumerate(rows, 1):
        print("-" * 100)
        print("[%d] %s | %s | %s" % (i, r["originator"], r["last_active"], r["session_id"]))
        print("    cwd: %s | model: %s | effort: %s | approval: %s | sandbox: %s | turns: %d"
              % (r["cwd"], r["model"], r["effort"], r["approval_policy"],
                 r["sandbox_policy"], r["turns"]))
        if r["last_user"]:
            print("    last_user: %s" % cut(r["last_user"], 110))
        if r["last_assistant"]:
            print("    last_asst: %s" % cut(r["last_assistant"], 140))
    return 0


def find_session_file(session_id):
    base = os.path.join(codex_home(), "sessions")
    hits = []
    for f in glob.glob(os.path.join(base, "*", "*", "*", "rollout-*.jsonl")):
        if session_id in os.path.basename(f):
            hits.append(f)
    if not hits:
        return None
    # Prefer a file whose parsed session_id is exactly the requested id.
    for f in sorted(hits, key=os.path.getmtime, reverse=True):
        try:
            s = parse_session(f)
        except Exception:
            continue
        if s["meta"].get("session_id") == session_id:
            return f
    return sorted(hits, key=os.path.getmtime, reverse=True)[0]


def cmd_show(args):
    f = find_session_file(args.session_id)
    if not f:
        print("session not found under %s/sessions: %s"
              % (codex_home(), args.session_id), file=sys.stderr)
        return 1
    s = parse_session(f)
    meta = s["meta"]
    tc = s["tcs"][-1] if s["tcs"] else {}

    if args.json:
        out = dict(meta=meta, model=s["model"], turn_contexts=s["tcs"],
                   first_active=to_local(s["first"]), last_active=to_local(s["last"]),
                   user_messages=s["users"][-args.messages:] if args.messages else [],
                   assistant_messages=s["assts"][-args.messages:] if args.messages else [])
        print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
        return 0

    print("file:        %s" % f)
    print("session_id:  %s" % meta.get("session_id"))
    print("originator:  %s | source: %s | cli_version: %s"
          % (meta.get("originator"), meta.get("source"), meta.get("cli_version")))
    print("cwd:         %s" % meta.get("cwd"))
    print("active:      %s -> %s" % (to_local(s["first"]), to_local(s["last"])))
    print("last params: model=%s | effort=%s | approval=%s | sandbox=%s | permission_profile=%s"
          % (tc.get("model") or s["model"], tc.get("effort"),
             tc.get("approval_policy"), tc.get("sandbox_policy"),
             tc.get("permission_profile")))

    if args.messages:
        print("\n--- recent messages (local time) ---")
        events = []
        for ts, txt in s["users"]:
            events.append((ts, "USER", txt))
        for ts, txt in s["assts"]:
            events.append((ts, "ASST", txt))
        events.sort(key=lambda x: x[0])
        for ts, role, txt in events[-args.messages:]:
            flat = " ".join(txt.split())
            print("%s [%s] %s" % (to_local(ts), role, cut(flat, 400)))
    return 0


def main():
    ap = argparse.ArgumentParser(description="List / inspect Codex CLI & Desktop sessions")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list", help="list sessions sorted by last activity")
    p.add_argument("--days", type=float, default=3, help="only files modified within N days (default 3; 0 = all)")
    p.add_argument("--source", choices=["cli", "desktop", "all"], default="all")
    p.add_argument("--cwd", help="substring filter on session cwd")
    p.add_argument("--limit", type=int, default=0, help="max rows (0 = all)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--no-dedupe", action="store_true", help="do not collapse forked rollouts by session_id")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("show", help="show one session: params + recent messages")
    p.add_argument("session_id")
    p.add_argument("--messages", type=int, default=6, help="number of recent user/assistant messages to print (0 = none)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_show)

    args = ap.parse_args()
    if getattr(args, "days", None) == 0:
        args.days = None
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
