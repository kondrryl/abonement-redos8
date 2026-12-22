#!/usr/bin/env bash
# Запуск на управляющей Linux-машине из корня проекта.
set -euo pipefail
umask 077
export PIP_DISABLE_PIP_VERSION_CHECK=1
export LANG=C.UTF-8 LC_ALL=C.UTF-8
cd "$(dirname "$0")"
if [[ ! -f deploy/inventory.ini ]]; then
  echo 'Скопируйте deploy/inventory.example.ini в deploy/inventory.ini и укажите адреса ВМ.' >&2
  exit 2
fi
test -f .venv-control/ready-red8 || {
  python3 -m venv .venv-control
  .venv-control/bin/python -m pip install -U 'ansible-core>=2.19,<2.20' 'cryptography>=46,<52'
  touch .venv-control/ready-red8
}
bin="$PWD/.venv-control/bin"
mode=${1:-syntax}
shift || true
case "$mode" in
  init) exec "$bin/python" deploy/prepare.py ;;
  client) exec "$bin/python" deploy/prepare.py --client "${1:?login}" ;;
  probe) exec "$bin/python" deploy/probe.py "$@" ;;
  syntax|precheck|site|verify|kernel|fetch|restore-test) ;;
  *) echo 'init | syntax | precheck | site | kernel | verify | fetch | restore-test | probe | client LOGIN' >&2; exit 2 ;;
esac
"$bin/python" deploy/prepare.py
cd deploy
export ANSIBLE_NOCOLOR=1
if [[ $mode == syntax ]]; then
  for book in precheck site kernel verify fetch restore-test; do
    "$bin/ansible-playbook" -i inventory.ini "$book.yml" --syntax-check "$@"
  done
  exit 0
fi
auth=()
db=$(awk '/^\[db\]/{getline; print; exit}' inventory.ini)
if ! ssh -o BatchMode=yes -o ConnectTimeout=6 "root@$db" true; then
  echo "Введите пароль SSH для db ($db) по запросу Ansible."
  auth+=(--ask-pass)
fi
exec "$bin/ansible-playbook" -i inventory.ini "$mode.yml" "${auth[@]}" "$@"
