# Jev Bash Gate

Classify bash commands with the Jev model and gate what AI agents are allowed to run.
The repo has two parts that share one classifier and one policy, defined in `plugins/jev-gate/scripts/jev_gate.py`, so they always agree.

## 1. Playground

A small web page where you type a bash command and see how Jev classifies it.
It shows the verdict (ALLOW / ASK / BLOCK), Jev's probabilities, latency and cost.
The sliders re-run the policy in the browser without another Jev call.

### Requirements

- [uv](https://docs.astral.sh/uv/) and [just](https://just.systems/)
- A [Vercel AI Gateway](https://vercel.com/ai-gateway) API key

### Start and stop

```bash
cp .env.example .env   # then set VERCEL_AI_GATEWAY_API_KEY in .env
just up                # starts in the background on http://localhost:8765, logs to server.log
just down              # stops it
```

To use another port, pass it to both commands, for example `just port=8766 up` and `just port=8766 down`.

## 2. Claude Code plugin

`jev-gate` is a Claude Code plugin with a PreToolUse hook that classifies every Bash command an agent is about to run, including commands run by subagents.
It blocks irreversible commands, asks a human about uncertain ones, and fails closed when Jev cannot be reached.
See [plugins/jev-gate/README.md](plugins/jev-gate/README.md) for the policy table, failure handling and limits.

The plugin is installed once for your user, but it is **off by default**.
It only gates sessions where you turn it on, per session or per project.

### Requirements

- Claude Code 2.1.275 or later
- `python3` 3.11 or later on your `PATH` (the hook is stdlib only, nothing to install)
- A [Vercel AI Gateway](https://vercel.com/ai-gateway) API key

### Install

This repo is also a plugin marketplace.
Install the plugin at user scope from your terminal:

```bash
claude plugin install jev-gate --marketplace zachary-walters/jev-demo-bash-gate
```

Or from inside a Claude Code session:

```text
/plugin marketplace add zachary-walters/jev-demo-bash-gate
/plugin install jev-gate@jev-demo-bash-gate
```

### Set the API key

Store the key in the plugin's settings, where Claude Code keeps it as a sensitive value:

```text
/plugin configure jev-gate@jev-demo-bash-gate
```

Alternatively, export `VERCEL_AI_GATEWAY_API_KEY` in the environment Claude Code starts from.
If neither is set, the hook falls back to `VERCEL_AI_GATEWAY_API_KEY` in the project's `.env`.

### Turn it on

The gate does nothing unless `JEV_GATE` is `on` (`1`, `true` and `yes` also work) in Claude Code's environment.

**Per session:** set it when you start Claude Code.

```bash
JEV_GATE=on claude
JEV_GATE=on claude -p --dangerously-skip-permissions "your task"
```

**Per project:** set it in the project's Claude Code settings, and every session started in that project is gated.
Use `.claude/settings.json` to gate everyone who works in the repo, or `.claude/settings.local.json` to gate only your own sessions.

```json
{
  "env": { "JEV_GATE": "on" }
}
```

In unattended sessions (`bypassPermissions` or `dontAsk` mode), both BLOCK and ASK deny, and the agent gets the reason so it can choose a safer path.
In interactive sessions, ASK shows Claude Code's normal permission prompt with Jev's reasoning.

### Watch decisions

Decisions are appended as JSON lines to `~/.claude/plugins/data/jev-gate-jev-demo-bash-gate/decisions.jsonl`.
Sessions where the gate is off are not logged.
From a clone of this repo you can follow them live, and test a single command against the hook without running it:

```bash
just log
just gate 'git push --force origin main'
just gate 'git reset --hard HEAD~3' bypassPermissions
```

### Update or remove

```bash
claude plugin marketplace update jev-demo-bash-gate
claude plugin update jev-gate@jev-demo-bash-gate
claude plugin uninstall jev-gate@jev-demo-bash-gate
```

### Develop the plugin

`just agent` starts Claude Code with this checkout's copy of the plugin loaded and turned on, using the key from this repo's `.env`.
It takes the place of the installed copy for that session, so edits to the hook apply without reinstalling.
Run it from any directory, and extra arguments are passed to `claude`.

```bash
just agent
just agent -p --dangerously-skip-permissions "your task"
```

Check the manifests before publishing a change:

```bash
claude plugin validate .
```
