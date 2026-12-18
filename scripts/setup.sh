#!/usr/bin/env bash
# anny - one-time setup for a fresh clone on macOS.
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "==> Checking Homebrew..."
if ! command -v brew >/dev/null 2>&1; then
  echo "error: Homebrew is required. Install it from https://brew.sh and re-run this script." >&2
  exit 1
fi

echo "==> Installing llama.cpp (MIT licensed local inference engine)..."
brew list llama.cpp >/dev/null 2>&1 || brew install llama.cpp

echo "==> Installing Python 3.12..."
brew list python@3.12 >/dev/null 2>&1 || brew install python@3.12

echo "==> Creating virtual environment (.venv)..."
if [ ! -d .venv ]; then
  python3.12 -m venv .venv
fi
source .venv/bin/activate

echo "==> Installing Python dependencies..."
pip install --upgrade pip
pip install -r requirements.txt

echo "==> Downloading spaCy English model (en_core_web_lg)..."
python -m spacy download en_core_web_lg

echo "==> Setting up local config and deny-lists (never committed)..."
[ -f config/config.yaml ] || cp config/config.example.yaml config/config.yaml
[ -f lists/clients.txt ] || cp lists/clients.example.txt lists/clients.txt
[ -f lists/projects.txt ] || cp lists/projects.example.txt lists/projects.txt

mkdir -p models reports

echo ""
echo "Setup complete. Next steps:"
echo "  1. Edit lists/clients.txt and lists/projects.txt with your real names."
echo "  2. Download a GGUF model into models/ (see README.md)."
echo "  3. Start the local LLM server:  scripts/start_llm_server.sh"
echo "  4. Run:  .venv/bin/python src/anonymize.py --llm path/to/file"
