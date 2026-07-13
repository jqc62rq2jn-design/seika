#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_NAME="${1:-seika}"
APP_DIR="${2:-/home/ubuntu/seika}"
RUN_CRASH_TEST="${RUN_CRASH_TEST:-0}"
RUN_DIRECT_SYSTEMCTL_RESTART="${RUN_DIRECT_SYSTEMCTL_RESTART:-0}"

echo "[1/6] validate bootstrap trust configuration"
SEIKA_BOOTSTRAP_DRY_RUN=1 "${SCRIPT_DIR}/bootstrap_vm.sh" "${APP_DIR}" >/dev/null
echo "  OK: bootstrap trust configuration is complete"

if [[ "${RUN_DIRECT_SYSTEMCTL_RESTART}" == "1" ]]; then
  echo "[2/6] direct systemctl restart (unsafe-path validation)"
  sudo systemctl restart "${SERVICE_NAME}"
  sleep 5
else
  echo "[2/6] verify service is active"
  echo "  Note: standard operations should trigger '/seika restart' from Discord first."
fi
sudo systemctl is-active --quiet "${SERVICE_NAME}"
echo "  OK: ${SERVICE_NAME} is active"

echo "[3/6] show service status"
sudo systemctl status "${SERVICE_NAME}" --no-pager

echo "[4/6] check single seika.py process"
process_count="$(pgrep -fc "${APP_DIR}/seika.py" || true)"
if [[ "${process_count}" -ne 1 ]]; then
  echo "Unexpected seika.py process count: ${process_count}" >&2
  exit 1
fi
echo "  OK: seika.py process count = 1"

if [[ "${RUN_CRASH_TEST}" == "1" ]]; then
  echo "[5/6] crash recovery test"
  pkill -f "${APP_DIR}/seika.py" || true
  sleep 15
  sudo systemctl is-active --quiet "${SERVICE_NAME}"
  recovered_count="$(pgrep -fc "${APP_DIR}/seika.py" || true)"
  if [[ "${recovered_count}" -ne 1 ]]; then
    echo "Crash recovery failed; process count=${recovered_count}" >&2
    exit 1
  fi
  echo "  OK: recovered by systemd"
else
  echo "[5/6] crash recovery test skipped (set RUN_CRASH_TEST=1 to enable)"
fi

echo "[6/6] verify GUI debug services are closed by default"
GUI_DEBUG_UNITS=(seika-xvfb.service seika-openbox.service seika-vnc.service)
if systemctl cat seika-vnc.service >/dev/null 2>&1; then
  for unit in "${GUI_DEBUG_UNITS[@]}"; do
    enable_state="$(systemctl is-enabled "${unit}" 2>/dev/null || true)"
    if [[ "${enable_state}" != "static" ]]; then
      echo "GUI debug service must remain static: ${unit} (${enable_state:-unknown})" >&2
      exit 1
    fi

    restart_policy="$(systemctl show --property=Restart --value "${unit}")"
    runtime_limit="$(systemctl show --property=RuntimeMaxUSec --value "${unit}")"
    if [[ "${restart_policy}" != "no" || -z "${runtime_limit}" || "${runtime_limit}" == "infinity" ]]; then
      echo "GUI debug service is not short-lived: ${unit}" >&2
      exit 1
    fi

    for property_expectation in \
      "NoNewPrivileges=yes" \
      "PrivateDevices=yes" \
      "ProtectSystem=strict" \
      "ProtectHome=read-only"; do
      property_name="${property_expectation%%=*}"
      expected_value="${property_expectation#*=}"
      actual_value="$(systemctl show --property="${property_name}" --value "${unit}")"
      if [[ "${actual_value}" != "${expected_value}" ]]; then
        echo "GUI debug hardening mismatch: ${unit} ${property_name}=${actual_value}" >&2
        exit 1
      fi
    done
    capability_set="$(systemctl show --property=CapabilityBoundingSet --value "${unit}")"
    if [[ -n "${capability_set}" ]]; then
      echo "GUI debug service retains Linux capabilities: ${unit}" >&2
      exit 1
    fi
  done

  vnc_exec="$(systemctl show --property=ExecStart --value seika-vnc.service)"
  xvfb_exec="$(systemctl show --property=ExecStart --value seika-xvfb.service)"
  if grep -Eq -- '(^|[[:space:]])-nopw([[:space:]]|$)' <<<"${vnc_exec}" ||
    ! grep -Eq -- '(^|[[:space:]])-rfbauth([[:space:]]|$)' <<<"${vnc_exec}" ||
    ! grep -Eq -- '(^|[[:space:]])-localhost([[:space:]]|$)' <<<"${vnc_exec}"; then
    echo "VNC effective command is missing mandatory authentication or localhost binding." >&2
    exit 1
  fi
  if grep -Eq -- '(^|[[:space:]])-ac([[:space:]]|$)' <<<"${xvfb_exec}" ||
    ! grep -Eq -- '(^|[[:space:]])-auth([[:space:]]|$)' <<<"${xvfb_exec}"; then
    echo "Xvfb effective command is missing Xauthority access control." >&2
    exit 1
  fi

  vnc_password_file="$(sed -nE 's/.*-rfbauth[[:space:]]+([^ ;}]+).*/\1/p' <<<"${vnc_exec}")"
  vnc_port="$(sed -nE 's/.*-rfbport[[:space:]]+([0-9]+).*/\1/p' <<<"${vnc_exec}")"
  vnc_user="$(systemctl show --property=User --value seika-vnc.service)"
  if [[ -z "${vnc_password_file}" || -z "${vnc_port}" || -z "${vnc_user}" ]]; then
    echo "Could not inspect VNC credential, port, or service user." >&2
    exit 1
  fi
  if sudo test -L "${vnc_password_file}" || ! sudo test -f "${vnc_password_file}"; then
    echo "VNC credential must be a regular, non-symlink file." >&2
    exit 1
  fi
  credential_metadata="$(sudo stat -c '%a %U' -- "${vnc_password_file}")"
  if [[ "${credential_metadata}" != "600 ${vnc_user}" ]]; then
    echo "VNC credential must be mode 600 and owned by ${vnc_user}." >&2
    exit 1
  fi

  listener_addresses="$(ss -H -ltn "sport = :${vnc_port}" | awk '{print $4}')"
  while IFS= read -r listener_address; do
    [[ -z "${listener_address}" ]] && continue
    case "${listener_address}" in
      127.0.0.1:* | \[::1\]:*) ;;
      *)
        echo "VNC port ${vnc_port} is exposed beyond loopback: ${listener_address}" >&2
        exit 1
        ;;
    esac
  done <<<"${listener_addresses}"
  if systemctl is-active --quiet seika-vnc.service && [[ -z "${listener_addresses}" ]]; then
    echo "Active VNC service has no loopback listener on port ${vnc_port}." >&2
    exit 1
  fi
  echo "  OK: GUI debug services are authenticated, bounded, and disabled by default"
else
  echo "  SKIP: GUI debug services are not installed"
fi

echo "Acceptance checks passed."
echo "Manual checks:"
echo "  - Standard restart path uses '/seika restart' (Discord operator command)"
echo "  - Discord online status"
echo "  - x_feed notifications"
echo "  - Budget alert delivery"
