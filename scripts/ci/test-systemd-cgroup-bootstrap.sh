#!/usr/bin/env bash
set -euo pipefail

if [[ "$(ps -p 1 -o comm= | tr -d '[:space:]')" != "systemd" ]]; then
    echo "FAIL: systemd is not PID 1; delegated service integration cannot be proven"
    exit 1
fi

helper="${GITHUB_WORKSPACE:-$(pwd)}/src/zen/sandbox/cgroup_supervisor.py"
if [[ ! -f "$helper" ]]; then
    echo "FAIL: cgroup supervisor helper is missing"
    exit 1
fi

unit="zen-cgroup-bootstrap-${GITHUB_RUN_ID:-manual}-${GITHUB_RUN_ATTEMPT:-1}-$$"
service="${unit}.service"
root="/sys/fs/cgroup/system.slice/${service}"
agent_argv='["/usr/bin/sleep","infinity"]'

cleanup() {
    sudo systemctl stop "$service" >/dev/null 2>&1 || true
}
trap cleanup EXIT

sudo systemd-run \
    --quiet \
    --no-block \
    --unit="$unit" \
    --slice=system.slice \
    --property="Type=exec" \
    --property="Delegate=cpu memory pids" \
    --property="NoNewPrivileges=yes" \
    --property="PrivateTmp=yes" \
    --property="ProtectControlGroups=no" \
    --property="KillMode=control-group" \
    --property="Restart=no" \
    --property="UMask=0077" \
    --setenv="ZEN_SANDBOX_AGENT_ARGV_JSON=${agent_argv}" \
    /usr/bin/python3 -I -S "$helper" \
    --root="$root" \
    --command-json-env=ZEN_SANDBOX_AGENT_ARGV_JSON

active=false
for _ in $(seq 1 100); do
    if sudo systemctl is-active --quiet "$service"; then
        active=true
        break
    fi
    if sudo systemctl is-failed --quiet "$service"; then
        sudo systemctl status "$service" --no-pager || true
        echo "FAIL: delegated cgroup bootstrap service failed"
        exit 1
    fi
    sleep 0.1
done
if [[ "$active" != true ]]; then
    sudo systemctl status "$service" --no-pager || true
    echo "FAIL: delegated cgroup bootstrap service did not become active"
    exit 1
fi

control_group="$(sudo systemctl show -p ControlGroup --value "$service")"
if [[ "$control_group" != "/system.slice/${service}" ]]; then
    echo "FAIL: unexpected service cgroup path: ${control_group}"
    exit 1
fi
main_pid="$(sudo systemctl show -p MainPID --value "$service")"
if [[ ! "$main_pid" =~ ^[1-9][0-9]*$ ]]; then
    echo "FAIL: systemd did not report a valid agent PID"
    exit 1
fi

for controller in cpu memory pids; do
    if ! sudo grep -qw "$controller" "$root/cgroup.subtree_control"; then
        echo "FAIL: delegated controller not enabled: $controller"
        exit 1
    fi
done
if [[ -n "$(sudo cat "$root/cgroup.procs")" ]]; then
    echo "FAIL: service parent still contains a direct process"
    exit 1
fi
if ! sudo grep -qx "$main_pid" "$root/supervisor/cgroup.procs"; then
    echo "FAIL: agent PID is not in the supervisor subgroup"
    exit 1
fi

echo "PASS: systemd delegated cgroup bootstrap"
echo "OBSERVED service_cgroup=$control_group"
echo "OBSERVED supervisor_pid=$main_pid"
echo "OBSERVED service_parent_direct_pids=0"
echo "OBSERVED child_controllers=cpu,memory,pids"

sudo systemctl stop "$service"
for _ in $(seq 1 100); do
    if [[ ! -e "$root" ]]; then
        echo "PASS: systemd removed the service cgroup after stop"
        exit 0
    fi
    sleep 0.1
done

echo "FAIL: service cgroup remains after stop; inspect host state"
exit 1
