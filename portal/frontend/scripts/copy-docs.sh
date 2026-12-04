#!/bin/bash
# Copy docs/operations/ to portal build
#
# This script copies documentation from docs/operations/ to the public folder
# so they can be served as static assets and rendered by the admin docs page.
#
# Run during prebuild to ensure docs are always up-to-date.

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
FRONTEND_DIR="$(dirname "$SCRIPT_DIR")"
REPO_ROOT="$(cd "$FRONTEND_DIR/../.." && pwd)"

SOURCE_DIR="$REPO_ROOT/docs/operations"
DEST_DIR="$FRONTEND_DIR/public/docs"

# Create destination directory if it doesn't exist
mkdir -p "$DEST_DIR"

# Copy all markdown files from docs/operations/
if [ -d "$SOURCE_DIR" ]; then
  echo "Copying docs from $SOURCE_DIR to $DEST_DIR"
  cp -f "$SOURCE_DIR"/*.md "$DEST_DIR/" 2>/dev/null || true

  # List copied files
  COPIED_FILES=$(ls -1 "$DEST_DIR"/*.md 2>/dev/null | wc -l | tr -d ' ')
  echo "Copied $COPIED_FILES documentation files"
else
  echo "Warning: Source directory $SOURCE_DIR does not exist"
  echo "No documentation files will be available"
fi
