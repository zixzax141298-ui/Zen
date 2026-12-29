use std::{
    fs,
    os::fd::AsRawFd,
    os::unix::fs::{PermissionsExt, symlink},
};
use zen_runtime_image::filesystem::{hash_rootfs_fd, open_absolute_dir};

fn temp_dir(label: &str) -> std::path::PathBuf {
    let p = std::env::temp_dir().join(format!(
        "zen-runtime-image-{label}-{}-{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    ));
    fs::create_dir(&p).unwrap();
    fs::canonicalize(p).unwrap()
}

#[test]
fn digest_is_deterministic_for_same_tree() {
    let root = temp_dir("digest");
    fs::create_dir_all(root.join("usr/bin")).unwrap();
    fs::write(root.join("usr/bin/tool"), b"#!/bin/true\n").unwrap();
    fs::set_permissions(root.join("usr/bin/tool"), fs::Permissions::from_mode(0o755)).unwrap();
    let fd = open_absolute_dir(root.to_str().unwrap()).unwrap();
    let first = hash_rootfs_fd(fd.as_raw_fd(), 100, 1024).unwrap();
    let second = hash_rootfs_fd(fd.as_raw_fd(), 100, 1024).unwrap();
    assert_eq!(first, second);
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn rejects_symlink_objects() {
    let root = temp_dir("symlink");
    fs::write(root.join("target"), b"data").unwrap();
    symlink("target", root.join("link")).unwrap();
    let fd = open_absolute_dir(root.to_str().unwrap()).unwrap();
    assert!(hash_rootfs_fd(fd.as_raw_fd(), 100, 1024).is_err());
    drop(fd);
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn rejects_hardlinked_files_when_filesystem_allows_creation() {
    let root = temp_dir("hardlink");
    fs::write(root.join("one"), b"data").unwrap();
    match fs::hard_link(root.join("one"), root.join("two")) {
        Ok(()) => {
            let fd = open_absolute_dir(root.to_str().unwrap()).unwrap();
            assert!(hash_rootfs_fd(fd.as_raw_fd(), 100, 1024).is_err());
            drop(fd);
        }
        Err(e)
            if e.kind() == std::io::ErrorKind::PermissionDenied
                || e.kind() == std::io::ErrorKind::Unsupported =>
        {
            eprintln!("NOT_TESTED: filesystem does not permit hardlink fixture creation: {e}");
        }
        Err(e) => panic!("unexpected hardlink fixture error: {e}"),
    }
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn rejects_special_files() {
    let root = temp_dir("special");
    use std::ffi::CString;
    let fifo = CString::new(root.join("pipe").to_str().unwrap()).unwrap();
    let rc = unsafe { libc::mkfifo(fifo.as_ptr(), 0o600) };
    if rc != 0 {
        let error = std::io::Error::last_os_error();
        eprintln!("NOT_TESTED: mkfifo unavailable: {error}");
        fs::remove_dir_all(root).unwrap();
        return;
    }
    let fd = open_absolute_dir(root.to_str().unwrap()).unwrap();
    assert!(hash_rootfs_fd(fd.as_raw_fd(), 100, 1024).is_err());
    drop(fd);
    fs::remove_dir_all(root).unwrap();
}
