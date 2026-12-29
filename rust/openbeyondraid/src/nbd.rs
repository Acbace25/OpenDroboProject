//! Hardened fixed-newstyle Read/Write NBD server serving any `BlockPool` (`OBR1` or `OBR2`).

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::{Arc, Mutex};

use crate::block_pool::BlockPool;
use crate::error::{ObrError, Result};

pub const NBDMAGIC: u64 = 0x4E42_444D_4147_4943;
pub const IHAVEOPT: u64 = 0x4948_4156_454F_5054;
pub const NBD_FLAG_FIXED_NEWSTYLE: u16 = 1 << 0;
pub const NBD_FLAG_NO_ZEROES: u16 = 1 << 1;

pub const NBD_OPT_EXPORT_NAME: u32 = 1;
pub const NBD_OPT_ABORT: u32 = 2;
pub const NBD_OPT_LIST: u32 = 3;
pub const NBD_OPT_INFO: u32 = 6;
pub const NBD_OPT_GO: u32 = 7;

pub const NBD_REP_MAGIC: u64 = 0x0003_E889_0455_65A9;
pub const NBD_REP_ACK: u32 = 1;
pub const NBD_REP_SERVER: u32 = 2;
pub const NBD_REP_INFO: u32 = 3;
pub const NBD_REP_ERR_UNSUP: u32 = (1 << 31) | 1;
pub const NBD_REP_ERR_INVALID: u32 = (1 << 31) | 3;
pub const NBD_REP_ERR_UNKNOWN: u32 = (1 << 31) | 6;

pub const NBD_INFO_EXPORT: u16 = 0;
pub const NBD_INFO_NAME: u16 = 1;
pub const NBD_INFO_BLOCK_SIZE: u16 = 3;

pub const NBD_FLAG_HAS_FLAGS: u16 = 1 << 0;
pub const NBD_FLAG_READ_ONLY: u16 = 1 << 1;
pub const NBD_FLAG_SEND_FLUSH: u16 = 1 << 2;
pub const NBD_FLAG_SEND_FUA: u16 = 1 << 3;
pub const NBD_FLAG_SEND_TRIM: u16 = 1 << 5;
pub const NBD_FLAG_SEND_WRITE_ZEROES: u16 = 1 << 6;

pub const NBD_REQUEST_MAGIC: u32 = 0x2560_9513;
pub const NBD_SIMPLE_REPLY_MAGIC: u32 = 0x6744_6698;

pub const NBD_CMD_READ: u16 = 0;
pub const NBD_CMD_WRITE: u16 = 1;
pub const NBD_CMD_DISC: u16 = 2;
pub const NBD_CMD_FLUSH: u16 = 3;
pub const NBD_CMD_TRIM: u16 = 4;
pub const NBD_CMD_WRITE_ZEROES: u16 = 6;

pub const NBD_CMD_FLAG_FUA: u16 = 1 << 0;
pub const NBD_CMD_FLAG_NO_HOLE: u16 = 1 << 1;

pub const NBD_OK: u32 = 0;
pub const NBD_EPERM: u32 = 1;
pub const NBD_EIO: u32 = 5;
pub const NBD_EINVAL: u32 = 22;
pub const NBD_ENOSPC: u32 = 28;

pub const MAX_IO_CHUNK: u32 = 16 * 1024 * 1024;
const MAX_OPT_LEN: u32 = 64 * 1024;

/// NBD protocol handler over any `Read`/`Write` stream (works in-memory for tests or over TCP).
pub struct NbdServer<P: BlockPool> {
    pool: Arc<Mutex<P>>,
    export_name: String,
    read_only: bool,
}

impl<P: BlockPool> Clone for NbdServer<P> {
    fn clone(&self) -> Self {
        Self {
            pool: Arc::clone(&self.pool),
            export_name: self.export_name.clone(),
            read_only: self.read_only,
        }
    }
}

impl<P: BlockPool + 'static> NbdServer<P> {
    pub fn new(pool: Arc<Mutex<P>>, export_name: impl Into<String>, read_only: bool) -> Self {
        Self {
            pool,
            export_name: export_name.into(),
            read_only,
        }
    }

    fn effective_read_only(&self) -> bool {
        self.read_only
            || self
                .pool
                .lock()
                .unwrap_or_else(|e| e.into_inner())
                .is_read_only()
    }

    fn transmission_flags(&self) -> u16 {
        let mut flags = NBD_FLAG_HAS_FLAGS;
        if self.effective_read_only() {
            flags |= NBD_FLAG_READ_ONLY;
        } else {
            flags |= NBD_FLAG_SEND_FLUSH
                | NBD_FLAG_SEND_FUA
                | NBD_FLAG_SEND_TRIM
                | NBD_FLAG_SEND_WRITE_ZEROES;
        }
        flags
    }

    /// Run a single NBD client session over `(reader, writer)`.
    pub fn handle_stream<R: Read, W: Write>(&self, mut r: R, mut w: W) -> Result<()> {
        // 1. Server greeting
        let hflags: u16 = NBD_FLAG_FIXED_NEWSTYLE | NBD_FLAG_NO_ZEROES;
        let mut greet = [0u8; 18];
        greet[0..8].copy_from_slice(&NBDMAGIC.to_be_bytes());
        greet[8..16].copy_from_slice(&IHAVEOPT.to_be_bytes());
        greet[16..18].copy_from_slice(&hflags.to_be_bytes());
        w.write_all(&greet)?;
        w.flush()?;

        let mut cflags_buf = [0u8; 4];
        if r.read_exact(&mut cflags_buf).is_err() {
            return Ok(());
        }
        let client_flags = u32::from_be_bytes(cflags_buf);
        let no_zeroes = (client_flags & u32::from(NBD_FLAG_NO_ZEROES)) != 0;

        // 2. Option negotiation loop
        loop {
            let mut ohdr = [0u8; 16];
            if r.read_exact(&mut ohdr).is_err() {
                return Ok(());
            }
            let magic = u64::from_be_bytes(ohdr[0..8].try_into().unwrap());
            let opt = u32::from_be_bytes(ohdr[8..12].try_into().unwrap());
            let olen = u32::from_be_bytes(ohdr[12..16].try_into().unwrap());
            if magic != IHAVEOPT || olen > MAX_OPT_LEN {
                return Ok(());
            }
            let mut payload = vec![0u8; olen as usize];
            if olen > 0 && r.read_exact(&mut payload).is_err() {
                return Ok(());
            }

            match opt {
                NBD_OPT_ABORT => {
                    send_opt_reply(&mut w, opt, NBD_REP_ACK, &[])?;
                    return Ok(());
                }
                NBD_OPT_LIST => {
                    let ename = self.export_name.as_bytes();
                    let mut body = Vec::with_capacity(4 + ename.len());
                    body.extend_from_slice(&(ename.len() as u32).to_be_bytes());
                    body.extend_from_slice(ename);
                    send_opt_reply(&mut w, opt, NBD_REP_SERVER, &body)?;
                    send_opt_reply(&mut w, opt, NBD_REP_ACK, &[])?;
                }
                NBD_OPT_EXPORT_NAME => {
                    let name = String::from_utf8_lossy(&payload);
                    if !name.is_empty() && name != self.export_name {
                        return Ok(());
                    }
                    let vsize = self
                        .pool
                        .lock()
                        .unwrap_or_else(|e| e.into_inner())
                        .virtual_size();
                    let mut reply = Vec::with_capacity(10 + if no_zeroes { 0 } else { 124 });
                    reply.extend_from_slice(&vsize.to_be_bytes());
                    reply.extend_from_slice(&self.transmission_flags().to_be_bytes());
                    if !no_zeroes {
                        reply.resize(reply.len() + 124, 0);
                    }
                    w.write_all(&reply)?;
                    w.flush()?;
                    break;
                }
                NBD_OPT_INFO | NBD_OPT_GO => {
                    if payload.len() < 6 {
                        send_opt_reply(&mut w, opt, NBD_REP_ERR_INVALID, &[])?;
                        continue;
                    }
                    let nlen = u32::from_be_bytes(payload[0..4].try_into().unwrap()) as usize;
                    if 4 + nlen + 2 > payload.len() {
                        send_opt_reply(&mut w, opt, NBD_REP_ERR_INVALID, &[])?;
                        continue;
                    }
                    let name = String::from_utf8_lossy(&payload[4..4 + nlen]);
                    if !name.is_empty() && name != self.export_name {
                        send_opt_reply(&mut w, opt, NBD_REP_ERR_UNKNOWN, &[])?;
                        continue;
                    }
                    let (vsize, bs) = {
                        let p = self.pool.lock().unwrap_or_else(|e| e.into_inner());
                        (p.virtual_size(), p.block_size())
                    };
                    let mut exp_info = [0u8; 12];
                    exp_info[0..2].copy_from_slice(&NBD_INFO_EXPORT.to_be_bytes());
                    exp_info[2..10].copy_from_slice(&vsize.to_be_bytes());
                    exp_info[10..12].copy_from_slice(&self.transmission_flags().to_be_bytes());
                    send_opt_reply(&mut w, opt, NBD_REP_INFO, &exp_info)?;

                    let mut name_info = Vec::with_capacity(2 + self.export_name.len());
                    name_info.extend_from_slice(&NBD_INFO_NAME.to_be_bytes());
                    name_info.extend_from_slice(self.export_name.as_bytes());
                    send_opt_reply(&mut w, opt, NBD_REP_INFO, &name_info)?;

                    let mut bs_info = [0u8; 14];
                    bs_info[0..2].copy_from_slice(&NBD_INFO_BLOCK_SIZE.to_be_bytes());
                    bs_info[2..6].copy_from_slice(&512u32.to_be_bytes());
                    bs_info[6..10].copy_from_slice(&bs.to_be_bytes());
                    bs_info[10..14].copy_from_slice(&MAX_IO_CHUNK.to_be_bytes());
                    send_opt_reply(&mut w, opt, NBD_REP_INFO, &bs_info)?;

                    send_opt_reply(&mut w, opt, NBD_REP_ACK, &[])?;
                    if opt == NBD_OPT_GO {
                        break;
                    }
                }
                _ => {
                    send_opt_reply(&mut w, opt, NBD_REP_ERR_UNSUP, &[])?;
                }
            }
        }

        // 3. Transmission phase
        loop {
            let mut rhdr = [0u8; 28];
            if r.read_exact(&mut rhdr).is_err() {
                break;
            }
            let magic = u32::from_be_bytes(rhdr[0..4].try_into().unwrap());
            let cflags = u16::from_be_bytes(rhdr[4..6].try_into().unwrap());
            let cmd = u16::from_be_bytes(rhdr[6..8].try_into().unwrap());
            let handle = u64::from_be_bytes(rhdr[8..16].try_into().unwrap());
            let offset = u64::from_be_bytes(rhdr[16..24].try_into().unwrap());
            let length = u32::from_be_bytes(rhdr[24..28].try_into().unwrap());
            if magic != NBD_REQUEST_MAGIC {
                break;
            }

            if cmd == NBD_CMD_DISC {
                if !self.effective_read_only() {
                    let _ = self.pool.lock().unwrap_or_else(|e| e.into_inner()).flush();
                }
                break;
            }

            // Always drain WRITE payload to keep TCP stream framed even if we reject the command!
            let write_buf = if cmd == NBD_CMD_WRITE {
                if length > MAX_IO_CHUNK {
                    break;
                }
                let mut buf = vec![0u8; length as usize];
                if length > 0 && r.read_exact(&mut buf).is_err() {
                    break;
                }
                Some(buf)
            } else {
                None
            };

            let ro = self.effective_read_only();
            // Compute the reply while holding the pool lock, then drop the lock BEFORE socket I/O!
            let (err_code, reply_data): (u32, Vec<u8>) = {
                let mut pool = self.pool.lock().unwrap_or_else(|e| e.into_inner());
                let vsize = pool.virtual_size();
                match cmd {
                    NBD_CMD_READ => {
                        if length > MAX_IO_CHUNK
                            || offset.checked_add(u64::from(length)).map_or(true, |e| e > vsize)
                        {
                            (NBD_EINVAL, Vec::new())
                        } else {
                            match pool.read_bytes(offset, length as usize) {
                                Ok(data) => (NBD_OK, data),
                                Err(e) => (map_error(&e), Vec::new()),
                            }
                        }
                    }
                    NBD_CMD_WRITE => {
                        if ro {
                            (NBD_EPERM, Vec::new())
                        } else if offset
                            .checked_add(u64::from(length))
                            .map_or(true, |e| e > vsize)
                        {
                            (NBD_ENOSPC, Vec::new())
                        } else {
                            let data = write_buf.as_deref().unwrap_or(&[]);
                            let res = pool.write_bytes(offset, data).and_then(|()| {
                                if (cflags & NBD_CMD_FLAG_FUA) != 0 {
                                    pool.flush()
                                } else {
                                    Ok(())
                                }
                            });
                            match res {
                                Ok(()) => (NBD_OK, Vec::new()),
                                Err(e) => (map_error(&e), Vec::new()),
                            }
                        }
                    }
                    NBD_CMD_FLUSH => {
                        if ro {
                            (NBD_EPERM, Vec::new())
                        } else if offset != 0 || length != 0 {
                            (NBD_EINVAL, Vec::new())
                        } else {
                            match pool.flush() {
                                Ok(()) => (NBD_OK, Vec::new()),
                                Err(e) => (map_error(&e), Vec::new()),
                            }
                        }
                    }
                    NBD_CMD_TRIM => {
                        // Per NBD spec & Linux nbd.ko, TRIM has no payload and may exceed MAX_IO_CHUNK.
                        if ro {
                            (NBD_EPERM, Vec::new())
                        } else if length == 0
                            || offset
                                .checked_add(u64::from(length))
                                .map_or(true, |e| e > vsize)
                        {
                            (NBD_EINVAL, Vec::new())
                        } else {
                            let res = pool.trim_bytes(offset, u64::from(length)).and_then(|_| {
                                if (cflags & NBD_CMD_FLAG_FUA) != 0 {
                                    pool.flush()
                                } else {
                                    Ok(())
                                }
                            });
                            match res {
                                Ok(()) => (NBD_OK, Vec::new()),
                                Err(e) => (map_error(&e), Vec::new()),
                            }
                        }
                    }
                    NBD_CMD_WRITE_ZEROES => {
                        if ro {
                            (NBD_EPERM, Vec::new())
                        } else if length == 0
                            || length > MAX_IO_CHUNK
                            || offset
                                .checked_add(u64::from(length))
                                .map_or(true, |e| e > vsize)
                        {
                            (NBD_EINVAL, Vec::new())
                        } else {
                            let no_hole = (cflags & NBD_CMD_FLAG_NO_HOLE) != 0;
                            let bs = u64::from(pool.block_size());
                            let res = if !no_hole
                                && (offset % bs == 0)
                                && (u64::from(length) % bs == 0)
                            {
                                pool.trim_bytes(offset, u64::from(length)).map(|_| ())
                            } else {
                                let zeros = vec![0u8; length as usize];
                                pool.write_bytes(offset, &zeros)
                            }
                            .and_then(|()| {
                                if (cflags & NBD_CMD_FLAG_FUA) != 0 {
                                    pool.flush()
                                } else {
                                    Ok(())
                                }
                            });
                            match res {
                                Ok(()) => (NBD_OK, Vec::new()),
                                Err(e) => (map_error(&e), Vec::new()),
                            }
                        }
                    }
                    _ => (NBD_EINVAL, Vec::new()),
                }
            };
            send_simple_reply(&mut w, err_code, handle, &reply_data)?;
        }
        Ok(())
    }

    fn handle_tcp_client(&self, stream: TcpStream) -> Result<()> {
        let reader = stream.try_clone()?;
        self.handle_stream(reader, stream)
    }
}

impl<P: BlockPool + Send + 'static> NbdServer<P> {
    /// Listen on `addr` (e.g. `"127.0.0.1:10810"`) and serve concurrent NBD clients over TCP.
    pub fn serve_tcp(&self, addr: &str) -> Result<()> {
        let listener = TcpListener::bind(addr)?;
        for incoming in listener.incoming() {
            if let Ok(stream) = incoming {
                let _ = stream.set_nodelay(true);
                let worker = self.clone();
                std::thread::spawn(move || {
                    let _ = worker.handle_tcp_client(stream);
                });
            }
        }
        Ok(())
    }
}

fn send_opt_reply<W: Write>(w: &mut W, opt: u32, rep_type: u32, data: &[u8]) -> Result<()> {
    let mut hdr = [0u8; 20];
    hdr[0..8].copy_from_slice(&NBD_REP_MAGIC.to_be_bytes());
    hdr[8..12].copy_from_slice(&opt.to_be_bytes());
    hdr[12..16].copy_from_slice(&rep_type.to_be_bytes());
    hdr[16..20].copy_from_slice(&(data.len() as u32).to_be_bytes());
    w.write_all(&hdr)?;
    if !data.is_empty() {
        w.write_all(data)?;
    }
    w.flush()?;
    Ok(())
}

fn send_simple_reply<W: Write>(w: &mut W, error: u32, handle: u64, data: &[u8]) -> Result<()> {
    let mut hdr = [0u8; 16];
    hdr[0..4].copy_from_slice(&NBD_SIMPLE_REPLY_MAGIC.to_be_bytes());
    hdr[4..8].copy_from_slice(&error.to_be_bytes());
    hdr[8..16].copy_from_slice(&handle.to_be_bytes());
    w.write_all(&hdr)?;
    if !data.is_empty() {
        w.write_all(data)?;
    }
    w.flush()?;
    Ok(())
}

fn map_error(err: &ObrError) -> u32 {
    match err {
        ObrError::NoSpace(_) => NBD_ENOSPC,
        ObrError::InvalidArgument(_) | ObrError::MultiBlockOverlap { .. } => NBD_EINVAL,
        ObrError::ReadOnly(_) | ObrError::PolicyBlocked(_) => NBD_EPERM,
        ObrError::AmbiguousCommit(_) | ObrError::Closed(_) => NBD_EIO,
        _ => NBD_EIO,
    }
}
