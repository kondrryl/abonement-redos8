#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
mode=${1:-demo}
case "$mode" in
  demo|check|browser) ;;
  *) echo 'bash scripts/local.sh [demo|check|browser]' >&2; exit 2 ;;
esac
test -x .venv-local/bin/python || python3 -m venv .venv-local
py=.venv-local/bin/python
"$py" -m pip install -r requirements.txt
if [[ $mode == browser ]]; then
  "$py" -m pip install playwright
  "$py" -m playwright install chromium
  exec "$py" -m tests.browser
fi
exec "$py" -m library "$mode"
