#!/usr/bin/env bash
# Run on the VPS as root after `git push` from your laptop:
#   ssh root@<VPS-IP> /opt/hesco-docs/deploy/update.sh
set -euo pipefail
cd /opt/hesco-docs
sudo -u hesco git pull --ff-only
sudo -u hesco .venv/bin/pip install -q -r requirements.txt
systemctl restart hesco-docs
sleep 4
systemctl is-active hesco-docs
sudo -u hesco git log --oneline -1
