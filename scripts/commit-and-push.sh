#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 || -z "$1" ]]; then
  echo "Usage: $0 '<emoji> <imperative phrase>'" >&2
  exit 2
fi

git add -A
git commit -m "$1"
git push

