# Stock Drobo Email Alerts & Built-In SMTP Engine (`emailalert.conf` & `/sbin/nasd`)

> [!NOTE]
> **Verified directly from unpacked stock `Drobo 5N 4.2.1` & `Drobo 5N2 4.2.2` `LXFS` (`/sbin/nasd`, `1,534,216 B`) and confirmed on live hardware!**
> **TL;DR — Why your Drobo still emails your Gmail even on OpenDrobo hardened custom firmware:** Drobo NAS units do **NOT** route email alerts through any Drobo cloud server! Instead, `/sbin/nasd` contains its own full built-in SMTP + OpenSSL TLS client that connects **directly** from your Drobo straight to your mail provider (e.g. `smtp.gmail.com:465` or `:587`), and your existing `/var/network/emailalert.conf` persists across firmware flashes!

---

## 1. How Drobo's Email Alert System Actually Works

Unlike Drobo's dead cloud services (`updates.drobo.com`, `myproducts.drobo.com`, `ssl.google-analytics.com`), **Drobo Email Alerts were engineered to be 100% self-contained and direct-to-SMTP**:

```text
  VxWorks / BeyondRAID event (drive bay warning, capacity threshold, overheat, boot/reboot)
            │
            ▼  (internal IPC)
  Linux /sbin/nasd  ──►  AlertMailer (tAlertMailer thread)
                              │
                              ▼  embeds nsoftware IP*Works! SSL (`FileMailerS` / `MyFileMailerS`) + OpenSSL
                         Direct outbound TCP/TLS connection
                              │
                              ▼
                    User's own SMTP server (e.g. smtp.gmail.com:465 SSL or :587 STARTTLS)
                              │
                              ▼
                      User's inbox (zero Drobo servers touched!)
```

### Verified Binary Components Inside `/sbin/nasd`
From unstripped C++ symbols inside `/sbin/nasd` (`5N 4.2.1` & `5N2 4.2.2`):
- **SMTP Client Library:** **nsoftware IP\*Works! SSL C++ Edition** (`_ZN10IPWorksSSL...`, `FileMailerS`, `MyFileMailerS`), linked against OpenSSL (`OPENSSL_add_all_algorithms_noconf`, `AES-128-CBC`, `DES-EDE3-CBC`).
- **Sender Thread & Dispatcher:** `AlertMailer` (`tAlertMailer`, `AlertMailer::send`, `AlertMailer::sendTestEmail`), triggered by BeyondRAID/ESA events or Drobo Dashboard commands (`eCmdSendTestEmail`, `eCmdSendDashboardTestEmail`).
- **Supported SMTP Auth & Encryption:**
  - `STARTTLS` (typically port `587`) and implicit `SSL/TLS` (typically port `465`), controlled by `<UseSSL>`.
  - `AUTH LOGIN`, `AUTH PLAIN`, and `AUTH XOAUTH2`.
  - Because `nasd` links against OpenSSL `1.0.x` (TLS 1.2 capable), modern providers like Gmail (`smtp.gmail.com`) **still accept direct connections today** when configured with a Gmail **App Password** (16-character password), even 10+ years after the hardware shipped!

---

## 2. NAS vs. DAS Email Alerts

| Drobo Family | Who Sends the Email? | Works With Host PC Turned Off? |
|---|---|:---:|
| **NAS (`5N`, `5N2`, `B810n`, `FS`, `B800fs`)** | **`/sbin/nasd` directly inside the Drobo** over Ethernet | ✅ **Yes** (24/7 standalone!) |
| **DAS (`5D`, `5D3`, `5C`, `Gen3`, `8D`, `Mini`, `S`, `Gen2`)** | **Drobo Dashboard (`DDService.exe`) on the host PC** (DAS units have no NIC / TCP-IP stack!) | ❌ No (requires host PC running Dashboard) |

---

## 3. Why Email Alerts Survive Custom Firmware Updates & Chassis Swaps

`DNASConfig` stores **two synchronized copies** of your email alert configuration:

1. **Onboard Persistent Flash (Survives `.tdf` Firmware Updates!):**
   - Path: **`/var/network/emailalert.conf`** (`DNASConfig::emailAlertConfigFlashFilePath`)
   - `/var` lives on a separate persistent MTD config partition (`mtdblock4` / persistent config) — **flashing a new `.tdf` (`LXFS`) does NOT erase `/var/network/emailalert.conf`!**
2. **On the Disk Pack (Travels With Your Drives Across Chassis Swaps!):**
   - Path: **`/mnt/DroboFS/System/DNAS/configs/emailalert.conf`** (`DNASConfig::emailAlertConfigDiskFilePath`)
   - At boot, `DNASConfig::GetEmailAlertsConfig` / `LoadAndApplyEmailAlertConfig` mirrors the config between flash and the mounted disk pack!

### Exact XML Schema (`emailalert.conf`)
Verified directly from `DNASConfig::FillOutEmailAlertsConfig` & `DNASConfig::ValidateEmailAlertsConfig`:

```xml
<DRINasEmailAlertConfig>
  <Version>1</Version>
  <Enabled>1</Enabled>
  <Language>en</Language>
  <MailConfig>
    <AlertLevel>1</AlertLevel>
    <ToEmailAddress>you@gmail.com</ToEmailAddress>
    <FromEmailAddress>you@gmail.com</FromEmailAddress>
    <MailServer>smtp.gmail.com</MailServer>
    <Port>465</Port>
    <UseSSL>1</UseSSL>
    <Authentication>
      <AuthenticationEnabled>1</AuthenticationEnabled>
      <Username>you@gmail.com</Username>
      <Password></Password>
      <ValidPassword>1</ValidPassword>
      <EncryptedPassword>...</EncryptedPassword>
    </Authentication>
  </MailConfig>
</DRINasEmailAlertConfig>
```

> [!WARNING]
> **Privacy & Second-Hand Hardware Warning!**
> Because `emailalert.conf` (including `<Username>`, `<ToEmailAddress>`, and `<EncryptedPassword>`) is saved to **BOTH** onboard flash (`/var/network/emailalert.conf`) **AND** the disk pack (`/mnt/DroboFS/System/DNAS/configs/emailalert.conf`), **always disable Email Alerts (or run Erase & Factory Reset AND wipe the drives) before selling or giving away a Drobo NAS or its disk pack!**

---

## 4. Why OpenDrobo Hardened Custom Firmware Intentionally Allows It

OpenDrobo's mandatory Zero Phone-Home Hardening (`*-ODP-CF-*`) sinkholes **only** dead Drobo corporate domains and Google Analytics telemetry in `/etc/hosts` (`drobo.com`, `updates.drobo.com`, `myproducts.drobo.com`, `reg.drobo.com`, `dashboard.drobo.com`, `ftp.drobo.com`, `droboports.com`, `datarobotics.com`, `ssl.google-analytics.com`).

It **intentionally does NOT block** `smtp.gmail.com` or other user-configured SMTP servers, because:
1. **Zero Drobo Inc. servers are involved** — traffic goes strictly from your LAN NAS directly to your own email provider over TLS/SSL.
2. **Real operational value** — unattended email alerts for a failing drive bay, high capacity, or overheating are genuinely useful on a 10+ year old NAS!

*(Note: Some email alert body templates inside `/sbin/nasd` still print static text links like `http://www.drobo.com/docs/` inside the email text — those are just plain text strings inside the message body, not network requests!)*

---

## 5. How to Inspect, Change, or Disable Email Alerts

### Option A: Via Drobo Dashboard (Easiest)
1. Open Drobo Dashboard → select your Drobo → **Drobo Settings** → **Alerts**.
2. Toggle **Enable Email Alerts** off (or update your SMTP server / App Password / Alert Level) and click **OK**.

### Option B: Directly Over SSH (on `*-ODP-CF-*+EXTRAS` Firmware)
```sh
# 1. Inspect current flash & disk-pack alert configs:
cat /var/network/emailalert.conf
cat /mnt/DroboFS/System/DNAS/configs/emailalert.conf

# 2. Completely disable email alerts via SSH (sets <Enabled>0</Enabled> in both copies):
sed -i 's|<Enabled>1</Enabled>|<Enabled>0</Enabled>|g' \
  /var/network/emailalert.conf \
  /mnt/DroboFS/System/DNAS/configs/emailalert.conf
# Then reboot (or restart nasd) so nasd reloads the disabled state.
```
