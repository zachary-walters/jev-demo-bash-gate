port := "8765"

# Start the playground in the background
up:
    @if lsof -ti:{{port}} >/dev/null; then echo "Already running on http://localhost:{{port}}"; exit 0; fi; \
    nohup uv run uvicorn app:app --port {{port}} > server.log 2>&1 & \
    for i in $(seq 1 40); do curl -s -o /dev/null localhost:{{port}}/ && break; sleep 0.25; done; \
    curl -s -o /dev/null localhost:{{port}}/ && echo "Running on http://localhost:{{port}} (logs: server.log)" || { echo "Failed to start, see server.log"; exit 1; }

# Stop the playground
down:
    @pids=$(lsof -ti:{{port}}); if [ -z "$pids" ]; then echo "Not running."; exit 0; fi; \
    kill $pids; for i in $(seq 1 40); do lsof -ti:{{port}} >/dev/null || break; sleep 0.25; done; \
    if lsof -ti:{{port}} >/dev/null; then kill -9 $(lsof -ti:{{port}}); fi; echo "Stopped."

# Plugin development: start Claude Code gated by this checkout's copy of the plugin, in the directory you run this from. Extra args go to claude.
[no-cd]
agent *args:
    @JEV_GATE=on JEV_GATE_ENV_FILE="{{justfile_directory()}}/.env" JEV_GATE_LOG="{{justfile_directory()}}/logs/jev-gate.jsonl" \
    claude --plugin-dir "{{justfile_directory()}}/plugins/jev-gate" {{args}}

# Follow gate decisions from the installed plugin and from `just agent` sessions
log:
    @mkdir -p logs && touch logs/jev-gate.jsonl
    @tail -n 20 -q -F logs/jev-gate.jsonl "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/data/jev-gate-jev-demo-bash-gate/decisions.jsonl" 2>/dev/null \
      | jq -r --unbuffered '"\(.ts[11:19])  \((.verdict | ascii_upcase) + "     " | .[0:5])  \(.via)\t\(.command)"'

# Run one command through the hook with the gate on (classify only, never executes it): just gate 'rm -rf src'
[positional-arguments]
gate command mode="default":
    @jq -nc --arg c "$1" --arg m "${2:-default}" '{tool_name:"Bash", permission_mode:$m, cwd:env.PWD, tool_input:{command:$c}}' \
      | JEV_GATE=on JEV_GATE_ENV_FILE=.env JEV_GATE_LOG=logs/jev-gate.jsonl python3 plugins/jev-gate/scripts/jev_gate.py \
      | jq -r '.hookSpecificOutput | "\(.permissionDecision | ascii_upcase): \(.permissionDecisionReason)"' \
      | grep . || echo "ALLOW: no decision, normal permission flow applies"
