#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_NAME="${1:-seika}"
APP_DIR="$(cd -- "${2:-$SCRIPT_DIR/../..}" && pwd -P)"
if [[ "$SERVICE_NAME" != seika || "${RUN_DIRECT_SYSTEMCTL_RESTART:-0}" != 0 ||
      "${RUN_CRASH_TEST:-0}" != 0 ]]; then
  echo "Only read-only checks of the seika user unit are supported." >&2
  exit 1
fi
SEIKA_BOOTSTRAP_DRY_RUN=1 bash "$SCRIPT_DIR/bootstrap_vm.sh" "$APP_DIR"
systemctl --user is-active --quiet seika.service
main_pid="$(systemctl --user show -p MainPID --value seika.service)"
[[ "$main_pid" =~ ^[1-9][0-9]*$ ]] || { echo "No active MainPID." >&2; exit 1; }
"$APP_DIR/.venv/bin/python" "$SCRIPT_DIR/check_instances.py" active "$main_pid"
[[ "$(systemctl --user show -p WorkingDirectory --value seika.service)" == "$APP_DIR" ]] ||
  { echo "Unit checkout mismatch." >&2; exit 1; }
echo "  OK: one user service process; not a Discord connectivity test."
echo "Checking optional GUI debug units"
GUI_DEBUG_UNITS=(seika-xvfb.service seika-openbox.service seika-vnc.service)
if systemctl --user cat seika-vnc.service >/dev/null 2>&1; then
  for unit in "${GUI_DEBUG_UNITS[@]}"; do
    enable_state="$(systemctl --user is-enabled "${unit}" 2>/dev/null || true)"
    if [[ "${enable_state}" != "static" ]]; then
      echo "GUI debug service must remain static: ${unit} (${enable_state:-unknown})" >&2
      exit 1
    fi

    restart_policy="$(systemctl --user show --property=Restart --value "${unit}")"
    runtime_limit="$(systemctl --user show --property=RuntimeMaxUSec --value "${unit}")"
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
      actual_value="$(systemctl --user show --property="${property_name}" --value "${unit}")"
      if [[ "${actual_value}" != "${expected_value}" ]]; then
        echo "GUI debug hardening mismatch: ${unit} ${property_name}=${actual_value}" >&2
        exit 1
      fi
    done
    capability_set="$(systemctl --user show --property=CapabilityBoundingSet --value "${unit}")"
    if [[ -n "${capability_set}" ]]; then
      echo "GUI debug service retains Linux capabilities: ${unit}" >&2
      exit 1
    fi
  done

  vnc_exec="$(systemctl --user show --property=ExecStart --value seika-vnc.service)"
  xvfb_exec="$(systemctl --user show --property=ExecStart --value seika-xvfb.service)"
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
  vnc_user="$(id -un)"
  if [[ -z "${vnc_password_file}" || -z "${vnc_port}" || -z "${vnc_user}" ]]; then
    echo "Could not inspect VNC credential, port, or service user." >&2
    exit 1
  fi
  if test -L "${vnc_password_file}" || ! test -f "${vnc_password_file}"; then
    echo "VNC credential must be a regular, non-symlink file." >&2
    exit 1
  fi
  credential_metadata="$(stat -c '%a %U' -- "${vnc_password_file}")"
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
        echo "VNC port ${vnc_port} is exposed beyond loopback." >&2
        exit 1
        ;;
    esac
  done <<<"${listener_addresses}"
  if systemctl --user is-active --quiet seika-vnc.service && [[ -z "${listener_addresses}" ]]; then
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
echo "  - Operator allowlist and enabled feeds (no automatic smoke messages)"
