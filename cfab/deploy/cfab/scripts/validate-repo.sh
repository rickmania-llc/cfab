#!/bin/bash
# validate-repo.sh - Validate a git repository and return info
#
# Usage: validate-repo.sh <path>
# Output: JSON with repository information
#
# Exit codes:
#   0 - Valid git repository
#   1 - Not a git repository
#   2 - Path does not exist

set -e

PATH_ARG="${1:-.}"

# Resolve to absolute path
REPO_PATH=$(cd "$PATH_ARG" 2>/dev/null && pwd) || {
    echo '{"valid": false, "error": "Path does not exist"}'
    exit 2
}

# Check if it's a git repository
if ! git -C "$REPO_PATH" rev-parse --git-dir > /dev/null 2>&1; then
    echo '{"valid": false, "error": "Not a git repository"}'
    exit 1
fi

# Get repository information
BRANCH=$(git -C "$REPO_PATH" branch --show-current 2>/dev/null || echo "HEAD")
REMOTE=$(git -C "$REPO_PATH" remote get-url origin 2>/dev/null || echo "")
ROOT=$(git -C "$REPO_PATH" rev-parse --show-toplevel 2>/dev/null)
COMMIT=$(git -C "$REPO_PATH" rev-parse --short HEAD 2>/dev/null || echo "")

# Get directory name as default project id
DIR_NAME=$(basename "$ROOT")

# Output JSON
cat << EOF
{
  "valid": true,
  "path": "$ROOT",
  "branch": "$BRANCH",
  "remote": "$REMOTE",
  "commit": "$COMMIT",
  "dir_name": "$DIR_NAME"
}
EOF

exit 0
