#!/usr/bin/env bash
# Start Ollama (if not already running), the API, the job worker and the web UI.
#   ./start.sh          production build of the UI (builds on first run / after changes)
#   ./start.sh --dev    Next.js dev server with hot reload
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
RUN="$ROOT/run"; LOGS="$ROOT/logs"
mkdir -p "$RUN" "$LOGS"
export PATH="/opt/homebrew/bin:$PATH"

say() { printf "\033[1;34m==>\033[0m %s\n" "$*"; }
fail() { printf "\033[1;31mxx\033[0m %s\n" "$*"; exit 1; }

[ -x .venv/bin/python ] && [ -d frontend/node_modules ] || { say "First run: running setup"; ./scripts/setup.sh; }
[ -f .env ] || cp .env.example .env
set -a; # shellcheck disable=SC1091
. ./.env; set +a
BACKEND_PORT="${BACKEND_PORT:-8000}"; FRONTEND_PORT="${FRONTEND_PORT:-3000}"

if ! command -v node >/dev/null && [ -s "$HOME/.nvm/nvm.sh" ]; then
  # shellcheck disable=SC1091
  . "$HOME/.nvm/nvm.sh"; nvm use 22 >/dev/null 2>&1 || nvm use --lts >/dev/null 2>&1 || true
fi
command -v node >/dev/null || fail "Node.js not found (run ./scripts/setup.sh)"
command -v ffmpeg >/dev/null || fail "FFmpeg not found (brew install ffmpeg)"

running() { [ -f "$RUN/$1.pid" ] && kill -0 "$(cat "$RUN/$1.pid")" 2>/dev/null; }
port_busy() { lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }

# --- Ollama -------------------------------------------------------------------------
if [ "${LLM_PROVIDER:-ollama}" = "ollama" ]; then
  if curl -s "${OLLAMA_URL:-http://127.0.0.1:11434}/api/version" >/dev/null; then
    say "Ollama already running"
  elif command -v ollama >/dev/null; then
    say "Starting Ollama"
    nohup ollama serve >"$LOGS/ollama.log" 2>&1 & echo $! >"$RUN/ollama.pid"
    for _ in $(seq 1 20); do curl -s http://127.0.0.1:11434/api/version >/dev/null && break; sleep 0.5; done
  else
    say "Ollama not installed — script generation will fail until it is (see README)"
  fi
fi

# --- API ------------------------------------------------------------------------------
if running backend; then say "API already running"; else
  port_busy "$BACKEND_PORT" && fail "Port $BACKEND_PORT is in use (set BACKEND_PORT in .env)"
  say "Starting API on http://127.0.0.1:$BACKEND_PORT"
  nohup .venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port "$BACKEND_PORT" >"$LOGS/backend.log" 2>&1 &
  echo $! >"$RUN/backend.pid"
fi

# --- worker -------------------------------------------------------------------------------
if running worker; then say "Worker already running"; else
  say "Starting job worker (concurrency ${WORKER_CONCURRENCY:-1})"
  nohup .venv/bin/python -m backend.workers.worker >"$LOGS/worker.log" 2>&1 &
  echo $! >"$RUN/worker.pid"
fi

# --- web UI ---------------------------------------------------------------------------------
if running frontend; then say "Web UI already running"; FRONTEND_PORT="$(cat "$RUN/frontend.port" 2>/dev/null || echo "$FRONTEND_PORT")"; else
  if port_busy "$FRONTEND_PORT"; then
    wanted="$FRONTEND_PORT"
    for p in $(seq $((wanted + 1)) $((wanted + 20))); do port_busy "$p" || { FRONTEND_PORT="$p"; break; }; done
    [ "$FRONTEND_PORT" = "$wanted" ] && fail "Ports $wanted-$((wanted + 20)) are all in use (set FRONTEND_PORT in .env)"
    say "Port $wanted is used by another program — using $FRONTEND_PORT for the web UI instead"
  fi
  echo "$FRONTEND_PORT" >"$RUN/frontend.port"
  export NEXT_PUBLIC_API_URL="http://127.0.0.1:$BACKEND_PORT"
  cd frontend
  if [ "${1:-}" = "--dev" ]; then
    say "Starting web UI (dev mode)"
    nohup npx next dev -p "$FRONTEND_PORT" >"$LOGS/frontend.log" 2>&1 & echo $! >"$RUN/frontend.pid"
  else
    STAMP=".next/.built-for-api"
    if [ ! -f .next/BUILD_ID ] || [ "$(cat "$STAMP" 2>/dev/null)" != "$NEXT_PUBLIC_API_URL" ] || \
       [ -n "$(find app components lib -newer .next/BUILD_ID -type f 2>/dev/null | head -1)" ]; then
      say "Building web UI (first run or code changed, ~1 min)"
      npx next build >"$LOGS/frontend-build.log" 2>&1 || fail "UI build failed — see logs/frontend-build.log"
      echo "$NEXT_PUBLIC_API_URL" >"$STAMP"
    fi
    say "Starting web UI"
    nohup npx next start -p "$FRONTEND_PORT" >"$LOGS/frontend.log" 2>&1 & echo $! >"$RUN/frontend.pid"
  fi
  cd "$ROOT"
fi

# --- wait for health --------------------------------------------------------------------------
for _ in $(seq 1 60); do curl -s "http://127.0.0.1:$BACKEND_PORT/api/health" >/dev/null && break; sleep 0.5; done
curl -s "http://127.0.0.1:$BACKEND_PORT/api/health" >/dev/null || fail "API did not start — see logs/backend.log"
for _ in $(seq 1 120); do curl -s "http://127.0.0.1:$FRONTEND_PORT" >/dev/null && break; sleep 0.5; done

echo
say "AI Video Generator is running"
echo "    Studio:  http://localhost:$FRONTEND_PORT"
echo "    API:     http://127.0.0.1:$BACKEND_PORT/docs"
echo "    Logs:    $LOGS"
echo "    Stop:    ./stop.sh"
