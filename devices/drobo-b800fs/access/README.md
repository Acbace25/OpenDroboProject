# B800fs — reversible root SSH + active-bank flash backup (before teardown or flashing)

The recommended **"get root and back up the active flash before you open the chassis or
flash anything"** path for the Drobo B800fs / ProFS (`Fugitoid`). It is **non-destructive
and fully reversible**: it uses the vendor's own **DroboApps** autostart mechanism, writes
nothing to flash, and is removed by deleting one folder and rebooting.

Verified on live `FW 2.1.8` hardware (including survival across a factory reset).

## Why this is needed

Stock `LXFS` ships `/sbin/dropbear` + `/bin/dropbearkey`, but **stock boot never starts
dropbear — tcp/22 is closed**. `rcS` ends by launching `nasd-fugi`, which runs
`/usr/bin/DroboApps.sh start`; that scans `/mnt/DroboFS/Shares/DroboApps`, unpacks each
`*.tgz`, and runs its `install.sh` then `service.sh start`. So a tiny DroboApp on the
**DroboApps SMB share** is the vendor-intended way to enable SSH with no teardown.

**Prerequisites:** a formed pack (root's home is `/mnt/DroboFS`, which only exists once a
pack is mounted), access to the `DroboApps` share as the Dashboard admin, and your own
**RSA** SSH keypair (see the v0.52 note below — not ed25519).

## The stock dropbear is v0.52 (~2008) — this matters

The binary in `FW 2.1.8` is **dropbear v0.52**. A modern client must be told to speak its
legacy dialect, and it accepts **RSA/DSS public keys only**:

- KEX: `diffie-hellman-group1-sha1`
- Host key / pubkey algorithms: `ssh-rsa`
- **No ecdsa, no ed25519** — an ed25519 `authorized_keys` line silently fails with
  `Permission denied`.
- Old single-key CLI: `-r <rsakeyfile> -d <dsskeyfile> -p <port> -P <pidfile>`.

This is why the community dropbear DroboApp fails on the B800fs unmodified; two independent
bugs, both fixed in the scripts here:

1. **`enable_dropbear` made an ECDSA host key** and ran `dropbear -r ecdsa_host_key`. This
   binary can't load ECDSA, so it exited. → Fixed: generate and use an **RSA** host key.
2. **`service.sh` sourced a bundled `service.subr` the app doesn't ship.** The B800fs
   framework (`/etc/service.subr`, already sourced) sets no `FRAMEWORK_VERSION`, so the
   backwards-compat block ran `.` on a missing file; because `.` is a POSIX *special
   built-in*, the failed source made the non-interactive shell **exit before
   `start_service`** — the key got staged but dropbear never launched, and `.servicerc`
   was never created. → Fixed: guard the block with `&& [ -f "${prog_dir}/service.subr" ]`.

(Password fallback: `/etc/passwd` ships `root:$1$$oCLuEVgI1iAqOA8pwkzAg1` = MD5-crypt with
an empty salt, i.e. the password is literally `root`. Key auth over legacy KEX is saner.)

## 1. Build the app

```sh
cd devices/drobo-b800fs/access
cp authorized_keys.example authorized_keys
# edit authorized_keys: put ONE line = your own ssh-rsa public key
./build.sh                      # -> dropbear.tgz (scripts only; no binary — uses the stock one)
```

## 2. Deploy + activate

Copy `dropbear.tgz` into the unit's `DroboApps` SMB share, then reboot the unit.

```sh
# macOS: COPYFILE_DISABLE=1 stops Finder/cp dropping a ._dropbear.tgz AppleDouble,
# which DroboApps.sh's *.tgz glob would also try (and fail) to unpack.
COPYFILE_DISABLE=1 cp dropbear.tgz "/Volumes/<DroboApps-share>/dropbear.tgz"
```

On the next boot `DroboApps.sh` unpacks it, `install.sh` stages your key into
`/mnt/DroboFS/.ssh/authorized_keys` (0700/0600, root-owned), and `service.sh start` brings
up dropbear on port 22. Allow **~90 s after boot** — the MV78200 is slow generating the RSA
host key the first time.

## 3. Connect

The host key is regenerated each boot, so pin nothing. A ready-made `~/.ssh/config` block:

```
Host drobo-b800fs
    HostName <unit-ip>
    User root
    IdentityFile ~/.ssh/<your_rsa_key>
    IdentitiesOnly yes
    KexAlgorithms +diffie-hellman-group1-sha1
    HostKeyAlgorithms +ssh-rsa
    PubkeyAcceptedAlgorithms +ssh-rsa
    StrictHostKeyChecking no
    UserKnownHostsFile /dev/null
```

Then `ssh drobo-b800fs` → passwordless root.

## 4. Back up the active flash bank (do this before any teardown/flash)

The B800fs flash is **CFI NOR** (from the running kernel cmdline:
`mtdparts=cfi_flash_0:3m@1m(kernel),21m@4m(root_fs),2m@59m(var)`, `root=/dev/mtdblock1 rw`),
so `dd if=/dev/mtdN` yields a clean raw image (no OOB/ECC). The device has `md5sum` but not
`sha256sum`, so verify with md5 on-box and compute sha256 host-side:

```sh
for m in 0 1 2; do
  ssh drobo-b800fs "md5sum /dev/mtd$m"                 # record on-device md5
  ssh drobo-b800fs "dd if=/dev/mtd$m bs=64k 2>/dev/null" > mtd$m.bin
  md5sum mtd$m.bin ; sha256sum mtd$m.bin               # md5 must match the line above
done
# plus: tar up /etc and /mnt/DroboFS/System/DNAS/configs/
```

**Scope:** Linux maps only the **active** bank's three partitions (mtd0 kernel / mtd1
root_fs / mtd2 var). U-Boot sits at 0–1 MB (unmapped) and the **inactive second bank** lives
past 61 MB — neither is reachable from Linux, and `fw_printenv` isn't present. The U-Boot
`printenv` and the second-bank image need UART/U-Boot access, covered by the teardown work.

## 5. Remove (full reversal)

Delete the `dropbear` folder (and `dropbear.tgz`) from the `DroboApps` share and reboot. To
also drop the staged key, remove `/mnt/DroboFS/.ssh/authorized_keys`. Nothing was written to
flash at any point.

## Files

| File | Purpose |
|---|---|
| `enable_dropbear` | Copied to `/etc/init.d/`; makes an **RSA** host key if absent, execs the stock `/sbin/dropbear` (fix #1). |
| `service.sh` | DroboApps service wrapper; the `service.subr` source is guarded (fix #2). |
| `install.sh` | Stages `authorized_keys` into `/mnt/DroboFS/.ssh/` (idempotent). |
| `uninstall.sh` / `update.sh` | Framework hooks (update stops the service). |
| `authorized_keys.example` | Template — copy to `authorized_keys` and insert your RSA pubkey. |
| `build.sh` | Tars the scripts into `dropbear.tgz`. |
