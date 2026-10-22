#!/bin/sh
# Copies the app plus selected pre-crawled sites into a Hugging Face Space checkout.
# Usage: deploy/huggingface/sync_space.sh <space-checkout-dir> <site-id> [<site-id> ...]
set -e
SPACE="$1"; shift
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

rm -rf "$SPACE/src" "$SPACE/data"
mkdir -p "$SPACE/data"
cp -R "$ROOT/src" "$ROOT/pyproject.toml" "$ROOT/uv.lock" "$ROOT/.python-version" \
      "$ROOT/Dockerfile" "$ROOT/.dockerignore" "$SPACE/"
cp "$ROOT/deploy/huggingface/README.md" "$SPACE/README.md"
for site in "$@"; do
  cp -R "$ROOT/data/$site" "$SPACE/data/"
done
find "$SPACE/src" -name __pycache__ -prune -exec rm -rf {} +
echo "Synced app and sites ($*) into $SPACE"
