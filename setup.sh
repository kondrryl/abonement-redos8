#!/usr/bin/env bash
# Запуск от root через интерактивный SSH на web.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
[[ $EUID -eq 0 ]] || { echo "Запустите на web от root"; exit 1; }
source /etc/os-release
[[ $ID == redos && $VERSION_ID == 8.* ]] || { echo 'Требуется РЕД ОС 8'; exit 1; }
if [[ $# == 0 ]]; then
  read -rp "IPv4 второй ВМ (db): " db
  set -- "$db"
fi
python3 configure.py "$@"
db=$(awk '/^\[db\]/{getline; print; exit}' deploy/inventory.ini)
web=$(awk '/^\[web\]/{getline; print; exit}' deploy/inventory.ini)
ip -o -4 addr show | awk '{print $4}' | cut -d/ -f1 | grep -Fxq "$web" || { echo "Запускайте только на $web"; exit 1; }
dnf -y install python3-pip openssh-clients ca-certificates
echo 'Сверьте отпечаток ключа db с выводом ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub на её консоли.'
ssh -o ConnectTimeout=10 root@"$db" 'cat /etc/os-release; getenforce'
bash deploy.sh syntax
bash deploy.sh precheck
echo 'Предварительные проверки пройдены. Следующий шаг: bash deploy.sh site'
