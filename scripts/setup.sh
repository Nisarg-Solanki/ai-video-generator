#!/usr/bin/env bash
# One-time setup for macOS: system tools, Python venv, frontend deps, LLM model, voices, music.
# Safe to re-run: every step skips work that is already done.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"

say() { printf "\033[1;34m==>\033[0m %s\n" "$*"; }
warn() { printf "\033[1;33m!!\033[0m %s\n" "$*"; }

# Prefer the native Apple-silicon Homebrew if present.
BREW=""
for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && BREW="$b" && break; done
if [ "$(uname -m)" = "arm64" ] && [ -x /opt/homebrew/bin/brew ]; then BREW=/opt/homebrew/bin/brew; fi
export PATH="/opt/homebrew/bin:$PATH"

# --- system tools -------------------------------------------------------------------
if ! command -v ffmpeg >/dev/null; then
  [ -n "$BREW" ] || { warn "Homebrew not found. Install it from https://brew.sh, then re-run."; exit 1; }
  say "Installing FFmpeg"; "$BREW" install ffmpeg
fi
if ! command -v ollama >/dev/null; then
  [ -n "$BREW" ] || { warn "Install Ollama from https://ollama.com/download, then re-run."; exit 1; }
  say "Installing Ollama"; "$BREW" install ollama
fi

# --- Python -------------------------------------------------------------------------
PY=""
for p in python3.12 python3.13 python3.11 python3; do
  if command -v "$p" >/dev/null && "$p" -c 'import sys; exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    PY="$(command -v "$p")"; break
  fi
done
[ -n "$PY" ] || { warn "Python 3.10+ is required (brew install python@3.12)"; exit 1; }
if [ ! -x .venv/bin/python ]; then
  say "Creating Python virtual environment with $PY"
  "$PY" -m venv .venv
fi
say "Installing backend dependencies"
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r backend/requirements.txt

# --- Node / frontend -------------------------------------------------------------------
if ! command -v node >/dev/null && [ -s "$HOME/.nvm/nvm.sh" ]; then
  # shellcheck disable=SC1091
  . "$HOME/.nvm/nvm.sh" && nvm use 22 >/dev/null 2>&1 || nvm use --lts >/dev/null 2>&1 || true
fi
if ! command -v node >/dev/null; then
  [ -n "$BREW" ] || { warn "Node.js 20+ is required (https://nodejs.org)"; exit 1; }
  say "Installing Node.js"; "$BREW" install node
fi
say "Installing frontend dependencies (node $(node -v))"
(cd frontend && npm install --no-audit --no-fund --loglevel=error)

# --- config ----------------------------------------------------------------------------
[ -f .env ] || { cp .env.example .env; say "Created .env (add your free Pixabay key there or on the Settings page)"; }

# --- models & assets -----------------------------------------------------------------------
MODEL="$(grep -E '^OLLAMA_MODEL=' .env | cut -d= -f2)"; MODEL="${MODEL:-qwen2.5:3b}"
if ! curl -s http://127.0.0.1:11434/api/version >/dev/null; then
  say "Starting Ollama temporarily to download the model"
  (ollama serve >/dev/null 2>&1 &) ; sleep 3
fi
if ! ollama list 2>/dev/null | grep -q "^${MODEL}"; then
  say "Downloading LLM $MODEL (about 2 GB, one time)"; ollama pull "$MODEL"
fi
say "Installing Piper voices"
.venv/bin/python scripts/install_voices.py
say "Generating the royalty-free music library"
.venv/bin/python scripts/generate_music.py

say "Setup complete. Start the app with ./start.sh"
