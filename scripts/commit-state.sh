#!/usr/bin/env bash
# Commits data/state.json and docs/ if they changed, retrying on concurrent pushes.
set -euo pipefail
msg="${1:-Update state}"
git config user.name "dealbot"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add data docs
if git diff --cached --quiet; then
  echo "changed=false" >> "${GITHUB_OUTPUT:-/dev/null}"
  echo "No state changes."
  exit 0
fi
git commit -m "$msg [skip ci]"
for i in 1 2 3; do
  if git push; then
    echo "changed=true" >> "${GITHUB_OUTPUT:-/dev/null}"
    exit 0
  fi
  git pull --rebase
done
echo "Failed to push state after 3 attempts" >&2
exit 1
