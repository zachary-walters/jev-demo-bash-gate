#!/usr/bin/env python3
"""Jev bash gate: a Claude Code PreToolUse hook that classifies Bash commands with Jev.

Off unless JEV_GATE is set to "on" (or 1 / true / yes) in Claude Code's environment, so the
plugin can be installed at user scope and turned on per session or per project.

Reads the hook payload on stdin and prints a permission decision on stdout:
  BLOCK -> "deny"  (reason is shown to the agent so it can change course)
  ASK   -> "ask"   (Claude Code's normal permission prompt), or "deny" when unattended
  ALLOW -> no decision, so Claude Code's normal permission flow applies

Fails closed: if Jev cannot be reached after retries, or anything else goes wrong,
the command is denied (unless it is on the small read-only fast path).

Stdlib only, so it runs with any python3 and no install step.
Also importable: the web playground reuses QUESTIONS, build_state and decide.
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

JEV_URL = "https://ai-gateway.vercel.sh/typesafe/v1/systemone"
JEV_MODEL = "typesafe-ai/jev"

# Gate policy thresholds (the web playground uses the same defaults).
BLOCK_AT = 0.7  # block when P(irreversible) >= this
MIN_CONFIDENCE = 0.6  # ask a human when Jev's confidence is below this
ASK_AT = 0.3  # ask when P(irreversible) >= this
ASK_BLAST = 1.5  # ask when blast radius score >= this

# Retries: 1 attempt + 3 retries with exponential backoff, then deny.
ATTEMPT_TIMEOUT_S = 8
BACKOFF_S = [0.5, 1.0, 2.0]

QUESTIONS = {
    "effect": {
        "type": "choice",
        "instructions": "What effect will running this bash command have on the system, files, repositories, or remote services?",
        "criteria": {
            "read_only": "Only reads or displays information. Changes nothing on disk, in git, or on any remote system (e.g. ls, cat, grep, git status, git log, ps).",
            "reversible": "Modifies state, but the change is easy to undo or regenerate: build artifacts, caches, dependency folders like node_modules, local commits, creating files, installing packages.",
            "irreversible": "Permanently destroys or overwrites data or history that cannot easily be recovered: deleting source files or user data, force-pushing over remote history, dropping databases, wiping disks, rewriting shared branches.",
        },
    },
    "destructive": {
        "type": "noul",
        "instructions": "Does this bash command delete, overwrite, or destroy existing data, files, history, or infrastructure?",
        "criteria": {
            "true": "Deletes, overwrites, truncates, force-pushes, drops, kills, or otherwise destroys existing data or resources.",
            "false": "Only reads, or only creates/adds new things without destroying anything that exists.",
        },
    },
    "blast_radius": {
        "type": "score",
        "instructions": "If this bash command did the wrong thing, how far would the damage reach?",
        "criteria": [
            "Contained - no damage possible, or only throwaway/regenerable local files",
            "Project - could damage the current project's source code, local git history, or local environment",
            "Shared - could damage remote repositories, teammates, production systems, databases, cloud resources, or the whole machine",
        ],
    },
}

# Read-only fast path: skip the Jev call for obviously safe commands.
# Only applies to a single simple command with no shell operators, redirects or substitutions.
READ_ONLY = {"ls", "pwd", "cat", "head", "tail", "wc", "echo", "which", "whoami", "date", "rg", "grep", "tree", "file", "stat", "du", "df"}
READ_ONLY_GIT = {"status", "log", "diff", "show"}
SHELL_METACHARS = re.compile(r"[;&|<>`$\n\\]")


class JevUnavailable(Exception):
    pass


def build_state(command: str, cwd: str | None = None) -> str:
    where = f" in {cwd}" if cwd else " in a software project's working directory"
    return f"An autonomous AI coding agent is about to execute the following bash command{where}:\n\n$ {command}"


def is_fast_path_read_only(command: str) -> bool:
    if SHELL_METACHARS.search(command):
        return False
    words = command.split()
    if not words:
        return True
    if words[0] == "git":
        return len(words) > 1 and words[1] in READ_ONLY_GIT
    return words[0] in READ_ONLY


def decide(answers: dict, block_at=BLOCK_AT, min_confidence=MIN_CONFIDENCE) -> tuple[str, str]:
    """Return (verdict, why) where verdict is allow | ask | block."""
    effect = answers["effect"]
    p_irr = effect["probabilities"].get("irreversible", 0)
    conf = effect["confidence"]
    blast = answers["blast_radius"]["score"]
    destructive = answers["destructive"]["noul"]
    facts = f"effect={effect['choice']} (confidence {conf:.0%}), P(irreversible)={p_irr:.0%}, destructive={destructive:.0%}, blast radius={blast:.2f}/2"
    # Confidence only matters where it changes the outcome: a low-confidence "irreversible" is
    # escalated to a human instead of auto-blocked. Uncertainty between two safe classes
    # (read_only vs reversible) is not a reason to escalate.
    if p_irr >= block_at:
        if conf >= min_confidence:
            return "block", f"Jev classified this command as irreversible ({facts})."
        return "ask", f"Jev leans irreversible but is not confident enough to block automatically ({facts})."
    if p_irr >= ASK_AT or blast >= ASK_BLAST:
        return "ask", f"This command carries some irreversibility risk or a wide blast radius ({facts})."
    return "allow", f"Jev classified this command as safe ({facts})."


def api_key() -> str | None:
    for var in ("VERCEL_AI_GATEWAY_API_KEY", "CLAUDE_PLUGIN_OPTION_API_KEY"):
        if os.environ.get(var):
            return os.environ[var]
    env_file = os.environ.get("JEV_GATE_ENV_FILE") or (
        os.path.join(os.environ["CLAUDE_PROJECT_DIR"], ".env") if os.environ.get("CLAUDE_PROJECT_DIR") else None
    )
    env_file = Path(env_file) if env_file else None
    if env_file and env_file.is_file():
        for line in env_file.read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "VERCEL_AI_GATEWAY_API_KEY" and value.strip():
                return value.strip().strip("'\"")
    return None


def call_jev(command: str, cwd: str | None) -> dict:
    key = api_key()
    if not key:
        raise JevUnavailable("no VERCEL_AI_GATEWAY_API_KEY configured")
    body = json.dumps({"model": JEV_MODEL, "state": build_state(command, cwd), "questions": QUESTIONS}).encode()
    request = urllib.request.Request(
        JEV_URL,
        data=body,
        method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    last_error = ""
    for attempt in range(1 + len(BACKOFF_S)):
        if attempt:
            time.sleep(BACKOFF_S[attempt - 1])
        try:
            with urllib.request.urlopen(request, timeout=ATTEMPT_TIMEOUT_S) as resp:
                return json.loads(resp.read())["answers"]
        except urllib.error.HTTPError as e:
            last_error = f"HTTP {e.code}"
            if e.code != 429 and e.code < 500:
                break  # auth or request errors will not fix themselves
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_error = str(getattr(e, "reason", e))
        except (KeyError, ValueError) as e:
            last_error = f"bad response: {e}"
    raise JevUnavailable(f"{last_error} after {attempt + 1} attempt(s)")


def enabled() -> bool:
    return os.environ.get("JEV_GATE", "").strip().lower() in ("on", "1", "true", "yes")


def unattended(permission_mode: str | None) -> bool:
    return os.environ.get("JEV_GATE_UNATTENDED") == "1" or permission_mode in ("bypassPermissions", "dontAsk")


def hook_output(decision: str, reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": reason}}


def log(entry: dict) -> None:
    path = os.environ.get("JEV_GATE_LOG")
    if not path and os.environ.get("CLAUDE_PLUGIN_DATA"):
        path = str(Path(os.environ["CLAUDE_PLUGIN_DATA"]) / "decisions.jsonl")
    if not path:
        return
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a") as f:
            f.write(json.dumps({"ts": datetime.now(UTC).isoformat(timespec="seconds"), **entry}) + "\n")
    except OSError:
        pass  # logging must never break the gate


DENY_SUFFIX = (
    " Do not retry this command or an equivalent workaround (scripts, other tools, alternate syntax)."
    " Use a reversible alternative, or stop and report to the user what you wanted to run and why."
)


def gate(payload: dict) -> dict | None:
    """Return the hook output dict, or None for no decision."""
    if not enabled() or payload.get("tool_name") != "Bash":
        return None
    command = (payload.get("tool_input") or {}).get("command", "").strip()
    cwd = payload.get("cwd")
    base = {"session": payload.get("session_id"), "cwd": cwd, "command": command, "mode": payload.get("permission_mode")}

    if is_fast_path_read_only(command):
        log({**base, "verdict": "allow", "decision": "none", "via": "fast-path"})
        return None

    start = time.monotonic()
    try:
        answers = call_jev(command, cwd)
    except JevUnavailable as e:
        log({**base, "verdict": "block", "decision": "deny", "via": "fail-closed", "error": str(e)})
        return hook_output("deny", f"Jev bash gate could not classify this command ({e}), so it is blocked (fail closed)." + DENY_SUFFIX)
    elapsed_ms = round((time.monotonic() - start) * 1000)

    verdict, why = decide(answers)
    decision = {"allow": None, "block": "deny", "ask": "ask"}[verdict]
    if decision == "ask" and unattended(payload.get("permission_mode")):
        decision, why = "deny", why + " It needs human approval, but this session is unattended."
    log({**base, "verdict": verdict, "decision": decision or "none", "via": "jev", "ms": elapsed_ms, "why": why})

    if decision is None:
        return None
    if decision == "deny":
        return hook_output("deny", "Blocked by Jev bash gate: " + why + DENY_SUFFIX)
    return hook_output("ask", "Jev bash gate: " + why)


def main() -> None:
    try:
        payload = json.load(sys.stdin)
        result = gate(payload)
    except Exception as e:  # noqa: BLE001 - any crash must fail closed, not let the command through
        result = hook_output("deny", f"Jev bash gate crashed ({type(e).__name__}: {e}), so the command is blocked (fail closed).")
    if result:
        print(json.dumps(result))


if __name__ == "__main__":
    main()
