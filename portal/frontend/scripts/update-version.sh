#!/bin/bash
# Update version.json with current git commit hash and timestamp

COMMIT_HASH=$(git rev-parse --short HEAD)
TIMESTAMP=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
# Escape double quotes and backslashes for valid JSON
COMMIT_MESSAGE=$(git log -1 --pretty=%B | head -n 1 | sed 's/\\/\\\\/g' | sed 's/"/\\"/g')

cat > public/version.json <<EOF
{
  "commit": "$COMMIT_HASH",
  "timestamp": "$TIMESTAMP",
  "message": "$COMMIT_MESSAGE"
}
EOF

echo "Updated version.json: commit=$COMMIT_HASH, timestamp=$TIMESTAMP"
