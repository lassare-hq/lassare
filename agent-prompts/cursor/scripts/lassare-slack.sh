#!/bin/bash
# Resolve project root: script lives at .cursor/scripts/ so project root is ../..
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

mkdir -p "$PROJECT_ROOT/.lassare"
echo "slack" > "$PROJECT_ROOT/.lassare/mode.txt"
rm -f "$PROJECT_ROOT/.lassare/stop-asked-marker"

echo "Switched to SLACK mode (use Auto-Run in Sandbox + Allow All network; hook gates dangerous commands)"
