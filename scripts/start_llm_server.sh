#!/usr/bin/env bash
# anny - starts the local llama.cpp server using settings from config/config.yaml.
# The server is bound to 127.0.0.1 only: nothing outside this machine can reach it.
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

PY=.venv/bin/python
if [ ! -x "$PY" ]; then PY=python3; fi

if [ ! -f config/config.yaml ]; then
  echo "error: config/config.yaml not found. Run scripts/setup.sh first." >&2
  exit 1
fi

CFG=$("$PY" -c '
import yaml
cfg = yaml.safe_load(open("config/config.yaml"))["llm"]
print(cfg["model_path"])
print(cfg.get("host", "127.0.0.1"))
print(cfg.get("port", 8080))
print(cfg.get("context_size", 8192))
')

MODEL_PATH=$(sed -n "1p" <<< "$CFG")
HOST=$(sed -n "2p" <<< "$CFG")
PORT=$(sed -n "3p" <<< "$CFG")
CTX=$(sed -n "4p" <<< "$CFG")

if [ ! -f "$MODEL_PATH" ]; then
  echo "error: model file not found at $MODEL_PATH" >&2
  echo "  Download one first - see README.md 'Download a model'." >&2
  exit 1
fi

echo "Starting llama-server on ${HOST}:${PORT} with model ${MODEL_PATH}..."
exec llama-server -m "$MODEL_PATH" --host "$HOST" --port "$PORT" -c "$CTX"
