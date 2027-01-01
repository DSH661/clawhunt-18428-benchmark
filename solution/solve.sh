#!/usr/bin/env bash
# Harbor reference-solution entry — reference only (not executed on the authoring host; bash -n checked).
# Applies solution/reference-solution.patch to the task workspace.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_ROOT="$(cd "$HERE/.." && pwd)"
TARGET="${TARGET:-/workspace}"
cd "$TARGET"
git apply --whitespace=nowarn "$PKG_ROOT/solution/reference-solution.patch"
echo "reference-solution.patch applied to $TARGET"
