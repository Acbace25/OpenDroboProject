# Drobo Companion Apps & Fixtures RE (`DroboLock.tda`, `DroboAccess`, `DroboPix`)

Static reverse-engineering audit of the archived Drobo companion applications and Dashboard fixtures from the official Drobo software distribution.

---

## 1. `DroboLock.tda` (56 Bytes) — Mystery Solved!

Many Drobo archives include a small `DroboLock.tda` file inside the Drobo Dashboard folder, sparking speculation about undocumented disk encryption or hardware locking.

**Verified Binary Inspection (`DroboLock.tda`, exact size = `56` bytes):**
```text
This is a test of the file being long enough. Whaoooooo.
```

- **Conclusion:** `DroboLock.tda` is **NOT** an encryption module, lock key, or compiled binary — it is a 56-byte plain ASCII developer/QA test fixture left in the Drobo Dashboard package!

---

## 2. `DroboAccess` (`DroboAccess.tgz`, `34,572,307` B, `12,156` Files)

| Property | Verified Finding |
|---|---|
| **App Package Version** | `9.1.8.127` (`framework_version="2.1"`, DroboApps tarball) |
| **Underlying Software** | **Rebranded `ownCloud 9.1.8`** (`$OC_Version = array(9,1,8,2)`, built `2018-03-12`, AGPL-3.0) |
| **Dependencies** | `apache`, `locale`, `mysql` (`DroboAccess.conf`: `Alias /DroboAccess "/mnt/DroboFS/Shares/DroboApps/DroboAccess/www"`) |
| **Drobo Integration** | Uses `DroboAccess.incron` (`incron` filesystem watcher) monitoring `/mnt/DroboFS/System/DNAS/configs/admin.conf` and `shares.conf`, triggering `/mnt/DroboFS/Shares/DroboApps/DroboAccess/libexec/ocadapter -l .../sync.log sync -a` to keep ownCloud accounts & external share mounts synced with Drobo Dashboard users/shares. |
| **Cloud / Relay Dependency** | Rewrites ownCloud federated sharing to **`*.mydrobo.com`** (Drobo's defunct reverse-proxy/DDNS cloud service, offline since Drobo's 2023 bankruptcy). |

> [!CAUTION]
> **CRITICAL SECURITY WARNING — DO NOT EXPOSE `DroboAccess` TO THE INTERNET!**
> `DroboAccess 9.1.8.127` runs an **8+ year EOL PHP/ownCloud `9.1.8` stack (March 2018)** alongside EOL Apache & MySQL on Linux `3.2.96`. It has dozens of unpatched public vulnerabilities and relies on the dead `mydrobo.com` domain (risking domain-takeover phishing/MITM).
>
> **Safe Modern Replacement:** Keep your Drobo strictly on a private LAN behind a firewall, and use **WireGuard / Tailscale** (on your router or a Raspberry Pi / mini-PC) to access your Drobo's SMB shares remotely — or run modern **Nextcloud** on a maintained Linux host mounting the Drobo over LAN SMB.

---

## 3. `DroboPix` (`DroboPix.1.0.8.apk`, `14,290,550` B)

- **Role:** Official Android/iOS mobile photo auto-upload companion app.
- **Protocol:** Authenticated against the **DroboAccess (`ownCloud 9.1.8` WebDAV)** endpoint on the Drobo NAS (either directly on LAN or via the now-defunct `*.mydrobo.com` cloud relay).
- **Current Status:** Permanently non-functional over the internet without `mydrobo.com`, and **not recommended** even on LAN due to requiring `DroboAccess` (EOL ownCloud `9.1.8`).
- **Safe Modern Replacement:** Use **Immich**, **PhotoSync (SMB)**, or **FolderSync (SMB/SFTP)** over local Wi-Fi or a private WireGuard/Tailscale VPN directly to a Drobo SMB share!
