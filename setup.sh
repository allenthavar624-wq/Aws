#!/usr/bin/env bash
set -euo pipefail

echo "=== BijliGuard PC Setup (macOS / Linux) ==="

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

command -v python3 >/dev/null 2>&1 || { echo "Error: python3 (3.10+) is required." >&2; exit 1; }
command -v npm >/dev/null 2>&1 || { echo "Error: Node.js (18+) and npm are required." >&2; exit 1; }

echo "[1/2] Creating Python virtualenv and installing backend dependencies..."
cd "$ROOT_DIR/backend"
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi
./.venv/bin/python -m pip install --upgrade pip
./.venv/bin/python -m pip install -r requirements-dev.txt

echo "[2/2] Installing frontend Node dependencies..."
cd "$ROOT_DIR/frontend"
if [ -f "package-lock.json" ]; then
  npm ci
else
  npm install
fi

cd "$ROOT_DIR"
echo ""
echo "Setup complete! Start backend and frontend in two terminals:"
echo "  Terminal 1: cd backend && ./.venv/bin/python -m uvicorn app:app --reload --port 8000"
echo "  Terminal 2: cd frontend && npm run dev"
echo "Then open http://localhost:5173"
