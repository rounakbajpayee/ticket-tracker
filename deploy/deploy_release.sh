#!/usr/bin/env bash
set -euo pipefail

# Atomic release installer for a Linux host with systemd:
#   ./deploy_release.sh <git-sha> <tarball-path>
SHA="${1:?Provide commit SHA}"
ARCHIVE="${2:?Provide release tarball path}"
BASE="/opt/ticket-tracker"
TARGET="${BASE}/releases/${SHA}"

mkdir -p "${BASE}/releases"
rm -rf "${TARGET}"
mkdir -p "${TARGET}"
tar -xzf "${ARCHIVE}" -C "${TARGET}"

if [ ! -x "${BASE}/venv/bin/python" ]; then
  python3 -m venv "${BASE}/venv"
fi
"${BASE}/venv/bin/pip" install --disable-pip-version-check -q -e "${TARGET}"

ln -sfn "${TARGET}" "${BASE}/current"
sudo -n systemctl daemon-reload
sudo -n systemctl restart ticket-tracker.service
for _ in $(seq 1 10); do
  if curl -fsS --max-time 3 http://127.0.0.1:8765/api/health; then
    exit 0
  fi
  sleep 1
done
echo "Health check failed after 10s" >&2
sudo -n journalctl -u ticket-tracker.service -n 25 --no-pager >&2 || true
exit 1
