#!/usr/bin/env bash
# Stop everything start.sh launched. The worker re-queues an in-progress job so it resumes next start.
# Ollama is only stopped if start.sh started it.
set -uo pipefail
cd "$(dirname "$0")"
RUN="$(pwd)/run"

say() { printf "\033[1;34m==>\033[0m %s\n" "$*"; }

stop_one() {
  local name="$1" grace="${2:-10}" pidfile="$RUN/$1.pid"
  [ -f "$pidfile" ] || return 0
  local pid; pid="$(cat "$pidfile")"
  if kill -0 "$pid" 2>/dev/null; then
    say "Stopping $name (pid $pid)"
    # stop the process group too (npx/next spawn children)
    pkill -TERM -P "$pid" 2>/dev/null; kill -TERM "$pid" 2>/dev/null
    for _ in $(seq 1 $((grace * 2))); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
    if kill -0 "$pid" 2>/dev/null; then pkill -KILL -P "$pid" 2>/dev/null; kill -KILL "$pid" 2>/dev/null; fi
  fi
  rm -f "$pidfile"
}

stop_one frontend 5
rm -f "$RUN/frontend.port"
stop_one worker 30   # lets the current step finish and re-queues the job
stop_one backend 5
stop_one ollama 5
say "Stopped"
