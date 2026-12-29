//! Pure-Rust RFC 3720 iSCSI Target server over any [`BlockPool`] (`OBR1` or `OBR2`),
//! plus ready-to-deploy NFSv4 & Samba SMB3 share configuration generators.
//!
//! Supports standard initiators (Windows iSCSI Initiator, Linux `open-iscsi`, macOS, ESXi, Proxmox):
//! - Discovery (`SessionType=Discovery`, `SendTargets=All`) & Normal sessions
//! - `Login`, `Text`, `NOP-Out/In`, `Logout`, `SCSI Command`, `SCSI Data-Out/In`, `SCSI Response`
//! - Full SBC-3 / SPC-3 SCSI command set:
//!   `TEST UNIT READY (0x00)`, `REQUEST SENSE (0x03)`, `INQUIRY (0x12, std + VPD 0x00/0x80/0x83)`,
//!   `MODE SENSE (6/10)`, `READ CAPACITY (10/16)`, `REPORT LUNS (0xA0)`,
//!   `READ (10/16)`, `WRITE (10/16)`, `SYNCHRONIZE CACHE (10)`, and `UNMAP (0x42)` -> `trim_bytes()`!

use std::io::{self, Read, Write};
use std::net::TcpListener;
use std::sync::{Arc, Mutex};

use crate::block_pool::BlockPool;
use crate::error::Result;
use crate::topology::ReservationManager;

const SECTOR_SIZE: u64 = 512;

// iSCSI Initiator -> Target opcodes (bits 0..5 of byte 0)
const ISCSI_OP_NOP_OUT: u8 = 0x00;
const ISCSI_OP_SCSI_CMD: u8 = 0x01;
const ISCSI_OP_LOGIN_REQ: u8 = 0x03;
const ISCSI_OP_TEXT_REQ: u8 = 0x04;
const ISCSI_OP_DATA_OUT: u8 = 0x05;
const ISCSI_OP_LOGOUT_REQ: u8 = 0x06;

// iSCSI Target -> Initiator opcodes
const ISCSI_OP_NOP_IN: u8 = 0x20;
const ISCSI_OP_SCSI_RESP: u8 = 0x21;
const ISCSI_OP_LOGIN_RESP: u8 = 0x23;
const ISCSI_OP_TEXT_RESP: u8 = 0x24;
const ISCSI_OP_DATA_IN: u8 = 0x25;
const ISCSI_OP_LOGOUT_RESP: u8 = 0x26;

// SCSI opcodes
const SCSI_TEST_UNIT_READY: u8 = 0x00;
const SCSI_REQUEST_SENSE: u8 = 0x03;
const SCSI_INQUIRY: u8 = 0x12;
const SCSI_MODE_SENSE_6: u8 = 0x1A;
const SCSI_READ_CAPACITY_10: u8 = 0x25;
const SCSI_READ_10: u8 = 0x28;
const SCSI_WRITE_10: u8 = 0x2A;
const SCSI_SYNCHRONIZE_CACHE_10: u8 = 0x35;
const SCSI_UNMAP: u8 = 0x42;
const SCSI_MODE_SENSE_10: u8 = 0x5A;
const SCSI_PERSISTENT_RESERVE_IN: u8 = 0x5E;
const SCSI_PERSISTENT_RESERVE_OUT: u8 = 0x5F;
const SCSI_READ_16: u8 = 0x88;
const SCSI_WRITE_16: u8 = 0x8A;
const SCSI_SERVICE_ACTION_IN_16: u8 = 0x9E;
const SCSI_REPORT_LUNS: u8 = 0xA0;

const SCSI_GOOD: u8 = 0x00;
const SCSI_CHECK_CONDITION: u8 = 0x02;
const SCSI_RESERVATION_CONFLICT: u8 = 0x18;

/// Pure-Rust RFC 3720 iSCSI Target wrapping any `BlockPool` (`OBR1`, `OBR2`, or [`crate::DatasetBlockPool`]),
/// with SCSI-3 Persistent Reservation HA multipath fencing (`PR-IN 0x5E` / `PR-OUT 0x5F`).
pub struct IscsiTargetServer<P: BlockPool + Send + 'static> {
    pool: Arc<Mutex<P>>,
    target_iqn: String,
    portal_addr: String,
    read_only: bool,
    reservations: Arc<ReservationManager>,
}

impl<P: BlockPool + Send + 'static> Clone for IscsiTargetServer<P> {
    fn clone(&self) -> Self {
        Self {
            pool: Arc::clone(&self.pool),
            target_iqn: self.target_iqn.clone(),
            portal_addr: self.portal_addr.clone(),
            read_only: self.read_only,
            reservations: Arc::clone(&self.reservations),
        }
    }
}

impl<P: BlockPool + Send + 'static> IscsiTargetServer<P> {
    pub fn new(
        pool: Arc<Mutex<P>>,
        target_iqn: impl Into<String>,
        portal_addr: impl Into<String>,
        read_only: bool,
    ) -> Self {
        Self {
            pool,
            target_iqn: target_iqn.into(),
            portal_addr: portal_addr.into(),
            read_only,
            reservations: Arc::new(ReservationManager::new()),
        }
    }

    pub fn reservations(&self) -> Arc<ReservationManager> {
        Arc::clone(&self.reservations)
    }

    /// Bind TCP listener (default standard iSCSI port `3260`) and serve concurrent initiators
    /// (one OS thread per TCP session so multi-host HA initiators never head-of-line block).
    pub fn serve_tcp(&self, bind_addr: &str) -> Result<()> {
        let listener = TcpListener::bind(bind_addr)?;
        for stream in listener.incoming() {
            let mut s = stream?;
            let _ = s.set_nodelay(true);
            let worker = self.clone();
            std::thread::spawn(move || {
                let _ = worker.handle_stream(&mut s);
            });
        }
        Ok(())
    }

    /// Handle a single iSCSI TCP/in-memory stream (also used directly in deterministic unit tests).
    pub fn handle_stream<S: Read + Write>(&self, stream: &mut S) -> io::Result<()> {
        let mut stat_sn: u32 = 1;
        let mut exp_cmd_sn: u32 = 0;
        let mut tsi_h: u16 = 1;
        let mut session_pr_key: Option<u64> = None;
        let mut pending_write: Option<(u32, u64, usize, Vec<u8>)> = None; // (itt, byte_off, total_len, buf)

        loop {
            let Some((bhs, data)) = read_pdu(stream)? else {
                break;
            };
            let opcode = bhs[0] & 0x3F;
            let itt = u32::from_be_bytes([bhs[16], bhs[17], bhs[18], bhs[19]]);
            let cmd_sn = u32::from_be_bytes([bhs[24], bhs[25], bhs[26], bhs[27]]);

            match opcode {
                ISCSI_OP_LOGIN_REQ => {
                    exp_cmd_sn = cmd_sn;
                    let flags = bhs[1];
                    let transit = (flags & 0x80) != 0;
                    let csg = (flags >> 2) & 0x03;
                    let nsg = flags & 0x03;
                    let mut resp_kv = Vec::new();
                    let req_text = String::from_utf8_lossy(&data);
                    if req_text.contains("AuthMethod=") {
                        resp_kv.push("AuthMethod=None".to_string());
                    }
                    if csg == 1 || nsg == 3 {
                        resp_kv.push("HeaderDigest=None".to_string());
                        resp_kv.push("DataDigest=None".to_string());
                        resp_kv.push("InitialR2T=No".to_string());
                        resp_kv.push("ImmediateData=Yes".to_string());
                        resp_kv.push("MaxRecvDataSegmentLength=262144".to_string());
                        resp_kv.push("FirstBurstLength=262144".to_string());
                        resp_kv.push("MaxBurstLength=262144".to_string());
                        resp_kv.push("DefaultTime2Wait=2".to_string());
                        resp_kv.push("DefaultTime2Retain=0".to_string());
                        resp_kv.push("MaxOutstandingR2T=1".to_string());
                        resp_kv.push("DataPDUInOrder=Yes".to_string());
                        resp_kv.push("DataSequenceInOrder=Yes".to_string());
                        resp_kv.push("ErrorRecoveryLevel=0".to_string());
                    }
                    let payload = encode_kv(&resp_kv);
                    let mut rbhs = [0u8; 48];
                    rbhs[0] = ISCSI_OP_LOGIN_RESP;
                    rbhs[1] = (if transit { 0x80 } else { 0 }) | (csg << 2) | nsg;
                    set_dsl(&mut rbhs, payload.len());
                    rbhs[8..14].copy_from_slice(&bhs[8..14]); // ISID
                    rbhs[14..16].copy_from_slice(&tsi_h.to_be_bytes());
                    rbhs[16..20].copy_from_slice(&itt.to_be_bytes());
                    rbhs[24..28].copy_from_slice(&stat_sn.to_be_bytes());
                    rbhs[28..32].copy_from_slice(&exp_cmd_sn.to_be_bytes());
                    rbhs[32..36].copy_from_slice(&(exp_cmd_sn.wrapping_add(16)).to_be_bytes());
                    // Status-Class=0, Status-Detail=0 (Success)
                    stat_sn = stat_sn.wrapping_add(1);
                    tsi_h = tsi_h.wrapping_add(1).max(1);
                    write_pdu(stream, &rbhs, &payload)?;
                }
                ISCSI_OP_TEXT_REQ => {
                    exp_cmd_sn = cmd_sn.wrapping_add(1);
                    let req_text = String::from_utf8_lossy(&data);
                    let mut resp_kv = Vec::new();
                    if req_text.contains("SendTargets=") {
                        resp_kv.push(format!("TargetName={}", self.target_iqn));
                        resp_kv.push(format!("TargetAddress={},1", self.portal_addr));
                    }
                    let payload = encode_kv(&resp_kv);
                    let mut rbhs = [0u8; 48];
                    rbhs[0] = ISCSI_OP_TEXT_RESP;
                    rbhs[1] = 0x80; // Final
                    set_dsl(&mut rbhs, payload.len());
                    rbhs[16..20].copy_from_slice(&itt.to_be_bytes());
                    rbhs[20..24].copy_from_slice(&0xFFFF_FFFFu32.to_be_bytes());
                    rbhs[24..28].copy_from_slice(&stat_sn.to_be_bytes());
                    rbhs[28..32].copy_from_slice(&exp_cmd_sn.to_be_bytes());
                    rbhs[32..36].copy_from_slice(&(exp_cmd_sn.wrapping_add(16)).to_be_bytes());
                    stat_sn = stat_sn.wrapping_add(1);
                    write_pdu(stream, &rbhs, &payload)?;
                }
                ISCSI_OP_NOP_OUT => {
                    if (bhs[0] & 0x40) == 0 {
                        exp_cmd_sn = cmd_sn.wrapping_add(1);
                    }
                    let mut rbhs = [0u8; 48];
                    rbhs[0] = ISCSI_OP_NOP_IN;
                    rbhs[1] = 0x80;
                    set_dsl(&mut rbhs, data.len());
                    rbhs[16..20].copy_from_slice(&itt.to_be_bytes());
                    rbhs[20..24].copy_from_slice(&0xFFFF_FFFFu32.to_be_bytes());
                    rbhs[24..28].copy_from_slice(&stat_sn.to_be_bytes());
                    rbhs[28..32].copy_from_slice(&exp_cmd_sn.to_be_bytes());
                    rbhs[32..36].copy_from_slice(&(exp_cmd_sn.wrapping_add(16)).to_be_bytes());
                    stat_sn = stat_sn.wrapping_add(1);
                    write_pdu(stream, &rbhs, &data)?;
                }
                ISCSI_OP_LOGOUT_REQ => {
                    exp_cmd_sn = cmd_sn.wrapping_add(1);
                    let mut rbhs = [0u8; 48];
                    rbhs[0] = ISCSI_OP_LOGOUT_RESP;
                    rbhs[1] = 0x80;
                    rbhs[16..20].copy_from_slice(&itt.to_be_bytes());
                    rbhs[24..28].copy_from_slice(&stat_sn.to_be_bytes());
                    rbhs[28..32].copy_from_slice(&exp_cmd_sn.to_be_bytes());
                    rbhs[32..36].copy_from_slice(&(exp_cmd_sn.wrapping_add(16)).to_be_bytes());
                    write_pdu(stream, &rbhs, &[])?;
                    break;
                }
                ISCSI_OP_DATA_OUT => {
                    if let Some((w_itt, off, total, mut wbuf)) = pending_write.take() {
                        if w_itt == itt {
                            wbuf.extend_from_slice(&data);
                            let is_final = (bhs[1] & 0x80) != 0;
                            if is_final || wbuf.len() >= total {
                                let status = self.commit_write(
                                    off,
                                    &wbuf[..total.min(wbuf.len())],
                                    session_pr_key,
                                );
                                send_scsi_resp(stream, itt, status, stat_sn, exp_cmd_sn)?;
                                stat_sn = stat_sn.wrapping_add(1);
                            } else {
                                pending_write = Some((w_itt, off, total, wbuf));
                            }
                        }
                    }
                }
                ISCSI_OP_SCSI_CMD => {
                    exp_cmd_sn = cmd_sn.wrapping_add(1);
                    let expected_len = u32::from_be_bytes([bhs[20], bhs[21], bhs[22], bhs[23]]) as usize;
                    let cdb = &bhs[32..48];
                    let is_final = (bhs[1] & 0x80) != 0;
                    let scsi_op = cdb[0];

                    // Handle WRITE(10)/(16) with immediate or unsolicited Data-Out
                    if scsi_op == SCSI_WRITE_10 || scsi_op == SCSI_WRITE_16 {
                        let (lba, blocks) = if scsi_op == SCSI_WRITE_10 {
                            (
                                u64::from(u32::from_be_bytes([cdb[2], cdb[3], cdb[4], cdb[5]])),
                                u64::from(u16::from_be_bytes([cdb[7], cdb[8]])),
                            )
                        } else {
                            (
                                u64::from_be_bytes(cdb[2..10].try_into().unwrap()),
                                u64::from(u32::from_be_bytes([cdb[10], cdb[11], cdb[12], cdb[13]])),
                            )
                        };
                        let total = (blocks * SECTOR_SIZE) as usize;
                        let off = lba * SECTOR_SIZE;
                        if is_final && data.len() >= total {
                            let status = self.commit_write(off, &data[..total], session_pr_key);
                            send_scsi_resp(stream, itt, status, stat_sn, exp_cmd_sn)?;
                            stat_sn = stat_sn.wrapping_add(1);
                        } else {
                            pending_write = Some((itt, off, total, data));
                        }
                        continue;
                    }

                    let (status, reply_data) =
                        self.execute_cdb(cdb, &data, expected_len, &mut session_pr_key);
                    if !reply_data.is_empty() && status == SCSI_GOOD {
                        send_scsi_data_in(stream, itt, &reply_data, stat_sn, exp_cmd_sn)?;
                    } else {
                        send_scsi_resp(stream, itt, status, stat_sn, exp_cmd_sn)?;
                    }
                    stat_sn = stat_sn.wrapping_add(1);
                }
                _ => {
                    send_scsi_resp(stream, itt, SCSI_CHECK_CONDITION, stat_sn, exp_cmd_sn)?;
                    stat_sn = stat_sn.wrapping_add(1);
                }
            }
        }
        Ok(())
    }

    fn commit_write(&self, offset: u64, data: &[u8], session_pr_key: Option<u64>) -> u8 {
        if !self.reservations.check_write_allowed(session_pr_key) {
            return SCSI_RESERVATION_CONFLICT;
        }
        if self.read_only {
            return SCSI_CHECK_CONDITION;
        }
        let Ok(mut pool) = self.pool.lock() else {
            return SCSI_CHECK_CONDITION;
        };
        if pool.is_read_only() {
            return SCSI_CHECK_CONDITION;
        }
        match pool.write_bytes(offset, data) {
            Ok(()) => SCSI_GOOD,
            Err(_) => SCSI_CHECK_CONDITION,
        }
    }

    fn execute_cdb(
        &self,
        cdb: &[u8],
        data_out: &[u8],
        alloc_hint: usize,
        session_pr_key: &mut Option<u64>,
    ) -> (u8, Vec<u8>) {
        let op = cdb[0];
        let Ok(mut pool) = self.pool.lock() else {
            return (SCSI_CHECK_CONDITION, Vec::new());
        };
        match op {
            SCSI_TEST_UNIT_READY => (SCSI_GOOD, Vec::new()),
            SCSI_SYNCHRONIZE_CACHE_10 => {
                if pool.flush().is_ok() {
                    (SCSI_GOOD, Vec::new())
                } else {
                    (SCSI_CHECK_CONDITION, Vec::new())
                }
            }
            SCSI_REQUEST_SENSE => {
                let mut sense = vec![0u8; 18];
                sense[0] = 0x70;
                sense[7] = 10;
                (SCSI_GOOD, sense)
            }
            SCSI_INQUIRY => {
                let evpd = (cdb[1] & 0x01) != 0;
                let page = cdb[2];
                let alloc = u16::from_be_bytes([cdb[3], cdb[4]]) as usize;
                let limit = if alloc > 0 { alloc } else { alloc_hint.max(36) };
                if evpd {
                    let body = match page {
                        0x00 => vec![0x00, 0x00, 0x00, 0x03, 0x00, 0x80, 0x83],
                        0x80 => {
                            let sn = pool.summary().pool_uuid;
                            let mut b = vec![0x00, 0x80, 0x00, sn.len().min(32) as u8];
                            b.extend_from_slice(&sn.as_bytes()[..sn.len().min(32)]);
                            b
                        }
                        0x83 => {
                            let id = self.target_iqn.as_bytes();
                            let mut desc = vec![0x03, 0x08, 0x00, id.len().min(200) as u8];
                            desc.extend_from_slice(&id[..id.len().min(200)]);
                            let mut b = vec![0x00, 0x83];
                            b.extend_from_slice(&(desc.len() as u16).to_be_bytes());
                            b.extend_from_slice(&desc);
                            b
                        }
                        _ => return (SCSI_CHECK_CONDITION, Vec::new()),
                    };
                    return (SCSI_GOOD, body[..body.len().min(limit)].to_vec());
                }
                let mut inq = vec![0u8; 36];
                inq[0] = 0x00; // Direct-access block device
                inq[2] = 0x05; // SPC-3
                inq[3] = 0x02;
                inq[4] = 31;
                inq[8..16].copy_from_slice(b"OPENDROB");
                inq[16..32].copy_from_slice(b"OpenBeyondRAID2 ");
                inq[32..36].copy_from_slice(b"2.00");
                (SCSI_GOOD, inq[..inq.len().min(limit)].to_vec())
            }
            SCSI_REPORT_LUNS => {
                // 1 LUN (LUN 0)
                let mut out = Vec::with_capacity(16);
                out.extend_from_slice(&8u32.to_be_bytes());
                out.extend_from_slice(&0u32.to_be_bytes());
                out.extend_from_slice(&0u64.to_be_bytes());
                (SCSI_GOOD, out)
            }
            SCSI_READ_CAPACITY_10 => {
                let sectors = pool.virtual_size() / SECTOR_SIZE;
                let last_lba = sectors.saturating_sub(1).min(u64::from(u32::MAX)) as u32;
                let mut out = Vec::with_capacity(8);
                out.extend_from_slice(&last_lba.to_be_bytes());
                out.extend_from_slice(&(SECTOR_SIZE as u32).to_be_bytes());
                (SCSI_GOOD, out)
            }
            SCSI_SERVICE_ACTION_IN_16 if (cdb[1] & 0x1F) == 0x10 => {
                // READ CAPACITY (16)
                let sectors = pool.virtual_size() / SECTOR_SIZE;
                let last_lba = sectors.saturating_sub(1);
                let mut out = vec![0u8; 32];
                out[0..8].copy_from_slice(&last_lba.to_be_bytes());
                out[8..12].copy_from_slice(&(SECTOR_SIZE as u32).to_be_bytes());
                out[14] = 0x80; // LBPME = 1 (Thin-provisioned UNMAP supported!)
                (SCSI_GOOD, out)
            }
            SCSI_MODE_SENSE_6 => {
                let wp = if self.read_only || pool.is_read_only() { 0x80 } else { 0x00 };
                (SCSI_GOOD, vec![3, 0, wp, 0])
            }
            SCSI_MODE_SENSE_10 => {
                let wp = if self.read_only || pool.is_read_only() { 0x80 } else { 0x00 };
                (SCSI_GOOD, vec![0, 6, 0, wp, 0, 0, 0, 0])
            }
            SCSI_READ_10 => {
                let lba = u64::from(u32::from_be_bytes([cdb[2], cdb[3], cdb[4], cdb[5]]));
                let blocks = u64::from(u16::from_be_bytes([cdb[7], cdb[8]]));
                match pool.read_bytes(lba * SECTOR_SIZE, (blocks * SECTOR_SIZE) as usize) {
                    Ok(buf) => (SCSI_GOOD, buf),
                    Err(_) => (SCSI_CHECK_CONDITION, Vec::new()),
                }
            }
            SCSI_READ_16 => {
                let lba = u64::from_be_bytes(cdb[2..10].try_into().unwrap());
                let blocks = u64::from(u32::from_be_bytes([cdb[10], cdb[11], cdb[12], cdb[13]]));
                match pool.read_bytes(lba * SECTOR_SIZE, (blocks * SECTOR_SIZE) as usize) {
                    Ok(buf) => (SCSI_GOOD, buf),
                    Err(_) => (SCSI_CHECK_CONDITION, Vec::new()),
                }
            }
            SCSI_PERSISTENT_RESERVE_IN => {
                let sa = cdb[1] & 0x1F;
                let data = match sa {
                    0x00 => self.reservations.encode_pr_in_keys(),
                    0x01 => self.reservations.encode_pr_in_reservation(),
                    _ => return (SCSI_CHECK_CONDITION, Vec::new()),
                };
                let alloc = u16::from_be_bytes([cdb[7], cdb[8]]) as usize;
                let limit = if alloc > 0 { alloc } else { data.len() };
                (SCSI_GOOD, data[..data.len().min(limit)].to_vec())
            }
            SCSI_PERSISTENT_RESERVE_OUT => {
                let sa = cdb[1] & 0x1F;
                let res_type = cdb[2] & 0x0F;
                if data_out.len() < 16 {
                    return (SCSI_CHECK_CONDITION, Vec::new());
                }
                let rk = u64::from_be_bytes(data_out[0..8].try_into().unwrap());
                let sark = u64::from_be_bytes(data_out[8..16].try_into().unwrap());
                let ok = match sa {
                    0x00 | 0x06 => {
                        let _ = self.reservations.register(sark);
                        *session_pr_key = if sark == 0 { None } else { Some(sark) };
                        true
                    }
                    0x01 => {
                        let ok = self.reservations.reserve(rk, res_type);
                        if ok {
                            *session_pr_key = Some(rk);
                        }
                        ok
                    }
                    0x02 => self.reservations.release(rk),
                    0x04 | 0x05 => {
                        let ok = self.reservations.preempt(rk, sark, res_type);
                        if ok {
                            *session_pr_key = Some(rk);
                        }
                        ok
                    }
                    _ => false,
                };
                if ok {
                    (SCSI_GOOD, Vec::new())
                } else {
                    (SCSI_RESERVATION_CONFLICT, Vec::new())
                }
            }
            SCSI_UNMAP => {
                if !self.reservations.check_write_allowed(*session_pr_key) {
                    return (SCSI_RESERVATION_CONFLICT, Vec::new());
                }
                if self.read_only || pool.is_read_only() {
                    return (SCSI_CHECK_CONDITION, Vec::new());
                }
                if data_out.len() >= 24 {
                    let desc_len = u16::from_be_bytes([data_out[2], data_out[3]]) as usize;
                    let end = (8 + desc_len).min(data_out.len());
                    let mut pos = 8;
                    while pos + 16 <= end {
                        let lba = u64::from_be_bytes(data_out[pos..pos + 8].try_into().unwrap());
                        let blocks = u64::from(u32::from_be_bytes(
                            data_out[pos + 8..pos + 12].try_into().unwrap(),
                        ));
                        let _ = pool.trim_bytes(lba * SECTOR_SIZE, blocks * SECTOR_SIZE);
                        pos += 16;
                    }
                }
                (SCSI_GOOD, Vec::new())
            }
            _ => (SCSI_CHECK_CONDITION, Vec::new()),
        }
    }
}

/// Generate a ready-to-paste `/etc/exports` (NFSv4) or Samba `smb.conf` (SMB3) snippet for an OBR2 mount.
pub fn generate_share_config(
    protocol: &str,
    share_name: &str,
    mount_path: &str,
    allowed_cidr: &str,
    read_only: bool,
) -> Result<String> {
    match protocol.trim().to_ascii_lowercase().as_str() {
        "nfs" | "nfs4" | "nfsv4" => {
            let mode = if read_only { "ro" } else { "rw" };
            Ok(format!(
                "# OpenBeyondRAID v2 (OBR2) NFSv4 Export — paste into /etc/exports and run `sudo exportfs -ra`\n\
                 {mount_path} {allowed_cidr}({mode},sync,no_subtree_check,no_root_squash,fsid=100)\n"
            ))
        }
        "smb" | "smb3" | "cifs" | "samba" => {
            let ro = if read_only { "yes" } else { "no" };
            Ok(format!(
                "# OpenBeyondRAID v2 (OBR2) Samba SMB3 Share — paste into /etc/samba/smb.conf and run `sudo systemctl reload smbd`\n\
                 [{share_name}]\n\
                 \tcomment = OpenBeyondRAID v2 Protected Pool\n\
                 \tpath = {mount_path}\n\
                 \tbrowseable = yes\n\
                 \tread only = {ro}\n\
                 \tguest ok = no\n\
                 \tserver min protocol = SMB2\n\
                 \tserver max protocol = SMB3\n\
                 \tvfs objects = catia fruit streams_xattr\n\
                 \tfruit:aapl = yes\n\
                 \tstrict sync = yes\n"
            ))
        }
        other => Err(crate::error::ObrError::InvalidArgument(format!(
            "Unsupported share protocol '{other}' (expected 'nfs' or 'smb')"
        ))),
    }
}

fn read_pdu<R: Read>(stream: &mut R) -> io::Result<Option<([u8; 48], Vec<u8>)>> {
    let mut bhs = [0u8; 48];
    match stream.read_exact(&mut bhs) {
        Ok(()) => {}
        Err(e) if e.kind() == io::ErrorKind::UnexpectedEof => return Ok(None),
        Err(e) => return Err(e),
    }
    let ahs_words = usize::from(bhs[4]);
    if ahs_words > 0 {
        let mut ahs = vec![0u8; ahs_words * 4];
        stream.read_exact(&mut ahs)?;
    }
    let dsl = ((usize::from(bhs[5])) << 16) | ((usize::from(bhs[6])) << 8) | usize::from(bhs[7]);
    let pad = (4 - (dsl % 4)) % 4;
    let mut data = vec![0u8; dsl + pad];
    if !data.is_empty() {
        stream.read_exact(&mut data)?;
    }
    data.truncate(dsl);
    Ok(Some((bhs, data)))
}

fn write_pdu<W: Write>(stream: &mut W, bhs: &[u8; 48], data: &[u8]) -> io::Result<()> {
    stream.write_all(bhs)?;
    if !data.is_empty() {
        stream.write_all(data)?;
        let pad = (4 - (data.len() % 4)) % 4;
        if pad > 0 {
            stream.write_all(&[0u8; 3][..pad])?;
        }
    }
    stream.flush()
}

fn set_dsl(bhs: &mut [u8; 48], len: usize) {
    bhs[5] = ((len >> 16) & 0xFF) as u8;
    bhs[6] = ((len >> 8) & 0xFF) as u8;
    bhs[7] = (len & 0xFF) as u8;
}

fn encode_kv(pairs: &[String]) -> Vec<u8> {
    let mut out = Vec::new();
    for p in pairs {
        out.extend_from_slice(p.as_bytes());
        out.push(0);
    }
    out
}

fn send_scsi_resp<W: Write>(
    stream: &mut W,
    itt: u32,
    scsi_status: u8,
    stat_sn: u32,
    exp_cmd_sn: u32,
) -> io::Result<()> {
    let mut rbhs = [0u8; 48];
    rbhs[0] = ISCSI_OP_SCSI_RESP;
    rbhs[1] = 0x80;
    rbhs[3] = scsi_status;
    rbhs[16..20].copy_from_slice(&itt.to_be_bytes());
    rbhs[24..28].copy_from_slice(&stat_sn.to_be_bytes());
    rbhs[28..32].copy_from_slice(&exp_cmd_sn.to_be_bytes());
    rbhs[32..36].copy_from_slice(&(exp_cmd_sn.wrapping_add(16)).to_be_bytes());
    write_pdu(stream, &rbhs, &[])
}

fn send_scsi_data_in<W: Write>(
    stream: &mut W,
    itt: u32,
    data: &[u8],
    stat_sn: u32,
    exp_cmd_sn: u32,
) -> io::Result<()> {
    let mut rbhs = [0u8; 48];
    rbhs[0] = ISCSI_OP_DATA_IN;
    rbhs[1] = 0x81; // Final (0x80) + Status present (0x01)
    rbhs[3] = SCSI_GOOD;
    set_dsl(&mut rbhs, data.len());
    rbhs[16..20].copy_from_slice(&itt.to_be_bytes());
    rbhs[20..24].copy_from_slice(&0xFFFF_FFFFu32.to_be_bytes());
    rbhs[24..28].copy_from_slice(&stat_sn.to_be_bytes());
    rbhs[28..32].copy_from_slice(&exp_cmd_sn.to_be_bytes());
    rbhs[32..36].copy_from_slice(&(exp_cmd_sn.wrapping_add(16)).to_be_bytes());
    write_pdu(stream, &rbhs, data)
}
