"""Strictly offline unit tests for the Linux Stage 4A NBD recovery launcher (`recover_linux.sh`).

All tests run against temporary mock shims in `PATH` and temporary sysfs/mounts directories.
No real block devices, kernel modules, `/dev/nbd*`, or `sudo` calls are ever touched.
"""

from __future__ import annotations

import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

try:
    import fcntl
    import pty
    import select
    import termios
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]
    pty = None  # type: ignore[assignment]
    select = None  # type: ignore[assignment]
    termios = None  # type: ignore[assignment]

REPO_ROOT = Path(__file__).resolve().parents[2]
LAUNCHER_PATH = REPO_ROOT / "beyondraid" / "recovery" / "launchers" / "recover_linux.sh"


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _pid_is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _write_exec(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8", newline="\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class _FakeLinuxHarness:
    """Isolated offline harness with mock shims for Linux NBD/mount tools."""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="opendrobo_linux_launcher_")
        self.root = Path(self._tmp.name).resolve()
        self.fake_bin = self.root / "bin"
        self.sysfs_dir = self.root / "sys_block"
        self.mnt_dir = self.root / "mnt_opendrobo"
        self.img_dir = self.root / "drobo_imgs"
        self.state_dir = self.root / "state"
        self.calls_log = self.state_dir / "calls.log"
        self.server_pid_file = self.state_dir / "server.pid"
        self.server_cwd_file = self.state_dir / "server.cwd"
        self.mounts_file = self.state_dir / "mounts"

        for d in (self.fake_bin, self.sysfs_dir, self.mnt_dir, self.img_dir, self.state_dir):
            d.mkdir(parents=True, exist_ok=True)
        (self.img_dir / "disk0.img").write_bytes(b"")
        self.mounts_file.write_text("", encoding="utf-8")
        self._install_shims()

    def close(self) -> None:
        pid = self.read_server_pid()
        if pid is not None and _pid_is_alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        self._tmp.cleanup()

    def __enter__(self) -> _FakeLinuxHarness:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _install_shims(self) -> None:
        calls = str(self.calls_log)
        mounts = str(self.mounts_file)
        pid_file = str(self.server_pid_file)
        cwd_file = str(self.server_cwd_file)
        sysfs = str(self.sysfs_dir)
        py_exe = sys.executable

        _write_exec(
            self.fake_bin / "modprobe",
            f"#!/usr/bin/env bash\nprintf 'modprobe %s\\n' \"$*\" >> {calls!r}\nexit 0\n",
        )
        _write_exec(
            self.fake_bin / "partprobe",
            f"#!/usr/bin/env bash\nprintf 'partprobe %s\\n' \"$*\" >> {calls!r}\nexit 0\n",
        )
        _write_exec(
            self.fake_bin / "nbd-client",
            f"""#!/usr/bin/env bash
printf 'nbd-client %s\\n' "$*" >> {calls!r}
if [[ "${{1:-}}" == "-d" ]]; then
    if [[ "${{FAKE_NBD_DETACH_FAIL:-0}}" == "1" ]]; then
        echo "nbd-client: simulated detach failure" >&2
        exit 1
    fi
    exit 0
fi
if [[ "${{FAKE_NBD_CLIENT_FAIL:-0}}" == "1" ]]; then
    echo "nbd-client: simulated attach failure" >&2
    exit 1
fi
exit 0
""",
        )
        _write_exec(
            self.fake_bin / "lsblk",
            f"""#!/usr/bin/env bash
printf 'lsblk %s\\n' "$*" >> {calls!r}
argc=$#
dev="${{!argc}}"
if [[ "${{FAKE_LSBLK_MODE:-msr_and_data}}" == "empty" ]]; then
    printf '%s 2199023255552 disk\\n' "${{dev}}"
elif [[ "${{FAKE_LSBLK_MODE:-msr_and_data}}" == "fail" ]]; then
    exit 1
else
    printf '%s 2199023255552 disk\\n' "${{dev}}"
    printf '%sp1 16777216 part\\n' "${{dev}}"
    printf '%sp2 2199005429760 part\\n' "${{dev}}"
fi
""",
        )
        _write_exec(
            self.fake_bin / "mount",
            f"""#!/usr/bin/env bash
printf 'mount %s\\n' "$*" >> {calls!r}
opts=""
argc=$#
prev=$((argc - 1))
src="${{!prev}}"
target="${{!argc}}"
for ((i=1; i<=$#; i++)); do
    if [[ "${{!i}}" == "-o" ]]; then
        j=$((i + 1)); opts="${{!j}}"
    fi
done
if [[ "${{FAKE_MOUNT_FAIL_ALL:-0}}" == "1" ]]; then
    if [[ -n "${{FAKE_FOREIGN_MOUNT_ON_FAIL:-}}" ]]; then
        printf '%s %s ext4 ro 0 0\\n' "${{FAKE_FOREIGN_MOUNT_ON_FAIL}}" "${{target}}" >> {mounts!r}
    fi
    echo "mount: simulated unsupported filesystem (opts=${{opts}})" >&2
    exit 32
fi
if [[ "${{FAKE_MOUNT_FAIL_NOLOAD:-0}}" == "1" && "${{opts}}" == *noload* ]]; then
    echo "mount: unrecognized mount option 'noload'" >&2
    exit 32
fi
printf '%s %s ext4 ro 0 0\\n' "${{src}}" "${{target}}" >> {mounts!r}
if [[ -n "${{FAKE_STACK_FOREIGN_MOUNT:-}}" ]]; then
    printf '%s %s ext4 ro 0 0\\n' "${{FAKE_STACK_FOREIGN_MOUNT}}" "${{target}}" >> {mounts!r}
fi
if [[ -n "${{FAKE_EXTRA_MOUNT_TARGET:-}}" ]]; then
    extra_src="${{FAKE_EXTRA_MOUNT_SOURCE:-${{src}}}}"
    printf '%s %s ext4 ro 0 0\\n' "${{extra_src}}" "${{FAKE_EXTRA_MOUNT_TARGET}}" >> {mounts!r}
fi
if [[ -n "${{FAKE_MOUNT_HOLD_DIR:-}}" ]]; then
    : > "${{FAKE_MOUNT_HOLD_DIR}}/entered"
    for _ in $(seq 1 100); do
        [[ -f "${{FAKE_MOUNT_HOLD_DIR}}/release" ]] && break
        sleep 0.02
    done
fi
exit 0
""",
        )
        _write_exec(
            self.fake_bin / "mountpoint",
            f"""#!/usr/bin/env bash
argc=$#
target="${{!argc}}"
awk -v m="${{target}}" '$2 == m {{ found = 1 }} END {{ exit (found ? 0 : 1) }}' {mounts!r}
""",
        )
        _write_exec(
            self.fake_bin / "findmnt",
            f"""#!/usr/bin/env bash
printf 'findmnt %s\\n' "$*" >> {calls!r}
if [[ "${{FAKE_FINDMNT_FAIL:-0}}" == "1" ]]; then
    exit 1
fi
nofsroot=0
mp=""
tgt=""
for ((i=1; i<=$#; i++)); do
    arg="${{!i}}"
    if [[ "${{arg}}" == "--nofsroot" ]]; then
        nofsroot=1
    elif [[ "${{arg}}" == "--mountpoint" ]]; then
        j=$((i + 1)); mp="${{!j}}"
    elif [[ "${{arg}}" == "--target" ]]; then
        j=$((i + 1)); tgt="${{!j}}"
    fi
done
if [[ "${{tgt}}" == "/" ]]; then
    printf '/\\n'
    exit 0
fi
if [[ -n "${{mp}}" ]]; then
    out="$(awk -v m="${{mp}}" -v strip="${{nofsroot}}" '$2 == m {{ s=$1; if (strip==1) sub(/\\[.*$/, "", s); print s }}' {mounts!r})"
    [[ -n "${{out}}" ]] || exit 1
    printf '%s\\n' "${{out}}"
    exit 0
fi
awk -v strip="${{nofsroot}}" '{{ s=$1; if (strip==1) sub(/\\[.*$/, "", s); print s }}' {mounts!r}
exit 0
""",
        )
        _write_exec(
            self.fake_bin / "umount",
            f"""#!/usr/bin/env bash
printf 'umount %s\\n' "$*" >> {calls!r}
if [[ "${{FAKE_UMOUNT_FAIL:-0}}" == "1" ]]; then
    echo "umount: target is busy" >&2
    exit 32
fi
argc=$#
target="${{!argc}}"
awk -v m="${{target}}" '$2 != m' {mounts!r} > {mounts!r}.tmp && mv {mounts!r}.tmp {mounts!r}
exit 0
""",
        )
        _write_exec(
            self.fake_bin / "fake-python3",
            f"""#!{py_exe}
import os, signal, socket, sys, time
from pathlib import Path

with open({calls!r}, "a", encoding="utf-8") as fh:
    fh.write("python3 " + " ".join(sys.argv[1:]) + "\\n")

if "live-scan" in sys.argv:
    print("[fake live-scan] 0 drives scanned")
    sys.exit(0)

if "mount" in sys.argv:
    Path({pid_file!r}).write_text(f"{{os.getpid()}}\\n", encoding="utf-8")
    Path({cwd_file!r}).write_text(f"{{os.getcwd()}}\\n", encoding="utf-8")
    mode = os.environ.get("FAKE_PY_MODE", "listen")
    if mode == "crash":
        sys.stderr.write("BeyondRaidError: simulated early server failure\\n")
        sys.exit(1)
    if mode == "foreign_race":
        # Wait while a foreign listener grabs the port; never print our ready marker, then exit 1!
        hold = os.environ.get("FAKE_PY_RACE_DIR", "")
        if hold:
            Path(hold, "started").write_text("1\\n", encoding="utf-8")
            for _ in range(100):
                if Path(hold, "bound").exists():
                    break
                time.sleep(0.02)
        time.sleep(0.25)
        sys.stderr.write("OSError: [Errno 98] Address already in use\\n")
        sys.exit(1)

    claim = os.environ.get("FAKE_CLAIM_NBD_ON_LISTEN", "")
    if claim:
        d = Path({sysfs!r}) / claim
        d.mkdir(parents=True, exist_ok=True)
        (d / "pid").write_text("99999\\n", encoding="utf-8")

    stop = False
    def _on_term(_sig, _frame):
        global stop
        stop = True
    signal.signal(signal.SIGTERM, _on_term)
    # Match real Python: preserve inherited SIG_IGN on SIGINT!
    if signal.getsignal(signal.SIGINT) != signal.SIG_IGN:
        signal.signal(signal.SIGINT, _on_term)

    port = int(sys.argv[sys.argv.index("--nbd-port") + 1]) if "--nbd-port" in sys.argv else 10809
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(8)
    srv.settimeout(0.1)
    print(f"[NBD] Read-only NBD server listening on 127.0.0.1:{{port}} (export='drobo', size=2,199,023,255,552 B)", flush=True)
    try:
        while not stop:
            try:
                conn, _ = srv.accept()
                conn.close()
            except socket.timeout:
                continue
            except OSError:
                break
    finally:
        srv.close()
    sys.exit(0)
""",
        )

    def run(
        self,
        args: list[str],
        *,
        stdin_text: str = "\n",
        port: int | None = None,
        extra_env: dict[str, str] | None = None,
        cwd: Path | None = None,
        allow_surviving_child: bool = False,
    ) -> tuple[subprocess.CompletedProcess[str], int]:
        chosen_port = port if port is not None else _free_tcp_port()
        env = dict(os.environ)
        env["PATH"] = f"{self.fake_bin}{os.pathsep}{env.get('PATH', '')}"
        env["PYTHON_BIN"] = str(self.fake_bin / "fake-python3")
        env["NBD_SYSFS_DIR"] = str(self.sysfs_dir)
        env["NBD_MOUNTS_FILE"] = str(self.mounts_file)
        env["MNT_DIR"] = str(self.mnt_dir)
        env["NBD_PORT"] = str(chosen_port)
        env["NBD_READY_TIMEOUT"] = "5"
        env["NBD_PART_WAIT_ATTEMPTS"] = "1"
        env["OPENDROBO_ALLOW_NONROOT"] = "1"
        env.pop("NBD_DEV", None)
        if extra_env:
            env.update(extra_env)
        if allow_surviving_child:
            out_file = self.state_dir / "stdout.txt"
            err_file = self.state_dir / "stderr.txt"
            with out_file.open("w+", encoding="utf-8") as fout, err_file.open("w+", encoding="utf-8") as ferr:
                res = subprocess.run(
                    ["bash", str(LAUNCHER_PATH), *args],
                    input=stdin_text,
                    text=True,
                    stdout=fout,
                    stderr=ferr,
                    env=env,
                    cwd=str(cwd) if cwd is not None else None,
                    timeout=15,
                )
            completed = subprocess.CompletedProcess(
                res.args,
                res.returncode,
                stdout=out_file.read_text(encoding="utf-8"),
                stderr=err_file.read_text(encoding="utf-8"),
            )
            return completed, chosen_port
        res = subprocess.run(
            ["bash", str(LAUNCHER_PATH), *args],
            input=stdin_text,
            text=True,
            capture_output=True,
            env=env,
            cwd=str(cwd) if cwd is not None else None,
            timeout=15,
        )
        return res, chosen_port

    def read_calls(self) -> list[str]:
        return self.calls_log.read_text(encoding="utf-8").splitlines() if self.calls_log.is_file() else []

    def read_server_pid(self) -> int | None:
        if not self.server_pid_file.is_file():
            return None
        raw = self.server_pid_file.read_text(encoding="utf-8").strip()
        return int(raw) if raw.isdigit() else None


class LinuxLauncherStaticTests(unittest.TestCase):
    """Cross-platform checks (run on Linux, macOS, and Windows)."""

    def test_launcher_exists_and_uses_strict_readonly_flags(self) -> None:
        self.assertTrue(LAUNCHER_PATH.is_file(), f"Missing {LAUNCHER_PATH}")
        text = LAUNCHER_PATH.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("#!/usr/bin/env bash\n"))
        self.assertIn("set -euo pipefail", text)
        self.assertIn("-r -N drobo", text)
        self.assertIn("mount -o ro,noload", text)
        self.assertIn("mount -o ro ", text)


@unittest.skipIf(
    not sys.platform.startswith("linux") or shutil.which("bash") is None,
    "recover_linux.sh runtime tests require Linux bash",
)
class LinuxLauncherOfflineTests(unittest.TestCase):
    def test_lf_line_endings_on_posix(self) -> None:
        self.assertNotIn(b"\r\n", LAUNCHER_PATH.read_bytes())

    def test_happy_path_relative_folder_and_mnt_dir_from_outside_repo(self) -> None:
        with _FakeLinuxHarness() as h:
            # Plant a shadow beyondraid package in caller's CWD; launcher MUST run Python from REPO_ROOT!
            shadow_pkg = h.root / "beyondraid" / "recovery"
            shadow_pkg.mkdir(parents=True, exist_ok=True)
            (shadow_pkg / "__main__.py").write_text("raise RuntimeError('shadow loaded!')\n", encoding="utf-8")

            res, port = h.run(
                ["--folder", "./drobo_imgs"],
                extra_env={"MNT_DIR": "./mnt_opendrobo"},
                cwd=h.root,
            )
            self.assertEqual(res.returncode, 0, f"stderr:\n{res.stderr}\nstdout:\n{res.stdout}")
            calls = h.read_calls()
            self.assertFalse(any("live-scan" in c for c in calls))
            self.assertIn(f"nbd-client 127.0.0.1 {port} /dev/nbd0 -r -N drobo", calls)
            self.assertIn(f"mount -o ro,noload /dev/nbd0p2 {h.mnt_dir}", calls)
            self.assertIn(f"umount {h.mnt_dir}", calls)
            self.assertIn("nbd-client -d /dev/nbd0", calls)
            self.assertLess(calls.index(f"umount {h.mnt_dir}"), calls.index("nbd-client -d /dev/nbd0"))
            py_call = next(c for c in calls if c.startswith("python3 "))
            self.assertIn(f"--folder {h.img_dir}", py_call)
            self.assertEqual(
                Path(h.server_cwd_file.read_text(encoding="utf-8").strip()).resolve(),
                REPO_ROOT.resolve(),
            )
            pid = h.read_server_pid()
            self.assertIsNotNone(pid)
            assert pid is not None
            self.assertFalse(_pid_is_alive(pid))

            # Relative PYTHON_BIN path from caller CWD MUST keep working after cd to REPO_ROOT!
            res_rel_py, _ = h.run(
                ["--folder", "./drobo_imgs"],
                extra_env={"MNT_DIR": "./mnt_opendrobo", "PYTHON_BIN": "./bin/fake-python3"},
                cwd=h.root,
            )
            self.assertEqual(res_rel_py.returncode, 0, f"stderr:\n{res_rel_py.stderr}\nstdout:\n{res_rel_py.stdout}")
            self.assertEqual(
                Path(h.server_cwd_file.read_text(encoding="utf-8").strip()).resolve(),
                REPO_ROOT.resolve(),
            )

            # Also verify real Python interpreter ignores the shadow package in caller CWD!
            res_real, _ = h.run(
                ["--folder", "./drobo_imgs"],
                extra_env={"MNT_DIR": "./mnt_opendrobo", "PYTHON_BIN": sys.executable},
                cwd=h.root,
            )
            self.assertNotIn("shadow loaded!", res_real.stderr + res_real.stdout)
            self.assertIn("exited prematurely", res_real.stderr)

    def test_stacked_foreign_mount_over_ours_skips_umount_and_keeps_nbd_alive(self) -> None:
        with _FakeLinuxHarness() as h:
            res, _ = h.run(
                ["--folder", str(h.img_dir)],
                extra_env={"FAKE_STACK_FOREIGN_MOUNT": "/dev/sdb1"},
                allow_surviving_child=True,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("beneath another mount", res.stderr)
            self.assertIn("Keeping /dev/nbd0 and NBD server", res.stderr)
            calls = h.read_calls()
            self.assertFalse(any(c.startswith("umount ") for c in calls))
            self.assertFalse(any("nbd-client -d" in c for c in calls))
            pid = h.read_server_pid()
            self.assertIsNotNone(pid)
            assert pid is not None
            self.assertTrue(_pid_is_alive(pid))

    def test_second_mount_elsewhere_keeps_nbd_alive_after_primary_umount(self) -> None:
        with _FakeLinuxHarness() as h:
            extra_mnt = h.root / "second_mount"
            res, _ = h.run(
                ["--folder", str(h.img_dir)],
                extra_env={"FAKE_EXTRA_MOUNT_TARGET": str(extra_mnt)},
                allow_surviving_child=True,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("is still mounted; refusing to detach /dev/nbd0", res.stderr)
            self.assertIn("unmount ALL remaining mounts backed by '/dev/nbd0'", res.stderr)
            self.assertIn("findmnt --nofsroot -rn -o SOURCE,TARGET | awk -v d='/dev/nbd0'", res.stderr)
            calls = h.read_calls()
            self.assertIn(f"umount {h.mnt_dir}", calls)
            self.assertFalse(any("nbd-client -d" in c for c in calls))
            pid = h.read_server_pid()
            self.assertIsNotNone(pid)
            assert pid is not None
            self.assertTrue(_pid_is_alive(pid))

    def test_production_findmnt_detects_whole_nbd_bind_mount_with_fsroot_and_read_failure(self) -> None:
        # 1. Subdirectory bind mount on whole /dev/nbd0 (emitted as `/dev/nbd0[/project]` without --nofsroot)
        #    exercising the production `NBD_MOUNTS_FILE=/proc/mounts` + `findmnt --nofsroot` path!
        with _FakeLinuxHarness() as h:
            bind_mnt = h.root / "bind_project"
            res, _ = h.run(
                ["--folder", str(h.img_dir)],
                extra_env={
                    "NBD_MOUNTS_FILE": "/proc/mounts",
                    "FAKE_EXTRA_MOUNT_SOURCE": "/dev/nbd0[/project]",
                    "FAKE_EXTRA_MOUNT_TARGET": str(bind_mnt),
                },
                allow_surviving_child=True,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("is still mounted; refusing to detach /dev/nbd0", res.stderr)
            calls = h.read_calls()
            self.assertTrue(any("findmnt --nofsroot" in c for c in calls), f"Expected --nofsroot: {calls}")
            self.assertFalse(any("nbd-client -d" in c for c in calls))
            pid = h.read_server_pid()
            self.assertIsNotNone(pid)
            assert pid is not None
            self.assertTrue(_pid_is_alive(pid))

        # 2. findmnt read failure (exit 1) during cleanup MUST keep NBD attached and server alive!
        with _FakeLinuxHarness() as h:
            res_fail, _ = h.run(
                ["--folder", str(h.img_dir)],
                extra_env={
                    "NBD_MOUNTS_FILE": "/proc/mounts",
                    "FAKE_FINDMNT_FAIL": "1",
                },
                allow_surviving_child=True,
            )
            self.assertNotEqual(res_fail.returncode, 0)
            self.assertIn("Keeping /dev/nbd0 and NBD server", res_fail.stderr)
            calls_fail = h.read_calls()
            self.assertFalse(any("nbd-client -d" in c for c in calls_fail))
            pid_fail = h.read_server_pid()
            self.assertIsNotNone(pid_fail)
            assert pid_fail is not None
            self.assertTrue(_pid_is_alive(pid_fail))

    def test_sigterm_and_group_sigint_during_mount_record_ownership_and_unmount_cleanly(self) -> None:
        for sig, expected_rc, send_group in (
            (signal.SIGTERM, 143, False),
            (signal.SIGINT, 130, True),
        ):
            with _FakeLinuxHarness() as h:
                hold_dir = h.state_dir / "mount_hold"
                hold_dir.mkdir()
                port = _free_tcp_port()
                env = dict(os.environ)
                env["PATH"] = f"{h.fake_bin}{os.pathsep}{env.get('PATH', '')}"
                env["PYTHON_BIN"] = str(h.fake_bin / "fake-python3")
                env["NBD_SYSFS_DIR"] = str(h.sysfs_dir)
                env["NBD_MOUNTS_FILE"] = str(h.mounts_file)
                env["MNT_DIR"] = str(h.mnt_dir)
                env["NBD_PORT"] = str(port)
                env["NBD_READY_TIMEOUT"] = "5"
                env["NBD_PART_WAIT_ATTEMPTS"] = "1"
                env["OPENDROBO_ALLOW_NONROOT"] = "1"
                env["FAKE_MOUNT_HOLD_DIR"] = str(hold_dir)
                env.pop("NBD_DEV", None)

                proc = subprocess.Popen(
                    ["bash", str(LAUNCHER_PATH), "--folder", str(h.img_dir)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    env=env,
                    start_new_session=send_group,
                )
                try:
                    deadline = time.monotonic() + 5.0
                    while not (hold_dir / "entered").exists() and time.monotonic() < deadline:
                        time.sleep(0.02)
                    self.assertTrue((hold_dir / "entered").exists(), "mount shim was not reached")
                    if send_group:
                        os.killpg(proc.pid, sig)
                    else:
                        os.kill(proc.pid, sig)
                    time.sleep(0.05)
                    (hold_dir / "release").write_text("go\n", encoding="utf-8")
                    stdout, stderr = proc.communicate(timeout=10)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=5)

                self.assertEqual(proc.returncode, expected_rc, f"stderr:\n{stderr}\nstdout:\n{stdout}")
                calls = h.read_calls()
                self.assertIn(f"mount -o ro,noload /dev/nbd0p2 {h.mnt_dir}", calls)
                self.assertIn(f"umount {h.mnt_dir}", calls)
                self.assertIn("nbd-client -d /dev/nbd0", calls)
                self.assertLess(calls.index(f"umount {h.mnt_dir}"), calls.index("nbd-client -d /dev/nbd0"))
                self.assertEqual(h.mounts_file.read_text(encoding="utf-8").strip(), "")
                pid = h.read_server_pid()
                self.assertIsNotNone(pid)
                assert pid is not None
                self.assertFalse(_pid_is_alive(pid))

    def test_busy_umount_keeps_nbd_attached_and_server_alive(self) -> None:
        with _FakeLinuxHarness() as h:
            res, _ = h.run(
                ["--folder", str(h.img_dir)],
                extra_env={"FAKE_UMOUNT_FAIL": "1"},
                allow_surviving_child=True,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Keeping /dev/nbd0 and NBD server", res.stderr)
            self.assertIn("sudo umount", res.stderr)
            calls = h.read_calls()
            self.assertIn(f"umount {h.mnt_dir}", calls)
            self.assertFalse(any("nbd-client -d" in c for c in calls))
            pid = h.read_server_pid()
            self.assertIsNotNone(pid)
            assert pid is not None
            self.assertTrue(_pid_is_alive(pid))

    def test_nbd_claimed_during_startup_aborts_without_detaching_foreign_session(self) -> None:
        with _FakeLinuxHarness() as h:
            res, _ = h.run(
                ["--folder", str(h.img_dir)],
                extra_env={"FAKE_CLAIM_NBD_ON_LISTEN": "nbd0"},
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("became busy before attach", res.stderr)
            calls = h.read_calls()
            self.assertFalse(any(c.startswith("nbd-client ") for c in calls))
            pid = h.read_server_pid()
            self.assertIsNotNone(pid)
            assert pid is not None
            self.assertFalse(_pid_is_alive(pid))

    def test_failed_mount_never_unmounts_foreign_mount_at_target(self) -> None:
        with _FakeLinuxHarness() as h:
            res, _ = h.run(
                ["--folder", str(h.img_dir)],
                extra_env={
                    "FAKE_MOUNT_FAIL_ALL": "1",
                    "FAKE_FOREIGN_MOUNT_ON_FAIL": "/dev/sdb1",
                },
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            calls = h.read_calls()
            self.assertFalse(any(c.startswith("umount ") for c in calls))
            self.assertIn("nbd-client -d /dev/nbd0", calls)

    def test_nbd_client_failure_stops_server_without_detaching(self) -> None:
        with _FakeLinuxHarness() as h:
            res, _ = h.run(["--folder", str(h.img_dir)], extra_env={"FAKE_NBD_CLIENT_FAIL": "1"})
            self.assertNotEqual(res.returncode, 0)
            calls = h.read_calls()
            self.assertFalse(any("nbd-client -d" in c for c in calls))
            pid = h.read_server_pid()
            self.assertIsNotNone(pid)
            assert pid is not None
            self.assertFalse(_pid_is_alive(pid))

    def test_early_server_crash_detected_immediately(self) -> None:
        with _FakeLinuxHarness() as h:
            t0 = time.monotonic()
            res, _ = h.run(
                ["--folder", str(h.img_dir)],
                extra_env={"FAKE_PY_MODE": "crash", "NBD_READY_TIMEOUT": "10"},
            )
            elapsed = time.monotonic() - t0
            self.assertNotEqual(res.returncode, 0)
            self.assertLess(elapsed, 3.0)
            self.assertIn("exited prematurely", res.stderr)

    def test_free_nbd_selection_skips_busy_nbd0_and_picks_nbd1(self) -> None:
        with _FakeLinuxHarness() as h:
            (h.sysfs_dir / "nbd0").mkdir(parents=True)
            (h.sysfs_dir / "nbd0" / "pid").write_text("4242\n", encoding="utf-8")
            res, port = h.run(["--folder", str(h.img_dir)])
            self.assertEqual(res.returncode, 0, res.stderr)
            calls = h.read_calls()
            self.assertIn(f"nbd-client 127.0.0.1 {port} /dev/nbd1 -r -N drobo", calls)
            self.assertIn("nbd-client -d /dev/nbd1", calls)

    def test_interactive_menu_option5_folder_never_calls_live_scan(self) -> None:
        with _FakeLinuxHarness() as h:
            res, _ = h.run([], stdin_text=f"5\n'{h.img_dir}'\n\n0\n")
            self.assertEqual(res.returncode, 0, f"stderr:\n{res.stderr}\nstdout:\n{res.stdout}")
            calls = h.read_calls()
            self.assertFalse(any("live-scan" in c for c in calls), f"Unexpected live-scan: {calls}")
            self.assertIn(f"mount -o ro,noload /dev/nbd0p2 {h.mnt_dir}", calls)

    def test_mount_fallback_ro_and_refuses_pre_mounted_target_and_unknown_flag(self) -> None:
        with _FakeLinuxHarness() as h:
            res, _ = h.run(["--folder", str(h.img_dir)], extra_env={"FAKE_MOUNT_FAIL_NOLOAD": "1"})
            self.assertEqual(res.returncode, 0, res.stderr)
            calls = h.read_calls()
            self.assertIn(f"mount -o ro /dev/nbd0p2 {h.mnt_dir}", calls)

            # Pre-mounted target is refused without touching mount/umount
            h.mounts_file.write_text(f"/dev/sda1 {h.mnt_dir} ext4 rw 0 0\n", encoding="utf-8")
            res2, _ = h.run(["--folder", str(h.img_dir)])
            self.assertNotEqual(res2.returncode, 0)
            self.assertIn("already mounted", res2.stderr)

            # Unrestricted passthrough / unknown flags are rejected
            res3, _ = h.run(["--folder", str(h.img_dir), "--", "--live-disks"])
            self.assertEqual(res3.returncode, 2)

            # Invalid NBD_DEV format is rejected cleanly
            res4, _ = h.run(["--folder", str(h.img_dir)], extra_env={"NBD_DEV": "/dev/nbd0p1"})
            self.assertEqual(res4.returncode, 2)
            self.assertIn("Invalid NBD_DEV", res4.stderr)

    def test_group_sigint_with_busy_umount_keeps_nbd_and_server_alive(self) -> None:
        # Process-group Ctrl+C (SIGINT) MUST NOT kill the background NBD server before cleanup;
        # when umount is busy, BOTH /dev/nbd0 and the Python NBD server MUST remain alive!
        with _FakeLinuxHarness() as h:
            hold_dir = h.state_dir / "busy_sigint"
            hold_dir.mkdir()
            port = _free_tcp_port()
            env = dict(os.environ)
            env["PATH"] = f"{h.fake_bin}{os.pathsep}{env.get('PATH', '')}"
            env["PYTHON_BIN"] = str(h.fake_bin / "fake-python3")
            env["NBD_SYSFS_DIR"] = str(h.sysfs_dir)
            env["NBD_MOUNTS_FILE"] = str(h.mounts_file)
            env["MNT_DIR"] = str(h.mnt_dir)
            env["NBD_PORT"] = str(port)
            env["NBD_READY_TIMEOUT"] = "5"
            env["NBD_PART_WAIT_ATTEMPTS"] = "1"
            env["OPENDROBO_ALLOW_NONROOT"] = "1"
            env["FAKE_UMOUNT_FAIL"] = "1"
            env["FAKE_MOUNT_HOLD_DIR"] = str(hold_dir)
            env.pop("NBD_DEV", None)

            out_file = h.state_dir / "busy_sigint_out.txt"
            err_file = h.state_dir / "busy_sigint_err.txt"
            with out_file.open("w+", encoding="utf-8") as fout, err_file.open("w+", encoding="utf-8") as ferr:
                proc = subprocess.Popen(
                    ["bash", str(LAUNCHER_PATH), "--folder", str(h.img_dir)],
                    stdin=subprocess.DEVNULL,
                    stdout=fout,
                    stderr=ferr,
                    text=True,
                    env=env,
                    start_new_session=True,
                )
                try:
                    deadline = time.monotonic() + 5.0
                    while not (hold_dir / "entered").exists() and time.monotonic() < deadline:
                        time.sleep(0.02)
                    self.assertTrue((hold_dir / "entered").exists())
                    os.killpg(proc.pid, signal.SIGINT)
                    time.sleep(0.05)
                    (hold_dir / "release").write_text("go\n", encoding="utf-8")
                    proc.wait(timeout=10)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=5)

            self.assertNotEqual(proc.returncode, 0)
            calls = h.read_calls()
            self.assertIn(f"umount {h.mnt_dir}", calls)
            self.assertFalse(any("nbd-client -d" in c for c in calls))
            pid = h.read_server_pid()
            self.assertIsNotNone(pid)
            assert pid is not None
            self.assertTrue(_pid_is_alive(pid), "NBD server was killed by Ctrl+C before unmount succeeded!")

    @unittest.skipIf(pty is None or fcntl is None or termios is None, "PTY test requires POSIX pty/fcntl/termios")
    def test_pty_ctrl_c_and_group_sigterm_with_busy_umount_keep_isolated_server_alive(self) -> None:
        # Real controlling-TTY Ctrl+C (\x03) + session leader exit (kernel SIGHUP) with busy
        # umount MUST keep the NBD server alive in its own session/process group!
        assert pty is not None and fcntl is not None and termios is not None and select is not None
        with _FakeLinuxHarness() as h:
            port = _free_tcp_port()
            env = dict(os.environ)
            env["PATH"] = f"{h.fake_bin}{os.pathsep}{env.get('PATH', '')}"
            env["PYTHON_BIN"] = str(h.fake_bin / "fake-python3")
            env["NBD_SYSFS_DIR"] = str(h.sysfs_dir)
            env["NBD_MOUNTS_FILE"] = str(h.mounts_file)
            env["MNT_DIR"] = str(h.mnt_dir)
            env["NBD_PORT"] = str(port)
            env["NBD_READY_TIMEOUT"] = "5"
            env["NBD_PART_WAIT_ATTEMPTS"] = "1"
            env["OPENDROBO_ALLOW_NONROOT"] = "1"
            env["FAKE_UMOUNT_FAIL"] = "1"
            env.pop("NBD_DEV", None)

            master_fd, slave_fd = pty.openpty()

            def _attach_ctty() -> None:
                os.setsid()
                fcntl.ioctl(0, termios.TIOCSCTTY, 0)

            pty_out = bytearray()
            try:
                proc = subprocess.Popen(
                    ["bash", str(LAUNCHER_PATH), "--folder", str(h.img_dir)],
                    stdin=slave_fd,
                    stdout=slave_fd,
                    stderr=slave_fd,
                    env=env,
                    preexec_fn=_attach_ctty,
                    close_fds=True,
                )
                os.close(slave_fd)
                slave_fd = -1
                try:
                    deadline = time.monotonic() + 5.0
                    sent_ctrl_c = False
                    while time.monotonic() < deadline:
                        rlist, _, _ = select.select([master_fd], [], [], 0.05)
                        if rlist:
                            try:
                                chunk = os.read(master_fd, 4096)
                            except OSError:
                                break
                            if not chunk:
                                break
                            pty_out.extend(chunk)
                            if not sent_ctrl_c and b"Press ENTER (or Ctrl+C)" in pty_out:
                                os.write(master_fd, b"\x03")
                                sent_ctrl_c = True
                        if proc.poll() is not None:
                            break
                    self.assertTrue(sent_ctrl_c, f"Did not reach mounted prompt; PTY output:\n{pty_out.decode('utf-8', 'replace')}")
                    proc.wait(timeout=10)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=5)
            finally:
                if slave_fd >= 0:
                    os.close(slave_fd)
                os.close(master_fd)

            # Give any post-session-leader-exit SIGHUP time to be delivered
            time.sleep(0.15)
            self.assertNotEqual(proc.returncode, 0)
            calls = h.read_calls()
            self.assertIn(f"umount {h.mnt_dir}", calls)
            self.assertFalse(any("nbd-client -d" in c for c in calls))
            pid = h.read_server_pid()
            self.assertIsNotNone(pid)
            assert pid is not None
            self.assertTrue(_pid_is_alive(pid), "NBD server died after controlling-TTY Ctrl+C / SIGHUP!")
            if shutil.which("setsid"):
                self.assertNotEqual(os.getpgid(pid), proc.pid)
                self.assertNotEqual(os.getsid(pid), proc.pid)

        # Process-group SIGTERM with busy umount MUST also keep the isolated NBD server alive!
        with _FakeLinuxHarness() as h:
            hold_dir = h.state_dir / "pg_sigterm_busy"
            hold_dir.mkdir()
            port = _free_tcp_port()
            env = dict(os.environ)
            env["PATH"] = f"{h.fake_bin}{os.pathsep}{env.get('PATH', '')}"
            env["PYTHON_BIN"] = str(h.fake_bin / "fake-python3")
            env["NBD_SYSFS_DIR"] = str(h.sysfs_dir)
            env["NBD_MOUNTS_FILE"] = str(h.mounts_file)
            env["MNT_DIR"] = str(h.mnt_dir)
            env["NBD_PORT"] = str(port)
            env["NBD_READY_TIMEOUT"] = "5"
            env["NBD_PART_WAIT_ATTEMPTS"] = "1"
            env["OPENDROBO_ALLOW_NONROOT"] = "1"
            env["FAKE_UMOUNT_FAIL"] = "1"
            env["FAKE_MOUNT_HOLD_DIR"] = str(hold_dir)
            env.pop("NBD_DEV", None)

            out_file = h.state_dir / "pg_sigterm_out.txt"
            err_file = h.state_dir / "pg_sigterm_err.txt"
            with out_file.open("w+", encoding="utf-8") as fout, err_file.open("w+", encoding="utf-8") as ferr:
                proc = subprocess.Popen(
                    ["bash", str(LAUNCHER_PATH), "--folder", str(h.img_dir)],
                    stdin=subprocess.DEVNULL,
                    stdout=fout,
                    stderr=ferr,
                    text=True,
                    env=env,
                    start_new_session=True,
                )
                try:
                    deadline = time.monotonic() + 5.0
                    while not (hold_dir / "entered").exists() and time.monotonic() < deadline:
                        time.sleep(0.02)
                    self.assertTrue((hold_dir / "entered").exists())
                    os.killpg(proc.pid, signal.SIGTERM)
                    time.sleep(0.05)
                    (hold_dir / "release").write_text("go\n", encoding="utf-8")
                    proc.wait(timeout=10)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=5)

            self.assertNotEqual(proc.returncode, 0)
            calls = h.read_calls()
            self.assertIn(f"umount {h.mnt_dir}", calls)
            self.assertFalse(any("nbd-client -d" in c for c in calls))
            pid = h.read_server_pid()
            self.assertIsNotNone(pid)
            assert pid is not None
            if shutil.which("setsid"):
                self.assertTrue(_pid_is_alive(pid), "NBD server died from process-group SIGTERM during busy umount!")

    def test_foreign_listener_stealing_port_never_satisfies_readiness(self) -> None:
        with _FakeLinuxHarness() as h:
            race_dir = h.state_dir / "port_race"
            race_dir.mkdir()
            port = _free_tcp_port()
            env = dict(os.environ)
            env["PATH"] = f"{h.fake_bin}{os.pathsep}{env.get('PATH', '')}"
            env["PYTHON_BIN"] = str(h.fake_bin / "fake-python3")
            env["NBD_SYSFS_DIR"] = str(h.sysfs_dir)
            env["NBD_MOUNTS_FILE"] = str(h.mounts_file)
            env["MNT_DIR"] = str(h.mnt_dir)
            env["NBD_PORT"] = str(port)
            env["NBD_READY_TIMEOUT"] = "5"
            env["NBD_PART_WAIT_ATTEMPTS"] = "1"
            env["OPENDROBO_ALLOW_NONROOT"] = "1"
            env["FAKE_PY_MODE"] = "foreign_race"
            env["FAKE_PY_RACE_DIR"] = str(race_dir)
            env.pop("NBD_DEV", None)

            foreign_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            foreign_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            proc = subprocess.Popen(
                ["bash", str(LAUNCHER_PATH), "--folder", str(h.img_dir)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            try:
                deadline = time.monotonic() + 5.0
                while not (race_dir / "started").exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue((race_dir / "started").exists())
                # Foreign listener grabs the port AFTER launcher preflight while our child is opening!
                foreign_sock.bind(("127.0.0.1", port))
                foreign_sock.listen(4)
                (race_dir / "bound").write_text("1\n", encoding="utf-8")
                stdout, stderr = proc.communicate(timeout=10)
            finally:
                foreign_sock.close()
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)

            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("exited prematurely", stderr)
            calls = h.read_calls()
            self.assertFalse(any(c.startswith("nbd-client ") for c in calls))

    def test_failed_detach_and_sysfs_holders_preserve_backing_server(self) -> None:
        # 1. Failed nbd-client -d MUST report error, return non-zero, and keep NBD server alive!
        with _FakeLinuxHarness() as h:
            res, _ = h.run(
                ["--folder", str(h.img_dir)],
                extra_env={"FAKE_NBD_DETACH_FAIL": "1"},
                allow_surviving_child=True,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("nbd-client -d /dev/nbd0 failed", res.stderr)
            self.assertIn("Keeping NBD server", res.stderr)
            pid = h.read_server_pid()
            self.assertIsNotNone(pid)
            assert pid is not None
            self.assertTrue(_pid_is_alive(pid))

        # 2. Active sysfs holder (e.g. dm-0 / LVM / loop) MUST block detach and keep server alive!
        with _FakeLinuxHarness() as h:
            holders_dir = h.sysfs_dir / "nbd0" / "nbd0p2" / "holders"
            holders_dir.mkdir(parents=True)
            (holders_dir / "dm-0").write_text("", encoding="utf-8")
            res_h, _ = h.run(["--folder", str(h.img_dir)], allow_surviving_child=True)
            self.assertNotEqual(res_h.returncode, 0)
            self.assertIn("active kernel holders", res_h.stderr)
            calls_h = h.read_calls()
            self.assertFalse(any("nbd-client -d" in c for c in calls_h))
            pid_h = h.read_server_pid()
            self.assertIsNotNone(pid_h)
            assert pid_h is not None
            self.assertTrue(_pid_is_alive(pid_h))


if __name__ == "__main__":
    unittest.main()
