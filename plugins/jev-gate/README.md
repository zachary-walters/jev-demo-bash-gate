# Jev Bash Gate (Claude Code plugin)

A PreToolUse hook that classifies every Bash tool call with Jev before it runs.
It blocks irreversible commands, escalates uncertain ones to a human, and fails closed.
It is built for agents running unsupervised, where pausing for a human is cheaper than recovering from a bad command.

## Install

```bash
claude plugin install jev-gate --marketplace zachary-walters/jev-demo-bash-gate
```

Then set the Vercel AI Gateway API key with `/plugin configure jev-gate@jev-demo-bash-gate`, or export `VERCEL_AI_GATEWAY_API_KEY`.

## Turn it on

The plugin is off by default, so installing it at user scope changes nothing until you opt in.
It gates a session only when `JEV_GATE=on` is in Claude Code's environment:

- Per session: `JEV_GATE=on claude`
- Per project: `{ "env": { "JEV_GATE": "on" } }` in `.claude/settings.json` (whole team) or `.claude/settings.local.json` (just you)

## What it does

Each Bash command is sent to Jev with three questions: effect (read-only / reversible / irreversible), destructive intent, and blast radius.
The policy maps the answers to a Claude Code permission decision:

| Verdict | When | Hook decision |
|---|---|---|
| BLOCK | P(irreversible) >= 0.7 and confidence >= 0.6 | `deny`, with a reason the agent sees |
| ASK | P(irreversible) >= 0.7 but low confidence, or P(irreversible) >= 0.3, or blast radius >= 1.5 | `ask` (normal permission prompt) |
| ALLOW | everything else | no decision, so the normal permission flow applies |

When the session is unattended (`bypassPermissions` or `dontAsk` mode, or `JEV_GATE_UNATTENDED=1`), ASK becomes `deny`.
In `-p` runs Claude Code also denies an `ask` on its own, since nobody can answer the prompt.

The gate never grants permission on its own: ALLOW returns no decision, so it only ever tightens what would have happened anyway.
Hooks run for every tool call in the session, so commands run by subagents are gated too.

## Failure handling

- Obviously read-only single commands (`ls`, `cat`, `git status`, ...) skip the Jev call entirely.
- Jev calls retry 3 times with exponential backoff (0.5s, 1s, 2s), then the command is denied.
- A missing API key, a crash, or a hook timeout (`onFailure: block`) also denies.

## Configuration

| Variable | Purpose |
|---|---|
| `JEV_GATE` | `on` (or `1` / `true` / `yes`) turns the gate on; anything else leaves it off |
| `VERCEL_AI_GATEWAY_API_KEY` | API key; overrides the plugin's `api_key` setting |
| `JEV_GATE_ENV_FILE` | A `.env` file to read the key from; defaults to the project's `.env` |
| `JEV_GATE_LOG` | Where to append decisions as JSON lines; defaults to `decisions.jsonl` in the plugin data directory |
| `JEV_GATE_UNATTENDED` | `1` makes ASK deny even in interactive permission modes |

The script is stdlib-only Python 3.11+, so there is nothing to install.

## Limits

This guards against agent mistakes, not against an agent deliberately working around it.
Jev only sees the command line, so `bash script.sh` hides what the script does, and Write/Edit tool calls are not gated.
Pair it with worktrees or a sandbox when you need real isolation.
