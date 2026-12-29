//! Linux descriptor-relative filesystem primitives. No pathname-following fallback exists.
use crate::error::{Result, RuntimeImageError};
use sha2::{Digest, Sha256};
use std::{
    collections::HashSet,
    ffi::{CStr, CString},
    fs::File,
    io::{Read, Write},
    os::fd::{AsRawFd, FromRawFd, OwnedFd, RawFd},
};

const MAX_ROOTFS_BYTES: u64 = 4 * 1024 * 1024 * 1024;

// Linux/Android O_PATH: obtain directory descriptors without read access.
const O_PATH_FLAG: libc::c_int = 0o10000000;

#[inline]
fn is_dir(mode: libc::mode_t) -> bool {
    mode & libc::S_IFMT == libc::S_IFDIR
}

#[inline]
fn is_regular(mode: libc::mode_t) -> bool {
    mode & libc::S_IFMT == libc::S_IFREG
}

fn cstring(s: &str) -> Result<CString> {
    CString::new(s).map_err(|_| RuntimeImageError::Invalid("path contains NUL".into()))
}

fn dup_fd(fd: RawFd) -> Result<OwnedFd> {
    let n = unsafe { libc::fcntl(fd, libc::F_DUPFD_CLOEXEC, 3) };
    if n < 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    Ok(unsafe { OwnedFd::from_raw_fd(n) })
}

pub fn open_absolute_dir(path: &str) -> Result<OwnedFd> {
    if !path.starts_with('/') {
        return Err(RuntimeImageError::Invalid(
            "directory path must be absolute".into(),
        ));
    }

    let parts: Vec<&str> = path.split('/').filter(|part| !part.is_empty()).collect();

    if parts.iter().any(|part| *part == "." || *part == "..") {
        return Err(RuntimeImageError::Invalid(
            "dot path components are prohibited".into(),
        ));
    }

    let root = unsafe {
        libc::open(
            c"/".as_ptr(),
            O_PATH_FLAG | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW,
        )
    };

    if root < 0 {
        return Err(std::io::Error::last_os_error().into());
    }

    let mut current = unsafe { OwnedFd::from_raw_fd(root) };

    if parts.is_empty() {
        let readable = unsafe {
            libc::openat(
                current.as_raw_fd(),
                c".".as_ptr(),
                libc::O_RDONLY | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW,
            )
        };

        if readable < 0 {
            return Err(std::io::Error::last_os_error().into());
        }

        let readable_fd = unsafe { OwnedFd::from_raw_fd(readable) };

        let mut st: libc::stat = unsafe { std::mem::zeroed() };

        if unsafe { libc::fstat(readable_fd.as_raw_fd(), &mut st) } != 0 {
            return Err(std::io::Error::last_os_error().into());
        }

        if !is_dir(st.st_mode) {
            return Err(RuntimeImageError::Invalid(
                "target is not a directory".into(),
            ));
        }

        return Ok(readable_fd);
    }

    for (index, part) in parts.iter().enumerate() {
        let name = cstring(part)?;

        let is_final = index + 1 == parts.len();

        let flags = if is_final {
            libc::O_RDONLY | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW
        } else {
            O_PATH_FLAG | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW
        };

        let next = unsafe { libc::openat(current.as_raw_fd(), name.as_ptr(), flags) };

        if next < 0 {
            return Err(std::io::Error::last_os_error().into());
        }

        let next_fd = unsafe { OwnedFd::from_raw_fd(next) };

        let mut st: libc::stat = unsafe { std::mem::zeroed() };

        if unsafe { libc::fstat(next_fd.as_raw_fd(), &mut st) } != 0 {
            return Err(std::io::Error::last_os_error().into());
        }

        if !is_dir(st.st_mode) {
            return Err(RuntimeImageError::Invalid(
                "path component is not a directory".into(),
            ));
        }

        current = next_fd;
    }

    Ok(current)
}

fn stat_at(dir: RawFd, name: &CStr) -> Result<libc::stat> {
    let mut st: libc::stat = unsafe { std::mem::zeroed() };
    let rc = unsafe { libc::fstatat(dir, name.as_ptr(), &mut st, libc::AT_SYMLINK_NOFOLLOW) };
    if rc != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    Ok(st)
}

fn names(dirfd: RawFd) -> Result<Vec<CString>> {
    // dup(2)/F_DUPFD shares the directory stream offset with the original FD.
    // Open "." relative to dirfd to obtain an independent open file description.
    let scan_fd = unsafe {
        libc::openat(
            dirfd,
            c".".as_ptr(),
            libc::O_RDONLY | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW,
        )
    };
    if scan_fd < 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    let raw = unsafe { libc::fdopendir(scan_fd) };
    if raw.is_null() {
        let error = std::io::Error::last_os_error();
        unsafe {
            libc::close(scan_fd);
        }
        return Err(error.into());
    }
    let mut out = Vec::new();
    loop {
        #[cfg(target_os = "linux")]
        unsafe {
            *libc::__errno_location() = 0;
        }
        #[cfg(target_os = "android")]
        unsafe {
            *libc::__errno() = 0;
        }
        let ent = unsafe { libc::readdir(raw) };
        if ent.is_null() {
            #[cfg(target_os = "linux")]
            let errno = unsafe { *libc::__errno_location() };
            #[cfg(target_os = "android")]
            let errno = unsafe { *libc::__errno() };
            unsafe {
                libc::closedir(raw);
            }
            if errno != 0 {
                return Err(std::io::Error::from_raw_os_error(errno).into());
            }
            break;
        }
        let name = unsafe { CStr::from_ptr((*ent).d_name.as_ptr()) };
        if name.to_bytes() == b"." || name.to_bytes() == b".." {
            continue;
        }
        if out.len() >= 100_000 {
            unsafe {
                libc::closedir(raw);
            }
            return Err(RuntimeImageError::Invalid(
                "directory entry count limit exceeded".into(),
            ));
        }
        out.push(
            CString::new(name.to_bytes())
                .map_err(|_| RuntimeImageError::Invalid("NUL in directory entry".into()))?,
        );
    }
    out.sort_by(|a, b| a.as_bytes().cmp(b.as_bytes()));
    Ok(out)
}

fn write_len(hash: &mut Sha256, n: u64) {
    hash.update(n.to_be_bytes());
}
fn hash_tree_inner(
    fd: RawFd,
    prefix: &str,
    hash: &mut Sha256,
    entries: &mut u64,
    bytes: &mut u64,
    max_entries: u64,
    max_bytes: u64,
    depth: u32,
    readonly_profile: bool,
    seen_dirs: &mut HashSet<(u64, u64)>,
) -> Result<()> {
    if depth > 128 {
        return Err(RuntimeImageError::Invalid(
            "rootfs directory depth limit exceeded".into(),
        ));
    }
    remember_directory(fd, seen_dirs)?;
    for name in names(fd)? {
        *entries += 1;
        if *entries > max_entries {
            return Err(RuntimeImageError::Invalid(
                "rootfs entry count limit exceeded".into(),
            ));
        }
        let text = name
            .to_str()
            .map_err(|_| RuntimeImageError::Invalid("non-UTF-8 path is prohibited".into()))?;
        let rel = if prefix.is_empty() {
            text.to_owned()
        } else {
            format!("{prefix}/{text}")
        };
        if rel.len() > 4096 {
            return Err(RuntimeImageError::Invalid(
                "rootfs path length limit exceeded".into(),
            ));
        }
        let st = stat_at(fd, &name)?;
        if st.st_mode & (libc::S_ISUID | libc::S_ISGID) as u32 != 0 {
            return Err(RuntimeImageError::Invalid(format!(
                "setuid/setgid object rejected: {rel}"
            )));
        }
        if is_regular(st.st_mode) {
            reject_noncanonical_regular_file(&st, &rel)?;
        }
        if readonly_profile {
            let expected_mode = if is_dir(st.st_mode) {
                0o555
            } else if is_regular(st.st_mode) && st.st_mode & 0o111 != 0 {
                0o555
            } else {
                0o444
            };
            if st.st_uid != effective_uid()
                || st.st_gid != effective_gid()
                || (st.st_mode as u32 & 0o7777) != expected_mode
            {
                return Err(RuntimeImageError::Integrity(format!(
                    "published object ownership or immutable mode changed: {rel}"
                )));
            }
        }
        hash.update([if is_dir(st.st_mode) {
            b'D'
        } else if is_regular(st.st_mode) {
            b'F'
        } else {
            b'X'
        }]);
        write_len(hash, rel.len() as u64);
        hash.update(rel.as_bytes());
        if is_dir(st.st_mode) {
            let child = unsafe {
                libc::openat(
                    fd,
                    name.as_ptr(),
                    libc::O_RDONLY | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW,
                )
            };
            if child < 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            let child = unsafe { OwnedFd::from_raw_fd(child) };
            let mut opened_dir: libc::stat = unsafe { std::mem::zeroed() };
            if unsafe { libc::fstat(child.as_raw_fd(), &mut opened_dir) } != 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            let after = stat_at(fd, &name)?;
            if opened_dir.st_dev != st.st_dev
                || opened_dir.st_ino != st.st_ino
                || after.st_dev != st.st_dev
                || after.st_ino != st.st_ino
                || !is_dir(opened_dir.st_mode)
                || !is_dir(after.st_mode)
            {
                return Err(RuntimeImageError::Integrity(format!(
                    "directory changed during traversal: {rel}"
                )));
            }
            hash_tree_inner(
                child.as_raw_fd(),
                &rel,
                hash,
                entries,
                bytes,
                max_entries,
                max_bytes,
                depth + 1,
                readonly_profile,
                seen_dirs,
            )?;
        } else if is_regular(st.st_mode) {
            if st.st_nlink != 1 {
                return Err(RuntimeImageError::Invalid(format!(
                    "hard-linked file rejected: {rel}"
                )));
            }
            if st.st_size < 0 {
                return Err(RuntimeImageError::Invalid(format!(
                    "negative file size: {rel}"
                )));
            }
            *bytes = bytes
                .checked_add(st.st_size as u64)
                .ok_or_else(|| RuntimeImageError::Invalid("rootfs size overflow".into()))?;
            if *bytes > max_bytes {
                return Err(RuntimeImageError::Invalid(
                    "rootfs byte limit exceeded".into(),
                ));
            }
            let file = unsafe {
                libc::openat(
                    fd,
                    name.as_ptr(),
                    libc::O_RDONLY | libc::O_CLOEXEC | libc::O_NOFOLLOW | libc::O_NONBLOCK,
                )
            };
            if file < 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            let file = unsafe { OwnedFd::from_raw_fd(file) };
            let mut opened: libc::stat = unsafe { std::mem::zeroed() };
            if unsafe { libc::fstat(file.as_raw_fd(), &mut opened) } != 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            if opened.st_dev != st.st_dev
                || opened.st_ino != st.st_ino
                || !is_regular(opened.st_mode)
                || opened.st_nlink != 1
            {
                return Err(RuntimeImageError::Integrity(format!(
                    "file identity changed: {rel}"
                )));
            }
            if opened.st_mode & (libc::S_ISUID | libc::S_ISGID | libc::S_ISVTX) as u32 != 0 {
                return Err(RuntimeImageError::Integrity(format!(
                    "file privilege bits changed during hash: {rel}"
                )));
            }
            reject_noncanonical_regular_file(&opened, &rel)?;
            write_len(hash, opened.st_mode as u64 & 0o111);
            let mut content = Sha256::new();
            let mut total = 0u64;
            let mut buf = [0u8; 65536];
            loop {
                let n = unsafe { libc::read(file.as_raw_fd(), buf.as_mut_ptr().cast(), buf.len()) };
                if n < 0 {
                    let e = std::io::Error::last_os_error();
                    if e.kind() == std::io::ErrorKind::Interrupted {
                        continue;
                    }
                    return Err(e.into());
                }
                if n == 0 {
                    break;
                }
                total = total
                    .checked_add(n as u64)
                    .ok_or_else(|| RuntimeImageError::Invalid("rootfs size overflow".into()))?;
                content.update(&buf[..n as usize]);
            }
            let mut final_st: libc::stat = unsafe { std::mem::zeroed() };
            if unsafe { libc::fstat(file.as_raw_fd(), &mut final_st) } != 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            if total != opened.st_size as u64
                || final_st.st_dev != opened.st_dev
                || final_st.st_ino != opened.st_ino
                || final_st.st_mode != opened.st_mode
                || final_st.st_nlink != opened.st_nlink
                || final_st.st_size != opened.st_size
                || final_st.st_mtime != opened.st_mtime
                || final_st.st_ctime != opened.st_ctime
            {
                return Err(RuntimeImageError::Integrity(format!(
                    "file changed while hashing: {rel}"
                )));
            }
            hash.update(total.to_be_bytes());
            hash.update(content.finalize());
        } else {
            return Err(RuntimeImageError::Invalid(format!(
                "unsupported filesystem object rejected: {rel}"
            )));
        }
    }
    Ok(())
}

pub fn hash_rootfs_fd(fd: RawFd, max_entries: u64, max_bytes: u64) -> Result<String> {
    hash_rootfs_profile(fd, max_entries, max_bytes, false)
}

pub fn hash_readonly_rootfs_fd(fd: RawFd, max_entries: u64, max_bytes: u64) -> Result<String> {
    hash_rootfs_profile(fd, max_entries, max_bytes, true)
}

fn hash_rootfs_profile(
    fd: RawFd,
    max_entries: u64,
    max_bytes: u64,
    readonly_profile: bool,
) -> Result<String> {
    let mut hash = Sha256::new();
    hash.update(b"ZEN-ROOTFS-V1\0");
    let mut entries = 0;
    let mut bytes = 0;
    let mut seen_dirs = HashSet::new();
    hash_tree_inner(
        fd,
        "",
        &mut hash,
        &mut entries,
        &mut bytes,
        max_entries,
        max_bytes,
        0,
        readonly_profile,
        &mut seen_dirs,
    )?;
    Ok(format!("{:x}", hash.finalize()))
}

pub fn read_regular_file_at(dir: RawFd, path: &str, max_bytes: usize) -> Result<Vec<u8>> {
    read_regular_file_at_mode(dir, path, max_bytes, false)
}

pub fn read_private_regular_file_at(dir: RawFd, path: &str, max_bytes: usize) -> Result<Vec<u8>> {
    read_regular_file_at_mode(dir, path, max_bytes, true)
}

fn read_regular_file_at_mode(
    dir: RawFd,
    path: &str,
    max_bytes: usize,
    private: bool,
) -> Result<Vec<u8>> {
    crate::manifest::validate_relative_path(path)?;
    let parts: Vec<&str> = path.split('/').collect();
    let mut current = dup_fd(dir)?;
    for part in &parts[..parts.len() - 1] {
        let n = cstring(part)?;
        let next = unsafe {
            libc::openat(
                current.as_raw_fd(),
                n.as_ptr(),
                libc::O_RDONLY | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW,
            )
        };
        if next < 0 {
            return Err(std::io::Error::last_os_error().into());
        }
        current = unsafe { OwnedFd::from_raw_fd(next) };
    }
    let name = cstring(parts[parts.len() - 1])?;
    let file = unsafe {
        libc::openat(
            current.as_raw_fd(),
            name.as_ptr(),
            libc::O_RDONLY | libc::O_CLOEXEC | libc::O_NOFOLLOW | libc::O_NONBLOCK,
        )
    };
    if file < 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    let file = unsafe { OwnedFd::from_raw_fd(file) };
    let mut st: libc::stat = unsafe { std::mem::zeroed() };
    if unsafe { libc::fstat(file.as_raw_fd(), &mut st) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    if !is_regular(st.st_mode)
        || st.st_nlink != 1
        || st.st_size < 0
        || st.st_size as usize > max_bytes
    {
        return Err(RuntimeImageError::Invalid(
            "manifest must be a bounded regular non-hardlinked file".into(),
        ));
    }
    let permissions = st.st_mode as u32 & 0o7777;
    if st.st_uid != effective_uid()
        || st.st_gid != effective_gid()
        || (if private {
            permissions != 0o400 && permissions != 0o600
        } else {
            permissions != 0o444
        })
    {
        return Err(RuntimeImageError::Integrity(
            "manifest ownership or permissions violate the selected trust profile".into(),
        ));
    }
    let mut out = Vec::with_capacity(st.st_size as usize);
    loop {
        let mut buf = [0u8; 8192];
        let n = unsafe { libc::read(file.as_raw_fd(), buf.as_mut_ptr().cast(), buf.len()) };
        if n < 0 {
            let e = std::io::Error::last_os_error();
            if e.kind() == std::io::ErrorKind::Interrupted {
                continue;
            }
            return Err(e.into());
        }
        if n == 0 {
            break;
        }
        if out.len() + n as usize > max_bytes {
            return Err(RuntimeImageError::Invalid(
                "manifest exceeds size limit".into(),
            ));
        }
        out.extend_from_slice(&buf[..n as usize]);
    }
    let mut after: libc::stat = unsafe { std::mem::zeroed() };
    if unsafe { libc::fstat(file.as_raw_fd(), &mut after) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    if after.st_dev != st.st_dev
        || after.st_ino != st.st_ino
        || after.st_size != st.st_size
        || after.st_mtime != st.st_mtime
        || after.st_ctime != st.st_ctime
    {
        return Err(RuntimeImageError::Integrity(
            "manifest changed while reading".into(),
        ));
    }
    Ok(out)
}

pub fn create_file_at(dir: RawFd, name: &str, mode: u32) -> Result<OwnedFd> {
    validate_component_name(name)?;
    let n = cstring(name)?;
    let fd = unsafe {
        libc::openat(
            dir,
            n.as_ptr(),
            libc::O_WRONLY | libc::O_CREAT | libc::O_EXCL | libc::O_CLOEXEC | libc::O_NOFOLLOW,
            mode as libc::mode_t,
        )
    };
    if fd < 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    Ok(unsafe { OwnedFd::from_raw_fd(fd) })
}

pub fn mkdir_at(dir: RawFd, name: &str, mode: u32) -> Result<()> {
    validate_component_name(name)?;
    let n = cstring(name)?;
    if unsafe { libc::mkdirat(dir, n.as_ptr(), mode as libc::mode_t) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    Ok(())
}

pub fn create_dir_at(dir: RawFd, name: &str, mode: u32) -> Result<OwnedFd> {
    if name.is_empty() || name == "." || name == ".." || name.contains('/') {
        return Err(RuntimeImageError::Invalid(
            "directory name must be one path component".into(),
        ));
    }
    mkdir_at(dir, name, mode)?;
    let n = cstring(name)?;
    let fd = unsafe {
        libc::openat(
            dir,
            n.as_ptr(),
            libc::O_RDONLY | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW,
        )
    };
    if fd < 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    let owned = unsafe { OwnedFd::from_raw_fd(fd) };
    let mut before: libc::stat = unsafe { std::mem::zeroed() };
    if unsafe { libc::fstat(owned.as_raw_fd(), &mut before) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    if !is_dir(before.st_mode) {
        return Err(RuntimeImageError::Integrity(
            "created object is not a directory".into(),
        ));
    }
    if unsafe { libc::fchmod(owned.as_raw_fd(), mode as libc::mode_t) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    let mut after: libc::stat = unsafe { std::mem::zeroed() };
    if unsafe { libc::fstat(owned.as_raw_fd(), &mut after) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    if before.st_dev != after.st_dev
        || before.st_ino != after.st_ino
        || !is_dir(after.st_mode)
        || (after.st_mode as u32 & 0o7777) != mode
    {
        return Err(RuntimeImageError::Integrity(
            "created directory identity or mode changed".into(),
        ));
    }
    Ok(owned)
}

fn copy_stream_with_limit<R: Read, W: Write>(
    reader: &mut R,
    writer: &mut W,
    bytes: &mut u64,
    limit: u64,
) -> Result<()> {
    let mut buffer = [0u8; 65536];

    loop {
        let n = match reader.read(&mut buffer) {
            Ok(0) => break,
            Ok(n) => n,
            Err(error) if error.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(error) => return Err(error.into()),
        };

        let remaining = limit.checked_sub(*bytes).ok_or_else(|| {
            RuntimeImageError::Invalid("rootfs byte counter exceeds limit".into())
        })?;

        if n as u64 > remaining {
            return Err(RuntimeImageError::Invalid(
                "rootfs byte limit exceeded".into(),
            ));
        }

        let mut offset = 0;
        while offset < n {
            let written = match writer.write(&buffer[offset..n]) {
                Ok(0) => {
                    return Err(std::io::Error::new(
                        std::io::ErrorKind::WriteZero,
                        "write returned zero",
                    )
                    .into());
                }
                Ok(written) => written,
                Err(error) if error.kind() == std::io::ErrorKind::Interrupted => continue,
                Err(error) => return Err(error.into()),
            };

            *bytes = bytes
                .checked_add(written as u64)
                .ok_or_else(|| RuntimeImageError::Invalid("rootfs byte counter overflow".into()))?;

            offset += written;
        }
    }

    Ok(())
}

#[cfg(test)]
mod copy_stream_tests {
    use super::copy_stream_with_limit;
    use crate::error::RuntimeImageError;
    use std::io::{Cursor, ErrorKind, Write};

    struct ZeroWriter;

    impl Write for ZeroWriter {
        fn write(&mut self, _buf: &[u8]) -> std::io::Result<usize> {
            Ok(0)
        }

        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }

    struct PartialWriter {
        output: Vec<u8>,
        max_write: usize,
    }

    impl Write for PartialWriter {
        fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
            let count = buf.len().min(self.max_write);
            self.output.extend_from_slice(&buf[..count]);
            Ok(count)
        }

        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }

    #[test]
    fn counts_actual_successful_writes() {
        let data = b"abcdefgh";
        let mut reader = Cursor::new(data);
        let mut writer = PartialWriter {
            output: Vec::new(),
            max_write: 2,
        };
        let mut bytes = 0;

        copy_stream_with_limit(&mut reader, &mut writer, &mut bytes, 8).unwrap();

        assert_eq!(writer.output, data);
        assert_eq!(bytes, 8);
    }

    #[test]
    fn rejects_stream_larger_than_limit() {
        let data = b"123456789";
        let mut reader = Cursor::new(data);
        let mut writer = Vec::new();
        let mut bytes = 0;

        let error = copy_stream_with_limit(&mut reader, &mut writer, &mut bytes, 8).unwrap_err();

        assert!(error.to_string().contains("byte limit exceeded"));
        assert_eq!(bytes, 0);
        assert!(writer.is_empty());
    }

    #[test]
    fn accepts_exact_limit() {
        let data = b"12345678";
        let mut reader = Cursor::new(data);
        let mut writer = Vec::new();
        let mut bytes = 0;

        copy_stream_with_limit(&mut reader, &mut writer, &mut bytes, 8).unwrap();

        assert_eq!(writer, data);
        assert_eq!(bytes, 8);
    }

    #[test]
    fn rejects_zero_byte_write() {
        let data = b"data";
        let mut reader = Cursor::new(data);
        let mut writer = ZeroWriter;
        let mut bytes = 0;

        let error = copy_stream_with_limit(&mut reader, &mut writer, &mut bytes, 100).unwrap_err();

        match error {
            RuntimeImageError::Io(error) => {
                assert_eq!(error.kind(), ErrorKind::WriteZero);
            }
            other => panic!("expected WriteZero, got {other}"),
        }

        assert_eq!(bytes, 0);
    }

    #[test]
    fn preserves_partial_write_accounting_on_error() {
        struct FailAfterPartial {
            output: Vec<u8>,
        }

        impl Write for FailAfterPartial {
            fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
                if self.output.is_empty() {
                    self.output.extend_from_slice(&buf[..2]);
                    Ok(2)
                } else {
                    Err(std::io::Error::other("injected write failure"))
                }
            }

            fn flush(&mut self) -> std::io::Result<()> {
                Ok(())
            }
        }

        let mut reader = Cursor::new(b"abcdef");
        let mut writer = FailAfterPartial { output: Vec::new() };
        let mut bytes = 0;

        assert!(copy_stream_with_limit(&mut reader, &mut writer, &mut bytes, 100).is_err());

        assert_eq!(bytes, 2);
        assert_eq!(writer.output, b"ab");
    }
}

pub fn copy_tree(src: RawFd, dst: RawFd, entries: &mut u64, bytes: &mut u64) -> Result<()> {
    let mut seen_dirs = HashSet::new();
    copy_tree_inner(src, dst, entries, bytes, 0, &mut seen_dirs)
}

fn copy_tree_inner(
    src: RawFd,
    dst: RawFd,
    entries: &mut u64,
    bytes: &mut u64,
    depth: u32,
    seen_dirs: &mut HashSet<(u64, u64)>,
) -> Result<()> {
    if depth > 128 {
        return Err(RuntimeImageError::Invalid(
            "rootfs directory depth limit exceeded".into(),
        ));
    }
    remember_directory(src, seen_dirs)?;
    for name in names(src)? {
        *entries += 1;
        if *entries > 100_000 {
            return Err(RuntimeImageError::Invalid(
                "rootfs entry count limit exceeded".into(),
            ));
        }
        let st = stat_at(src, &name)?;
        if st.st_mode & (libc::S_ISUID | libc::S_ISGID) as u32 != 0 {
            return Err(RuntimeImageError::Invalid(
                "setuid/setgid object rejected".into(),
            ));
        }
        if is_regular(st.st_mode) {
            reject_noncanonical_regular_file(&st, name.to_string_lossy().as_ref())?;
        }
        if is_dir(st.st_mode) {
            let directory_name = name.to_str().map_err(|_| {
                RuntimeImageError::Invalid("non-UTF-8 directory name rejected".into())
            })?;
            mkdir_at(dst, directory_name, 0o700)?;
            let s = unsafe {
                libc::openat(
                    src,
                    name.as_ptr(),
                    libc::O_RDONLY | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW,
                )
            };
            let d = unsafe {
                libc::openat(
                    dst,
                    name.as_ptr(),
                    libc::O_RDONLY | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW,
                )
            };
            if s < 0 || d < 0 {
                if s >= 0 {
                    unsafe {
                        libc::close(s);
                    }
                }
                if d >= 0 {
                    unsafe {
                        libc::close(d);
                    }
                }
                return Err(std::io::Error::last_os_error().into());
            }
            let s = unsafe { OwnedFd::from_raw_fd(s) };
            let d = unsafe { OwnedFd::from_raw_fd(d) };
            let mut source_dir_stat: libc::stat = unsafe { std::mem::zeroed() };
            if unsafe { libc::fstat(s.as_raw_fd(), &mut source_dir_stat) } != 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            if source_dir_stat.st_dev != st.st_dev
                || source_dir_stat.st_ino != st.st_ino
                || !is_dir(source_dir_stat.st_mode)
            {
                return Err(RuntimeImageError::Integrity(
                    "source directory identity changed during copy".into(),
                ));
            }
            copy_tree_inner(
                s.as_raw_fd(),
                d.as_raw_fd(),
                entries,
                bytes,
                depth + 1,
                seen_dirs,
            )?;
            if unsafe { libc::fchmod(d.as_raw_fd(), 0o555) } != 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            fsync_fd(d.as_raw_fd())?;
        } else if is_regular(st.st_mode) {
            if st.st_nlink != 1 || st.st_size < 0 {
                return Err(RuntimeImageError::Invalid(
                    "hardlinks or invalid file sizes rejected".into(),
                ));
            }
            let s = unsafe {
                libc::openat(
                    src,
                    name.as_ptr(),
                    libc::O_RDONLY | libc::O_CLOEXEC | libc::O_NOFOLLOW | libc::O_NONBLOCK,
                )
            };
            if s < 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            let s = unsafe { OwnedFd::from_raw_fd(s) };
            let mut source_file_stat: libc::stat = unsafe { std::mem::zeroed() };
            if unsafe { libc::fstat(s.as_raw_fd(), &mut source_file_stat) } != 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            if source_file_stat.st_dev != st.st_dev
                || source_file_stat.st_ino != st.st_ino
                || !is_regular(source_file_stat.st_mode)
                || source_file_stat.st_nlink != 1
                || source_file_stat.st_size != st.st_size
            {
                return Err(RuntimeImageError::Integrity(
                    "source file identity changed during copy".into(),
                ));
            }
            if source_file_stat.st_mode & (libc::S_ISUID | libc::S_ISGID | libc::S_ISVTX) as u32
                != 0
            {
                return Err(RuntimeImageError::Integrity(
                    "source file privilege bits changed during copy".into(),
                ));
            }
            reject_noncanonical_regular_file(&source_file_stat, name.to_string_lossy().as_ref())?;
            let mode = if source_file_stat.st_mode & 0o111 != 0 {
                0o555
            } else {
                0o444
            };
            let d = create_file_at(
                dst,
                name.to_str().map_err(|_| {
                    RuntimeImageError::Invalid("non-UTF-8 filename rejected".into())
                })?,
                0o600,
            )?;
            let mut source_file = File::from(s);
            let mut destination_file = File::from(d);
            copy_stream_with_limit(
                &mut source_file,
                &mut destination_file,
                bytes,
                MAX_ROOTFS_BYTES,
            )?;
            let d = destination_file;
            if unsafe { libc::fchmod(d.as_raw_fd(), mode) } != 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            if unsafe { libc::fsync(d.as_raw_fd()) } != 0 {
                return Err(std::io::Error::last_os_error().into());
            }
        } else {
            return Err(RuntimeImageError::Invalid(
                "symlink or special filesystem object rejected".into(),
            ));
        }
    }
    Ok(())
}

pub fn chmod_fd(fd: RawFd, mode: u32) -> Result<()> {
    if unsafe { libc::fchmod(fd, mode as libc::mode_t) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    Ok(())
}

pub fn fsync_fd(fd: RawFd) -> Result<()> {
    if unsafe { libc::fsync(fd) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    Ok(())
}

pub fn rename_noreplace(old_dir: RawFd, old: &str, new_dir: RawFd, new: &str) -> Result<()> {
    let old = cstring(old)?;
    let new = cstring(new)?;
    let rc = unsafe {
        libc::syscall(
            libc::SYS_renameat2,
            old_dir,
            old.as_ptr(),
            new_dir,
            new.as_ptr(),
            libc::RENAME_NOREPLACE as libc::c_uint,
        )
    };
    if rc != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    Ok(())
}

pub fn effective_uid() -> u32 {
    unsafe { libc::geteuid() }
}

pub fn effective_gid() -> u32 {
    unsafe { libc::getegid() }
}

pub fn mode_owner(fd: RawFd) -> Result<(u32, u32, u32, u32)> {
    let mut st: libc::stat = unsafe { std::mem::zeroed() };
    if unsafe { libc::fstat(fd, &mut st) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    Ok((
        st.st_uid,
        st.st_gid,
        st.st_mode as u32 & 0o7777,
        st.st_nlink as u32,
    ))
}

pub fn open_regular_at(dir: RawFd, path: &str) -> Result<OwnedFd> {
    crate::manifest::validate_relative_path(path)?;
    let parts: Vec<&str> = path.split('/').collect();
    let mut current = dup_fd(dir)?;
    for part in &parts[..parts.len() - 1] {
        let n = cstring(part)?;
        let next = unsafe {
            libc::openat(
                current.as_raw_fd(),
                n.as_ptr(),
                libc::O_RDONLY | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW,
            )
        };
        if next < 0 {
            return Err(std::io::Error::last_os_error().into());
        }
        current = unsafe { OwnedFd::from_raw_fd(next) };
    }
    let n = cstring(parts[parts.len() - 1])?;
    let fd = unsafe {
        libc::openat(
            current.as_raw_fd(),
            n.as_ptr(),
            libc::O_RDONLY | libc::O_CLOEXEC | libc::O_NOFOLLOW | libc::O_NONBLOCK,
        )
    };
    if fd < 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    let owned = unsafe { OwnedFd::from_raw_fd(fd) };
    let mut st: libc::stat = unsafe { std::mem::zeroed() };
    if unsafe { libc::fstat(owned.as_raw_fd(), &mut st) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    if !is_regular(st.st_mode) || st.st_nlink != 1 {
        return Err(RuntimeImageError::Invalid(
            "entrypoint is not a regular non-hardlinked file".into(),
        ));
    }
    if st.st_mode & 0o111 == 0 {
        return Err(RuntimeImageError::Invalid(
            "entrypoint lacks executable mode".into(),
        ));
    }
    Ok(owned)
}

pub fn write_all_fd(fd: RawFd, data: &[u8]) -> Result<()> {
    let mut offset = 0;
    while offset < data.len() {
        let n = unsafe { libc::write(fd, data[offset..].as_ptr().cast(), data.len() - offset) };
        if n < 0 {
            let e = std::io::Error::last_os_error();
            if e.kind() == std::io::ErrorKind::Interrupted {
                continue;
            }
            return Err(e.into());
        }
        if n == 0 {
            return Err(RuntimeImageError::Io(std::io::Error::new(
                std::io::ErrorKind::WriteZero,
                "write returned zero",
            )));
        }
        offset += n as usize;
    }
    Ok(())
}

pub fn open_dir_at(dir: RawFd, name: &str) -> Result<OwnedFd> {
    validate_component_name(name)?;
    let n = cstring(name)?;
    let fd = unsafe {
        libc::openat(
            dir,
            n.as_ptr(),
            libc::O_RDONLY | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW,
        )
    };
    if fd < 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    Ok(unsafe { OwnedFd::from_raw_fd(fd) })
}

pub fn directory_is_empty(fd: RawFd) -> Result<bool> {
    Ok(names(fd)?.is_empty())
}

pub fn validate_runtime_rootfs_layout(fd: RawFd) -> Result<()> {
    for mountpoint in ["dev", "proc", "tmp", "workspace"] {
        let directory = open_dir_at(fd, mountpoint).map_err(|_| {
            RuntimeImageError::Invalid(format!(
                "required OCI rootfs mountpoint is missing or not a directory: {mountpoint}"
            ))
        })?;
        if !directory_is_empty(directory.as_raw_fd())? {
            return Err(RuntimeImageError::Invalid(format!(
                "OCI rootfs mountpoint must be empty: {mountpoint}"
            )));
        }
    }
    Ok(())
}

fn validate_component_name(name: &str) -> Result<()> {
    if name.is_empty() || name == "." || name == ".." || name.contains('/') || name.contains('\0') {
        return Err(RuntimeImageError::Invalid(
            "path component must be a single safe name".into(),
        ));
    }
    Ok(())
}

fn reject_noncanonical_regular_file(st: &libc::stat, rel: &str) -> Result<()> {
    if st.st_mode & libc::S_ISVTX as u32 != 0 {
        return Err(RuntimeImageError::Invalid(format!(
            "sticky regular file rejected: {rel}"
        )));
    }
    let exec = st.st_mode & 0o111;
    if exec != 0 && exec != 0o111 {
        return Err(RuntimeImageError::Invalid(format!(
            "regular file executable bits must be none or rwx for user, group, and other: {rel}"
        )));
    }
    Ok(())
}

fn remember_directory(fd: RawFd, seen_dirs: &mut HashSet<(u64, u64)>) -> Result<()> {
    let id = dev_ino(fd)?;
    if !seen_dirs.insert(id) {
        return Err(RuntimeImageError::Invalid(
            "directory inode cycle or repeated directory rejected".into(),
        ));
    }
    Ok(())
}

fn dev_ino(fd: RawFd) -> Result<(u64, u64)> {
    let mut st: libc::stat = unsafe { std::mem::zeroed() };
    if unsafe { libc::fstat(fd, &mut st) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    if !is_dir(st.st_mode) {
        return Err(RuntimeImageError::Invalid(
            "directory walk expected a directory".into(),
        ));
    }
    Ok((st.st_dev as u64, st.st_ino as u64))
}

fn open_parent(fd: RawFd) -> Result<OwnedFd> {
    let parent = unsafe {
        libc::openat(
            fd,
            c"..".as_ptr(),
            O_PATH_FLAG | libc::O_DIRECTORY | libc::O_CLOEXEC | libc::O_NOFOLLOW,
        )
    };
    if parent < 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    Ok(unsafe { OwnedFd::from_raw_fd(parent) })
}

pub fn directory_contains(ancestor: RawFd, descendant: RawFd) -> Result<bool> {
    let ancestor_id = dev_ino(ancestor)?;
    let mut current = dup_fd(descendant)?;
    for _ in 0..4096 {
        let here = dev_ino(current.as_raw_fd())?;
        if here == ancestor_id {
            return Ok(true);
        }
        let parent = open_parent(current.as_raw_fd())?;
        let parent_id = dev_ino(parent.as_raw_fd())?;
        if parent_id == here {
            return Ok(false);
        }
        current = parent;
    }
    Err(RuntimeImageError::Invalid(
        "directory parent walk limit exceeded".into(),
    ))
}

pub fn remove_tree_at(parent: RawFd, name: &str) -> Result<()> {
    remove_tree_at_depth(parent, name, 0)
}

fn remove_tree_at_depth(parent: RawFd, name: &str, depth: u32) -> Result<()> {
    if depth > 128 {
        return Err(RuntimeImageError::Invalid(
            "rootfs directory depth limit exceeded".into(),
        ));
    }
    validate_component_name(name)?;
    let cname = cstring(name)?;
    let st = stat_at(parent, &cname)?;
    if is_dir(st.st_mode) {
        let dir = open_dir_at(parent, name)?;
        let mut opened: libc::stat = unsafe { std::mem::zeroed() };
        if unsafe { libc::fstat(dir.as_raw_fd(), &mut opened) } != 0 {
            return Err(std::io::Error::last_os_error().into());
        }
        if opened.st_dev != st.st_dev || opened.st_ino != st.st_ino || !is_dir(opened.st_mode) {
            return Err(RuntimeImageError::Integrity(
                "directory changed during cleanup".into(),
            ));
        }
        chmod_fd(dir.as_raw_fd(), 0o700)?;
        for child in names(dir.as_raw_fd())? {
            let child_name = child
                .to_str()
                .map_err(|_| RuntimeImageError::Invalid("non-UTF-8 directory entry".into()))?;
            remove_tree_at_depth(dir.as_raw_fd(), child_name, depth + 1)?;
        }
        if unsafe { libc::unlinkat(parent, cname.as_ptr(), libc::AT_REMOVEDIR) } != 0 {
            return Err(std::io::Error::last_os_error().into());
        }
    } else if unsafe { libc::unlinkat(parent, cname.as_ptr(), 0) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    Ok(())
}

pub fn clear_directory(fd: RawFd) -> Result<()> {
    chmod_fd(fd, 0o700)?;
    for child in names(fd)? {
        let child_name = child
            .to_str()
            .map_err(|_| RuntimeImageError::Invalid("non-UTF-8 directory entry".into()))?;
        remove_tree_at(fd, child_name)?;
    }
    Ok(())
}
