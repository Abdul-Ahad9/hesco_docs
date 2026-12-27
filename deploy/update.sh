#!/usr/bin/env bash
# Run on the VPS as root:
#   ssh root@<VPS-IP> /opt/hesco-docs/deploy/update.sh
set -euo pipefail
cd /opt/hesco-docs
sudo -u hesco git pull --ff-only
sudo -u hesco .venv/bin/pip install -q -r requirements.txt
# the way the program is started can change between versions
unit=/etc/systemd/system/hesco-docs.service
if ! cmp -s deploy/hesco-docs.service "$unit"; then
  [ -f "$unit" ] && cp "$unit" /root/hesco-docs.service.before-update
  cp deploy/hesco-docs.service "$unit"
  systemctl daemon-reload
fi
systemctl restart hesco-docs
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if curl -fs -o /dev/null http://127.0.0.1:8502/; then
    echo "Running: $(sudo -u hesco git log --oneline -1)"
    exit 0
  fi
  sleep 1
done
echo "The program did not start. Last messages:"
journalctl -u hesco-docs -n 30 --no-pager
exit 1
