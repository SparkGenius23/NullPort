#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE_FILE="$ROOT_DIR/samples/mainframe/docker-compose.tk4.yml"
AGENT_TOKEN="${AAP_AGENT_TOKEN:-}"
BACKEND_URL="${AAP_BACKEND_URL:-http://127.0.0.1:8000/api/v1}"
AGENT_NAME="${AAP_AGENT_NAME:-mainframe-bot-01}"
CONTINUOUS=false
MAX_JOBS=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --agent-token)
      AGENT_TOKEN="${2:-}"
      shift 2
      ;;
    --backend-url)
      BACKEND_URL="${2:-}"
      shift 2
      ;;
    --agent-name)
      AGENT_NAME="${2:-}"
      shift 2
      ;;
    --continuous)
      CONTINUOUS=true
      shift
      ;;
    --max-jobs)
      MAX_JOBS="${2:-}"
      CONTINUOUS=true
      shift 2
      ;;
    --once)
      CONTINUOUS=false
      shift
      ;;
    --help)
      cat <<'USAGE'
Usage: scripts/mainframe/run-mainframe-mvp.sh --agent-token <token> [options]

Starts the TK4/TK5 demo compose target and runs the Python mainframe bot.

Required:
  --agent-token TOKEN     Bot token returned by /api/v1/agents/register

Options:
  --backend-url URL       default http://127.0.0.1:8000/api/v1
  --agent-name NAME       default mainframe-bot-01
  --continuous            keep polling; default is one cycle
  --once                  run one cycle; default
  --max-jobs N            poll until N jobs are processed, then exit

Optional:
  AAP_TN3270_HOST        default 127.0.0.1
  AAP_TN3270_PORT        default 3270
USAGE
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      echo "Run with --help for usage." >&2
      exit 1
      ;;
  esac
done

if [[ -z "$AGENT_TOKEN" ]]; then
  echo "--agent-token is required. Register mainframe-bot-01 first and pass the returned token." >&2
  exit 1
fi

export AAP_BACKEND_URL="$BACKEND_URL"
export AAP_AGENT_TOKEN="$AGENT_TOKEN"
export AAP_AGENT_NAME="$AGENT_NAME"
export AAP_TN3270_HOST="${AAP_TN3270_HOST:-127.0.0.1}"
export AAP_TN3270_PORT="${AAP_TN3270_PORT:-3270}"
export AAP_TN3270_USER="${AAP_TN3270_USER:-HERC01}"
export AAP_TN3270_PASSWORD="${AAP_TN3270_PASSWORD:-CUL8TR}"
export AAP_TN3270_LOGIN_MODE="${AAP_TN3270_LOGIN_MODE:-tk4}"
export AAP_MAINFRAME_TERMINAL_DRIVER="${AAP_MAINFRAME_TERMINAL_DRIVER:-py3270}"
export AAP_MAINFRAME_RECIPE_MODE="${AAP_MAINFRAME_RECIPE_MODE:-tk4_rakf}"
export AAP_MAINFRAME_BOOTSTRAP_DEMO="${AAP_MAINFRAME_BOOTSTRAP_DEMO:-1}"

docker compose -f "$COMPOSE_FILE" up -d --build

python3 - <<'PY'
import os
import socket
import sys
import time

host = os.environ["AAP_TN3270_HOST"]
port = int(os.environ["AAP_TN3270_PORT"])
deadline = time.time() + 90
while time.time() < deadline:
    try:
        with socket.create_connection((host, port), timeout=2):
            sys.exit(0)
    except OSError:
        time.sleep(2)
print(f"TN3270 target {host}:{port} did not become reachable", file=sys.stderr)
sys.exit(1)
PY

if command -v s3270 >/dev/null 2>&1; then
  cd "$ROOT_DIR/agents/mainframe"
  if [[ ! -d .venv ]]; then
    python3 -m venv .venv
  fi
  . .venv/bin/activate
  pip install -r requirements.txt
  if [[ "$CONTINUOUS" == "true" ]]; then
    if [[ -n "$MAX_JOBS" ]]; then
      python agent.py --max-jobs "$MAX_JOBS"
    else
      python agent.py
    fi
  else
    python agent.py --once
  fi
else
  IMAGE_NAME="${AAP_MAINFRAME_AGENT_IMAGE:-aap-mainframe-agent:local}"
  docker build -t "$IMAGE_NAME" -f "$ROOT_DIR/agents/mainframe/Dockerfile" "$ROOT_DIR"
  DOCKER_ARGS=(
    --rm
    --network host
    -e AAP_BACKEND_URL
    -e AAP_AGENT_TOKEN
    -e AAP_AGENT_NAME
    -e AAP_TN3270_HOST
    -e AAP_TN3270_PORT
    -e AAP_TN3270_USER
    -e AAP_TN3270_PASSWORD
    -e AAP_TN3270_LOGIN_MODE
    -e AAP_TN3270_DEVICE_TYPE
    -e AAP_TN3270_LU_NAME
    -e AAP_TN3270_ENHANCED
    -e AAP_TN3270_SSL
    -e AAP_MAINFRAME_TERMINAL_DRIVER
    -e AAP_MAINFRAME_RECIPE_MODE
    -e AAP_MAINFRAME_BOOTSTRAP_DEMO
    -e AAP_HERCULES_CONSOLE_URL
    -e AAP_MAINFRAME_LOOKUP_COMMAND
    -e AAP_MAINFRAME_GRANT_COMMAND
    -e AAP_MAINFRAME_REVOKE_COMMAND
    -e AAP_CLAIM_LIMIT
    -e AAP_POLL_SECONDS
  )
  if [[ "$CONTINUOUS" == "true" ]]; then
    if [[ -n "$MAX_JOBS" ]]; then
      docker run "${DOCKER_ARGS[@]}" "$IMAGE_NAME" python /app/agent.py --max-jobs "$MAX_JOBS"
    else
      docker run "${DOCKER_ARGS[@]}" "$IMAGE_NAME" python /app/agent.py
    fi
  else
    docker run "${DOCKER_ARGS[@]}" "$IMAGE_NAME" python /app/agent.py --once
  fi
fi
