# `DS-ODP-CF-SSH+HARDENED` — DroboShare Hardened + Persistent SSH Firmware

Ready-to-flash OpenDrobo custom `.tds` firmware built from official stock **DroboShare `v1.1.2.tds`** (`DSIH` v1). Leaves `/usr/sbin/sledd` and the Linux `uImage` kernel **100% stock**.

---

## File Verification

| Field | Value |
|---|---|
| **Firmware File** | [`DS-ODP-CF-SSH+HARDENED.tds`](DS-ODP-CF-SSH+HARDENED.tds) |
| **Base Stock Release** | DroboShare `v1.1.2.tds` (`SHA-256: 8911e6449e7b07df134d45fc8e9563c6ace4c318e2e16ee695f40a06643aaf1e`) |
| **File Size** | `8,623,877` bytes (`8.22 MiB`) |
| **SHA-256** | `c0cc2b6b44b870691b21ae1508bb02c71927139565574220f9e9c13a29f16d17` |
| **Kernel `uImage`** | **100% bit-for-bit identical** to stock `v1.1.2.tds` |
| **Hardware Test Status** | Static-verified (full `DSIH` + tar metadata audit); **awaiting first live flash test on Acbace25's Unit #1** |

---

## Exact Changes vs. Stock `v1.1.2.tds`

Only 4 rootfs files are modified (and 2 added), with zero changes to permissions, symlinks, `sledd`, or the kernel:

1. **`etc/init.sh`**: Launches `/usr/bin/dropbear -r /etc/dropbear/dropbear_rsa_host_key` immediately after `mdev -s` so `/dev/urandom` and `/dev/ptmx` are guaranteed ready before SSH binds port `22`.
2. **`etc/passwd` (and `etc/passwd-`)**:
   - Locks the stock empty-password `user::500:500:` account → `user:!:500:500:`.
   - Sets `root` to known glibc `$1$` MD5-crypt password **`opendrobo`**.
3. **`etc/hosts`**: Sinkholes dead Drobo, Data Robotics, DroboPorts, and Google Analytics domains to `127.0.0.1` (leaves `pool.ntp.org` intact for clock sync).
4. **`etc/opendrobo-release`**: Records build metadata (`OPENDROBO_MODEL=DroboShare`, `OPENDROBO_SSH=1`, `OPENDROBO_UNIVERSAL_DAS=0`, `OPENDROBO_HARDENED_NO_PHONE_HOME=1`).

---

## How to Flash & Connect

1. **Pre-flash safety:** Ensure power will not be interrupted during the ~30-second upgrade reboot (see [`hardware-teardown.md`](../../hardware-teardown.md#4-complete-brick-risk-analysis-droboshare-vs-drobo-5n--5n2--5d)).
2. Open **Drobo Dashboard**, select your DroboShare, choose **Manual Firmware Update**, and select `DS-ODP-CF-SSH+HARDENED.tds`.
3. Wait for the DroboShare to reboot, then connect via SSH (legacy flags required for Dropbear `0.48`):
   ```bash
   ssh -o KexAlgorithms=+diffie-hellman-group1-sha1 -o HostKeyAlgorithms=+ssh-rsa -o PubkeyAcceptedAlgorithms=+ssh-rsa root@<DROBOSHARE_IP>
   ```
   - **Username:** `root`
   - **Default Password:** `opendrobo`
4. Verify with `cat /etc/opendrobo-release`, and back up your raw NOR flash partitions (`cat /proc/mtd`).

---

## Reproducible Build Command

```powershell
py tools\tds_pack.py patch --base v1.1.2.tds --enable-ssh --harden --out DS-ODP-CF-SSH+HARDENED.tds
```

[← Back to DroboShare Custom Firmware Hub](../README.md) · [Hardware Teardown & Brick-Risk Analysis](../../hardware-teardown.md)
