#!/usr/bin/env bash
# OpenDroboProject — Linux External Caddy Read-Only Recovery & Stage 4A Mount Launcher
set -euo pipefail

CALLER_PWD="${PWD}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"

PYTHON_BIN="${PYTHON_BIN:-python3}"
NBD_HOST="127.0.0.1"
NBD_PORT="${NBD_PORT:-10809}"
NBD_DEV="${NBD_DEV:-}"
MNT_DIR="${MNT_DIR:-/mnt/opendrobo}"
NBD_SYSFS_DIR="${NBD_SYSFS_DIR:-/sys/block}"
NBD_MOUNTS_FILE="${NBD_MOUNTS_FILE:-/proc/mounts}"
NBD_READY_TIMEOUT="${NBD_READY_TIMEOUT:-15}"
NBD_PART_WAIT_ATTEMPTS="${NBD_PART_WAIT_ATTEMPTS:-5}"
OPENDROBO_ALLOW_NONROOT="${OPENDROBO_ALLOW_NONROOT:-0}"

usage() {
    cat <<EOF
Usage: sudo bash $0 [--folder <DIR> | --live-disks]

OpenDroboProject — Strictly Read-Only Linux Stage 4A NBD Recovery Launcher.

Options:
  --folder <DIR>  Mount cloned .img/.dd/.raw/.bin files from DIR via read-only NBD
  --live-disks    Mount plugged-in live Drobo caddy drives via read-only NBD
  -h, --help      Show this help message and exit

Environment overrides:
  NBD_DEV (default: auto free /dev/nbd0..15), NBD_PORT (10809), MNT_DIR (/mnt/opendrobo),
  NBD_READY_TIMEOUT (15), PYTHON_BIN (python3)
EOF
}

resolve_path() {
    local p="$1"
    [[ "${p}" != /* ]] && p="${CALLER_PWD}/${p}"
    while [[ "${p}" == */./* ]]; do p="${p/\/.\//\/}"; done
    while [[ "${p}" == *//* ]]; do p="${p//\/\//\/}"; done
    p="${p%/.}"
    [[ "${p}" != "/" ]] && p="${p%/}"
    [[ -z "${p}" ]] && p="/"
    printf '%s' "${p}"
}

strip_quotes() {
    local v="$1"
    v="${v#"${v%%[![:space:]]*}"}"
    v="${v%"${v##*[![:space:]]}"}"
    if (( ${#v} >= 2 )); then
        local first="${v:0:1}" last="${v:${#v}-1:1}"
        if [[ ( "${first}" == "'" && "${last}" == "'" ) || ( "${first}" == '"' && "${last}" == '"' ) ]]; then
            v="${v:1:${#v}-2}"
        fi
    fi
    printf '%s' "${v}"
}

run_py() {
    (
        cd "${REPO_ROOT}" &&
            PYTHONPATH="${REPO_ROOT}${PYTHONPATH:+:${PYTHONPATH}}" "${PYTHON_BIN}" -m beyondraid.recovery "$@"
    )
}

CLI_MODE=""
CLI_FOLDER=""
while (( $# > 0 )); do
    case "$1" in
        --folder)
            (( $# >= 2 )) && [[ -n "$2" ]] || { echo "[ERROR] --folder requires a directory path." >&2; exit 2; }
            [[ -z "${CLI_MODE}" ]] || { echo "[ERROR] Cannot combine --folder with --live-disks." >&2; exit 2; }
            CLI_MODE="folder"
            CLI_FOLDER="$(resolve_path "$2")"
            shift 2
            ;;
        --live-disks)
            [[ -z "${CLI_MODE}" ]] || { echo "[ERROR] Cannot combine --live-disks with --folder." >&2; exit 2; }
            CLI_MODE="live"
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "[ERROR] Unknown option: $1 (see --help)" >&2
            exit 2
            ;;
    esac
done

MNT_DIR="$(resolve_path "${MNT_DIR}")"
if [[ "${PYTHON_BIN}" == */* ]]; then
    PYTHON_BIN="$(resolve_path "${PYTHON_BIN}")"
fi

command -v "${PYTHON_BIN}" >/dev/null 2>&1 || { echo "[ERROR] ${PYTHON_BIN} (3.10+) not found in PATH." >&2; exit 1; }
[[ "${NBD_PORT}" =~ ^[0-9]+$ ]] && (( 10#${NBD_PORT} >= 1 && 10#${NBD_PORT} <= 65535 )) || { echo "[ERROR] Invalid NBD_PORT '${NBD_PORT}'." >&2; exit 2; }
[[ "${NBD_READY_TIMEOUT}" =~ ^[0-9]+$ ]] && (( 10#${NBD_READY_TIMEOUT} >= 1 )) || { echo "[ERROR] Invalid NBD_READY_TIMEOUT '${NBD_READY_TIMEOUT}'." >&2; exit 2; }
[[ "${NBD_PART_WAIT_ATTEMPTS}" =~ ^[0-9]+$ ]] && (( 10#${NBD_PART_WAIT_ATTEMPTS} >= 1 )) || { echo "[ERROR] Invalid NBD_PART_WAIT_ATTEMPTS '${NBD_PART_WAIT_ATTEMPTS}'." >&2; exit 2; }
NBD_PORT=$((10#${NBD_PORT}))
NBD_READY_TIMEOUT=$((10#${NBD_READY_TIMEOUT}))
NBD_PART_WAIT_ATTEMPTS=$((10#${NBD_PART_WAIT_ATTEMPTS}))
if [[ -n "${NBD_DEV}" && ! "${NBD_DEV}" =~ ^/dev/nbd[0-9]+$ ]]; then
    echo "[ERROR] Invalid NBD_DEV '${NBD_DEV}' (expected /dev/nbdN, e.g. /dev/nbd0)." >&2
    exit 2
fi

# Session state for idempotent cleanup (only resources acquired by THIS session)
SRV_PID=""
SRV_LOG=""
ACTIVE_NBD_DEV=""
ACTIVE_MNT_DIR=""
ACTIVE_PART_DEV=""
NBD_ATTACHED=0
CLEANUP_IN_PROGRESS=0
DEFER_SIGNAL=0
PENDING_SIGNAL_RC=0

on_signal() {
    local sig_rc="$1"
    if [[ "${DEFER_SIGNAL}" -eq 1 ]]; then
        PENDING_SIGNAL_RC="${sig_rc}"
        return 0
    fi
    exit "${sig_rc}"
}

mount_sources_for() {
    local target="$1"
    if [[ "${NBD_MOUNTS_FILE}" == "/proc/mounts" ]] && command -v findmnt >/dev/null 2>&1; then
        local out="" rc=0
        out="$(findmnt --nofsroot -rn -o SOURCE --mountpoint "${target}" 2>/dev/null)" || rc=$?
        if (( rc == 0 )); then
            printf '%s\n' "${out}"
            return 0
        elif (( rc == 1 )); then
            # Distinguish "not mounted" from mount-table read failure (findmnt returns 1 for both)
            findmnt --nofsroot -rn -o TARGET --target / >/dev/null 2>&1 || return 2
            return 0
        fi
        return "${rc}"
    fi
    [[ -r "${NBD_MOUNTS_FILE}" ]] || return 2
    awk -v m="${target}" '$2 == m { src = $1; sub(/\[.*$/, "", src); print src }' "${NBD_MOUNTS_FILE}"
}

nbd_has_any_mount() {
    local dev="$1"
    if [[ "${NBD_MOUNTS_FILE}" == "/proc/mounts" ]] && command -v findmnt >/dev/null 2>&1; then
        local out="" rc=0
        out="$(findmnt --nofsroot -rn -o SOURCE 2>/dev/null)" || rc=$?
        if (( rc != 0 )); then
            return 2
        fi
        awk -v d="${dev}" '{ src = $1; sub(/\[.*$/, "", src); if (src == d || src ~ ("^" d "p[0-9]+$")) found = 1 } END { exit (found ? 0 : 1) }' <<< "${out}"
        return $?
    fi
    [[ -r "${NBD_MOUNTS_FILE}" ]] || return 2
    awk -v d="${dev}" '{ src = $1; sub(/\[.*$/, "", src); if (src == d || src ~ ("^" d "p[0-9]+$")) found = 1 } END { exit (found ? 0 : 1) }' "${NBD_MOUNTS_FILE}"
}

source_listed_at() {
    local needle="$1" list="$2" line=""
    while IFS= read -r line; do
        if [[ "${line}" == "${needle}" ]]; then
            return 0
        fi
    done <<< "${list}"
    return 1
}

is_mounted() {
    local target="$1"
    if [[ "${NBD_MOUNTS_FILE}" == "/proc/mounts" ]] && command -v mountpoint >/dev/null 2>&1; then
        mountpoint -q "${target}" 2>/dev/null
        return $?
    fi
    local srcs=""
    srcs="$(mount_sources_for "${target}")" || return 0
    [[ -n "${srcs}" ]]
}

tcp_port_ready() {
    (exec 3<>"/dev/tcp/$1/$2") 2>/dev/null
}

nbd_dev_is_busy() {
    local sysfs_dev="${NBD_SYSFS_DIR}/$1" val=""
    if [[ -f "${sysfs_dev}/pid" ]]; then
        val="$(tr -d '[:space:]' < "${sysfs_dev}/pid" 2>/dev/null || true)"
        [[ -n "${val}" ]] && return 0
    fi
    if [[ -f "${sysfs_dev}/size" ]]; then
        val="$(tr -d '[:space:]' < "${sysfs_dev}/size" 2>/dev/null || true)"
        [[ "${val}" =~ ^[0-9]+$ ]] && (( val > 0 )) && return 0
    fi
    return 1
}

select_free_nbd_device() {
    if [[ -n "${NBD_DEV}" ]]; then
        local req_name
        req_name="$(basename "${NBD_DEV}")"
        if nbd_dev_is_busy "${req_name}"; then
            echo "[ERROR] Requested NBD device ${NBD_DEV} is already in use." >&2
            return 1
        fi
        printf '%s\n' "${NBD_DEV}"
        return 0
    fi

    local i dev_name dev_path
    for ((i = 0; i < 16; i++)); do
        dev_name="nbd${i}"
        dev_path="/dev/${dev_name}"
        if [[ "${NBD_SYSFS_DIR}" == "/sys/block" && ! -b "${dev_path}" && ! -d "${NBD_SYSFS_DIR}/${dev_name}" ]]; then
            continue
        fi
        if ! nbd_dev_is_busy "${dev_name}"; then
            printf '%s\n' "${dev_path}"
            return 0
        fi
    done
    echo "[ERROR] No free /dev/nbd0..15 device found (detach one with 'sudo nbd-client -d /dev/nbdX' or set NBD_DEV)." >&2
    return 1
}

stop_nbd_server() {
    local pid="$1" i
    [[ -z "${pid}" ]] && return 0
    if kill -0 "${pid}" 2>/dev/null; then
        kill -TERM "${pid}" 2>/dev/null || true
        for ((i = 0; i < 20; i++)); do
            kill -0 "${pid}" 2>/dev/null || break
            sleep 0.1
        done
        kill -0 "${pid}" 2>/dev/null && kill -KILL "${pid}" 2>/dev/null || true
    fi
    wait "${pid}" 2>/dev/null || true
}

nbd_has_sysfs_holders() {
    local dev_name="$1"
    local d=""
    for d in "${NBD_SYSFS_DIR}/${dev_name}/holders" "${NBD_SYSFS_DIR}/${dev_name}/${dev_name}p"*/holders; do
        if [[ -d "${d}" ]] && [[ -n "$(ls -A "${d}" 2>/dev/null || true)" ]]; then
            return 0
        fi
    done
    return 1
}

cleanup_keep_alive() {
    local reason="$1" nbd_dev="$2" mnt_dir="$3" srv_pid="$4"
    echo "[ERROR] ${reason}" >&2
    echo "        Keeping ${nbd_dev} and NBD server (PID ${srv_pid}) alive to avoid a dead backing device." >&2
    echo "        Close open shells/file managers, verify and unmount ALL remaining mounts backed by '${nbd_dev}', then detach:" >&2
    echo "          findmnt --nofsroot -rn -o SOURCE,TARGET | awk -v d='${nbd_dev}' '\$1 == d || \$1 ~ (\"^\" d \"p[0-9]+\$\")'" >&2
    echo "          sudo umount <MOUNTPOINT>   # e.g. '${mnt_dir}' and every other mount shown above" >&2
    echo "          sudo nbd-client -d '${nbd_dev}'" >&2
    [[ -n "${srv_pid}" ]] && echo "          sudo kill ${srv_pid}" >&2
    [[ -n "${SRV_LOG}" ]] && rm -f "${SRV_LOG}" 2>/dev/null || true
    SRV_PID="" SRV_LOG="" ACTIVE_NBD_DEV="" ACTIVE_MNT_DIR="" ACTIVE_PART_DEV="" NBD_ATTACHED=0
    CLEANUP_IN_PROGRESS=0
    return 1
}

cleanup_nbd() {
    [[ "${CLEANUP_IN_PROGRESS}" -eq 1 ]] && return 0
    if [[ -z "${SRV_PID}" && "${NBD_ATTACHED}" -eq 0 && -z "${ACTIVE_PART_DEV}" ]]; then
        [[ -n "${SRV_LOG}" ]] && rm -f "${SRV_LOG}" 2>/dev/null || true
        SRV_LOG=""
        return 0
    fi

    CLEANUP_IN_PROGRESS=1
    trap '' INT TERM

    local srv_pid="${SRV_PID}" srv_log="${SRV_LOG}" nbd_dev="${ACTIVE_NBD_DEV}"
    local mnt_dir="${ACTIVE_MNT_DIR}" part_dev="${ACTIVE_PART_DEV}"
    local attached="${NBD_ATTACHED}"

    echo
    echo "[+] Cleaning up read-only NBD session..."

    if [[ -n "${part_dev}" && -n "${mnt_dir}" ]]; then
        local cur_out="" line="" has_ours=0
        local -a cur_sources=()
        if ! cur_out="$(mount_sources_for "${mnt_dir}")"; then
            cleanup_keep_alive "Failed to verify mount state at ${mnt_dir}." "${nbd_dev}" "${mnt_dir}" "${srv_pid}"
            return 1
        fi
        while IFS= read -r line; do
            [[ -z "${line}" ]] && continue
            cur_sources+=("${line}")
            if [[ "${line}" == "${part_dev}" ]]; then
                has_ours=1
            fi
        done <<< "${cur_out}"

        if (( ${#cur_sources[@]} == 1 )) && [[ "${cur_sources[0]}" == "${part_dev}" ]]; then
            echo "[+] Unmounting ${mnt_dir}..."
            if ! umount "${mnt_dir}"; then
                cleanup_keep_alive "Failed to unmount ${mnt_dir} (busy?)." "${nbd_dev}" "${mnt_dir}" "${srv_pid}"
                return 1
            fi
            local post_out=""
            if ! post_out="$(mount_sources_for "${mnt_dir}")"; then
                cleanup_keep_alive "Failed to confirm ${mnt_dir} unmounted." "${nbd_dev}" "${mnt_dir}" "${srv_pid}"
                return 1
            fi
            if source_listed_at "${part_dev}" "${post_out}"; then
                cleanup_keep_alive "${part_dev} is still mounted at ${mnt_dir} after umount." "${nbd_dev}" "${mnt_dir}" "${srv_pid}"
                return 1
            fi
        elif (( has_ours == 1 )); then
            cleanup_keep_alive "${part_dev} is still mounted at ${mnt_dir} beneath another mount; refusing to detach ${nbd_dev}." "${nbd_dev}" "${mnt_dir}" "${srv_pid}"
            return 1
        elif (( ${#cur_sources[@]} > 0 )); then
            echo "[WARN] ${mnt_dir} is mounted from another source; checking whether ${part_dev} is still mounted elsewhere." >&2
        fi
    fi

    # Always verify no mount or dm/md/loop holder anywhere still backs ${nbd_dev} before detaching.
    if [[ "${attached}" -eq 1 && -n "${nbd_dev}" ]]; then
        local dev_rc=0
        nbd_has_any_mount "${nbd_dev}" || dev_rc=$?
        if (( dev_rc == 0 )); then
            cleanup_keep_alive "${nbd_dev} (or a partition on it) is still mounted; refusing to detach ${nbd_dev}." "${nbd_dev}" "${mnt_dir}" "${srv_pid}"
            return 1
        elif (( dev_rc != 1 )); then
            cleanup_keep_alive "Could not verify mount state for ${nbd_dev}; refusing to detach ${nbd_dev}." "${nbd_dev}" "${mnt_dir}" "${srv_pid}"
            return 1
        fi
        if nbd_has_sysfs_holders "$(basename "${nbd_dev}")"; then
            cleanup_keep_alive "${nbd_dev} (or a partition on it) still has active kernel holders (dm/LVM/md/loop); refusing to detach ${nbd_dev}." "${nbd_dev}" "${mnt_dir}" "${srv_pid}"
            return 1
        fi
    fi

    SRV_PID="" SRV_LOG="" ACTIVE_NBD_DEV="" ACTIVE_MNT_DIR="" ACTIVE_PART_DEV="" NBD_ATTACHED=0

    if [[ "${attached}" -eq 1 && -n "${nbd_dev}" ]]; then
        echo "[+] Detaching ${nbd_dev}..."
        local detach_rc=0
        nbd-client -d "${nbd_dev}" || detach_rc=$?
        if (( detach_rc != 0 )); then
            echo "[ERROR] nbd-client -d ${nbd_dev} failed (exit code ${detach_rc}); detachment could not be confirmed." >&2
            echo "        Keeping NBD server (PID ${srv_pid}) alive to avoid a dead backing device." >&2
            echo "        Retry manually:" >&2
            echo "          sudo nbd-client -d '${nbd_dev}'" >&2
            [[ -n "${srv_pid}" ]] && echo "          sudo kill ${srv_pid}" >&2
            [[ -n "${srv_log}" ]] && rm -f "${srv_log}" 2>/dev/null || true
            CLEANUP_IN_PROGRESS=0
            return 1
        fi
    fi
    [[ -n "${srv_pid}" ]] && stop_nbd_server "${srv_pid}"
    [[ -n "${srv_log}" ]] && rm -f "${srv_log}" 2>/dev/null || true

    CLEANUP_IN_PROGRESS=0
    return 0
}

wait_for_nbd_server() {
    local host="$1" port="$2" pid="$3" timeout_sec="$4" srv_log="$5"
    local deadline=$((SECONDS + timeout_sec))
    local ready_marker="[NBD] Read-only NBD server listening on ${host}:${port} "

    while true; do
        if ! kill -0 "${pid}" 2>/dev/null; then
            local rc=0
            wait "${pid}" 2>/dev/null || rc=$?
            SRV_PID=""
            [[ -f "${srv_log}" ]] && cat "${srv_log}" >&2 || true
            echo "[ERROR] OpenDrobo NBD server exited prematurely (exit code ${rc}) before listening on ${host}:${port}." >&2
            return 1
        fi
        if grep -Fq "${ready_marker}" "${srv_log}" 2>/dev/null && tcp_port_ready "${host}" "${port}" && kill -0 "${pid}" 2>/dev/null; then
            cat "${srv_log}" 2>/dev/null || true
            return 0
        fi
        if (( SECONDS >= deadline )); then
            [[ -f "${srv_log}" ]] && cat "${srv_log}" >&2 || true
            echo "[ERROR] Timed out after ${timeout_sec}s waiting for NBD server on ${host}:${port}." >&2
            return 1
        fi
        sleep 0.1
    done
}

detect_largest_partition() {
    local nbd_dev="$1" attempt lsblk_out part_dev
    for ((attempt = 1; attempt <= NBD_PART_WAIT_ATTEMPTS; attempt++)); do
        if ! lsblk_out="$(lsblk -nrpo NAME,SIZE,TYPE -b "${nbd_dev}" 2>/dev/null)"; then
            echo "[WARN] lsblk failed to inspect ${nbd_dev}; skipping automatic partition detection." >&2
            return 0
        fi
        # Skip 16 MiB Windows MSR on 5D packs by selecting the largest partition
        part_dev="$(printf '%s\n' "${lsblk_out}" | awk '
            BEGIN { best_sz = -1; best_dev = "" }
            NF >= 2 {
                typ = (NF >= 3 ? $3 : "")
                if ((typ == "part" || (typ == "" && NR > 1)) && ($2 + 0) > best_sz) {
                    best_sz = $2 + 0; best_dev = $1
                }
            }
            END { if (best_dev != "") print best_dev }
        ')"
        if [[ -n "${part_dev}" ]]; then
            printf '%s\n' "${part_dev}"
            return 0
        fi
        (( attempt < NBD_PART_WAIT_ATTEMPTS )) && sleep 0.2
    done
    return 0
}

run_nbd_mount() {
    local source_mode="$1" source_folder="${2:-}"
    if [[ "${EUID}" -ne 0 && "${OPENDROBO_ALLOW_NONROOT}" != "1" ]]; then
        echo "[!] Read-only NBD mounting needs root (sudo) for modprobe nbd + nbd-client + mount -o ro." >&2
        return 1
    fi
    if ! command -v nbd-client >/dev/null 2>&1; then
        echo "[!] nbd-client not installed (sudo apt install nbd-client), or use Option 2 for WebDAV." >&2
        return 1
    fi

    local -a src_args=(--live-disks)
    if [[ "${source_mode}" == "folder" ]]; then
        if [[ -z "${source_folder}" || ! -d "${source_folder}" ]]; then
            echo "[ERROR] Image folder not found: ${source_folder}" >&2
            return 1
        fi
        src_args=(--folder "${source_folder}")
    fi

    if is_mounted "${MNT_DIR}"; then
        echo "[ERROR] Mount point '${MNT_DIR}' is already mounted; set MNT_DIR=/mnt/other and retry." >&2
        return 1
    fi
    if tcp_port_ready "${NBD_HOST}" "${NBD_PORT}"; then
        echo "[ERROR] TCP port ${NBD_HOST}:${NBD_PORT} is already in use; set NBD_PORT and retry." >&2
        return 1
    fi
    modprobe nbd max_part=16 || { echo "[ERROR] modprobe nbd max_part=16 failed." >&2; return 1; }
    [[ "${NBD_SYSFS_DIR}" == "/sys/block" ]] && command -v udevadm >/dev/null 2>&1 && udevadm settle --timeout=3 2>/dev/null || true

    local nbd_dev
    nbd_dev="$(select_free_nbd_device)" || return 1
    mkdir -p "${MNT_DIR}" || return 1

    SRV_PID="" SRV_LOG="" ACTIVE_NBD_DEV="${nbd_dev}" ACTIVE_MNT_DIR="${MNT_DIR}" ACTIVE_PART_DEV="" NBD_ATTACHED=0 CLEANUP_IN_PROGRESS=0
    DEFER_SIGNAL=0 PENDING_SIGNAL_RC=0
    SRV_LOG="$(mktemp "${TMPDIR:-/tmp}/opendrobo_nbd.XXXXXX")" || return 1
    trap cleanup_nbd EXIT
    trap 'on_signal 130' INT
    trap 'on_signal 143' TERM

    local rc=0
    echo "[+] Starting OpenDrobo Stage 4A Read-Only NBD server (${NBD_HOST}:${NBD_PORT} -> ${nbd_dev})..."
    # Isolate the backgrounded NBD server in its own session/process group (setsid, </dev/null,
    # >SRV_LOG 2>&1, ignoring INT/HUP) so terminal Ctrl+C, PTY hangup, or process-group SIGTERM
    # cannot kill the backing server before cleanup_nbd unmounts/detaches (or while keep-alive holds it).
    # Direct PID-based shutdown (`stop_nbd_server` -> kill -TERM "$SRV_PID") still stops it cleanly.
    DEFER_SIGNAL=1
    (
        trap '' INT HUP
        cd "${REPO_ROOT}" && {
            if command -v setsid >/dev/null 2>&1; then
                exec setsid env PYTHONUNBUFFERED=1 PYTHONPATH="${REPO_ROOT}${PYTHONPATH:+:${PYTHONPATH}}" "${PYTHON_BIN}" -m beyondraid.recovery \
                    mount "${src_args[@]}" --mode nbd --host "${NBD_HOST}" --nbd-port "${NBD_PORT}" </dev/null > "${SRV_LOG}" 2>&1
            else
                exec env PYTHONUNBUFFERED=1 PYTHONPATH="${REPO_ROOT}${PYTHONPATH:+:${PYTHONPATH}}" "${PYTHON_BIN}" -m beyondraid.recovery \
                    mount "${src_args[@]}" --mode nbd --host "${NBD_HOST}" --nbd-port "${NBD_PORT}" </dev/null > "${SRV_LOG}" 2>&1
            fi
        }
    ) &
    SRV_PID=$!
    DEFER_SIGNAL=0
    if (( PENDING_SIGNAL_RC != 0 )); then
        exit "${PENDING_SIGNAL_RC}"
    fi

    if ! wait_for_nbd_server "${NBD_HOST}" "${NBD_PORT}" "${SRV_PID}" "${NBD_READY_TIMEOUT}" "${SRV_LOG}"; then
        rc=1
    elif nbd_dev_is_busy "$(basename "${nbd_dev}")"; then
        echo "[ERROR] ${nbd_dev} became busy before attach; refusing to clobber another session." >&2
        rc=1
    else
        echo "[+] Attaching ${nbd_dev} strictly READ-ONLY to ${NBD_HOST}:${NBD_PORT} (export 'drobo')..."
        local attach_rc=0
        DEFER_SIGNAL=1
        (trap '' INT TERM; exec nbd-client "${NBD_HOST}" "${NBD_PORT}" "${nbd_dev}" -r -N drobo) || attach_rc=$?
        if (( attach_rc == 0 )); then
            NBD_ATTACHED=1
        fi
        DEFER_SIGNAL=0
        if (( PENDING_SIGNAL_RC != 0 )); then
            exit "${PENDING_SIGNAL_RC}"
        fi

        if (( attach_rc == 0 )); then
            partprobe "${nbd_dev}" 2>/dev/null || true
            [[ "${NBD_SYSFS_DIR}" == "/sys/block" ]] && command -v udevadm >/dev/null 2>&1 && udevadm settle --timeout=3 2>/dev/null || true

            local part_dev=""
            part_dev="$(detect_largest_partition "${nbd_dev}")"
            if [[ -n "${part_dev}" ]]; then
                if is_mounted "${MNT_DIR}"; then
                    echo "[ERROR] Mount point '${MNT_DIR}' became mounted externally; refusing to mount over it." >&2
                    rc=1
                else
                    echo "[+] Mounting ${part_dev} strictly READ-ONLY at ${MNT_DIR}..."
                    local err1="" err2="" mopts="" post_mnt=""
                    DEFER_SIGNAL=1
                    if err1="$(trap '' INT TERM; mount -o ro,noload "${part_dev}" "${MNT_DIR}" 2>&1)"; then
                        mopts="ro,noload"
                    elif (( PENDING_SIGNAL_RC == 0 )) && err2="$(trap '' INT TERM; mount -o ro "${part_dev}" "${MNT_DIR}" 2>&1)"; then
                        mopts="ro"
                    fi
                    if [[ -n "${mopts}" ]]; then
                        ACTIVE_PART_DEV="${part_dev}"
                    elif post_mnt="$(mount_sources_for "${MNT_DIR}")" && source_listed_at "${part_dev}" "${post_mnt}"; then
                        ACTIVE_PART_DEV="${part_dev}"
                    fi
                    DEFER_SIGNAL=0
                    if (( PENDING_SIGNAL_RC != 0 )); then
                        exit "${PENDING_SIGNAL_RC}"
                    fi

                    if [[ -n "${mopts}" ]]; then
                        echo "[OK] Mounted strictly read-only (${mopts}) at: ${MNT_DIR} (${part_dev})"
                        echo "     Copy your files out now. Press ENTER (or Ctrl+C) to unmount cleanly."
                        read -r _ || true
                    else
                        echo "[!] Auto-mount failed for ${part_dev}:"
                        [[ -n "${err1}" ]] && echo "    mount -o ro,noload : ${err1}"
                        [[ -n "${err2}" ]] && echo "    mount -o ro        : ${err2}"
                        echo "    Block device is STILL live & strictly read-only at ${part_dev}! Press ENTER (or Ctrl+C) to detach."
                        read -r _ || true
                    fi
                fi
            else
                echo "[!] No partitions detected automatically. Raw LUN is live & read-only at ${nbd_dev}. Press ENTER to detach."
                read -r _ || true
            fi
        else
            echo "[ERROR] nbd-client failed to attach ${nbd_dev}." >&2
            rc=1
        fi
    fi

    cleanup_nbd || rc=1
    trap - EXIT INT TERM
    return "${rc}"
}

if [[ "${CLI_MODE}" == "folder" ]]; then
    run_nbd_mount "folder" "${CLI_FOLDER}"
    exit $?
elif [[ "${CLI_MODE}" == "live" ]]; then
    run_nbd_mount "live"
    exit $?
fi

echo "==========================================================================="
echo "  OpenDroboProject — Strictly Read-Only External Caddy Recovery (Linux)"
echo "==========================================================================="
if [[ "${EUID}" -ne 0 && "${OPENDROBO_ALLOW_NONROOT}" != "1" ]]; then
    echo "  TIP: Run with sudo (sudo bash $0) to access live /dev/sd* caddy drives"
    echo "       and mount read-only /dev/nbdX block devices!"
fi
echo "==========================================================================="
echo

while true; do
    echo "Choose a read-only recovery action:"
    echo "  [1] Stage 4A: Mount Plugged-In Caddy via Read-Only NBD (auto /dev/nbdX -> ${MNT_DIR})"
    echo "  [2] Stage 4A: Start Read-Only Virtual Drive Server (NBD :${NBD_PORT} + WebDAV :8089)"
    echo "  [3] Launch Desktop Recovery GUI (browse & copy files visually, ext4 & NTFS)"
    echo "  [4] Scan / Re-Scan Plugged-In Drives"
    echo "  [5] Stage 4A: Mount .img Dump Folder via Read-Only NBD (Offline safe workflow)"
    echo "  [0] Exit"
    read -r -p "Select option [1]: " CHOICE || { echo; exit 0; }
    CHOICE="${CHOICE:-1}"

    case "${CHOICE}" in
        1)
            run_nbd_mount "live" || true
            ;;
        2)
            run_py mount --live-disks --nbd-port "${NBD_PORT}" || true
            ;;
        3)
            run_py gui || true
            ;;
        4)
            run_py live-scan || true
            ;;
        5)
            read -r -p "Folder containing .img / .dd / .raw / .bin clones: " IMG_DIR || { echo; exit 0; }
            IMG_DIR="$(strip_quotes "${IMG_DIR}")"
            if [[ -z "${IMG_DIR}" ]]; then
                echo "[!] Cancelled: no folder entered."
            else
                run_nbd_mount "folder" "$(resolve_path "${IMG_DIR}")" || true
            fi
            ;;
        0)
            exit 0
            ;;
        *)
            echo "Invalid option."
            ;;
    esac
    echo
done
