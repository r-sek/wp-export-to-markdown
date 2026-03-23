#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# Install dependencies if needed
if ! python3 -c "import lxml, markdownify, requests, yaml, click" 2>/dev/null; then
    echo "Installing dependencies..."
    pip3 install -q -r "$SCRIPT_DIR/requirements.txt"
fi

exec python3 "$SCRIPT_DIR/wp_to_markdown.py" "$@"
