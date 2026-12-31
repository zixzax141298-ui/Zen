use std::{
    fs,
    os::fd::AsRawFd,
    os::unix::fs::{PermissionsExt, symlink},
};
use zen_runtime_image::filesystem::{directory_contains, hash_rootfs_fd, open_absolute_dir};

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
fn rejects_partial_executable_mode() {
    let root = temp_dir("partial-exec");
    fs::write(root.join("tool"), b"#!/bin/sh\n").unwrap();
    fs::set_permissions(root.join("tool"), fs::Permissions::from_mode(0o700)).unwrap();
    let fd = open_absolute_dir(root.to_str().unwrap()).unwrap();
    let error = hash_rootfs_fd(fd.as_raw_fd(), 100, 1024).unwrap_err();
    assert!(error.to_string().contains("executable bits"), "{error}");
    drop(fd);
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn rejects_setuid_and_sticky_regular_files() {
    let root = temp_dir("privilege");
    fs::write(root.join("setuid"), b"x").unwrap();
    fs::write(root.join("sticky"), b"y").unwrap();
    fs::set_permissions(root.join("setuid"), fs::Permissions::from_mode(0o4755)).unwrap();
    let fd = open_absolute_dir(root.to_str().unwrap()).unwrap();
    let error = hash_rootfs_fd(fd.as_raw_fd(), 100, 1024).unwrap_err();
    assert!(error.to_string().contains("setuid"), "{error}");
    drop(fd);
    fs::set_permissions(root.join("setuid"), fs::Permissions::from_mode(0o644)).unwrap();
    fs::set_permissions(root.join("sticky"), fs::Permissions::from_mode(0o1644)).unwrap();
    let fd = open_absolute_dir(root.to_str().unwrap()).unwrap();
    let error = hash_rootfs_fd(fd.as_raw_fd(), 100, 1024).unwrap_err();
    assert!(error.to_string().contains("sticky"), "{error}");
    drop(fd);
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn rejects_dot_components_in_absolute_directory() {
    assert!(open_absolute_dir("/tmp/../tmp").is_err());
    assert!(open_absolute_dir("relative/path").is_err());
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

#[test]
fn directory_contains_checks_ancestry_and_invalid_descriptors() {
    let base = temp_dir("directory-ancestry");
    let ancestor = base.join("ancestor");
    let descendant = ancestor.join("child");
    let sibling = base.join("sibling");

    fs::create_dir(&ancestor).unwrap();
    fs::create_dir(&descendant).unwrap();
    fs::create_dir(&sibling).unwrap();

    let ancestor_fd = open_absolute_dir(ancestor.to_str().unwrap()).unwrap();
    let descendant_fd = open_absolute_dir(descendant.to_str().unwrap()).unwrap();
    let sibling_fd = open_absolute_dir(sibling.to_str().unwrap()).unwrap();

    // A directory contains itself.
    assert!(directory_contains(ancestor_fd.as_raw_fd(), ancestor_fd.as_raw_fd()).unwrap());

    // An ancestor contains its descendant.
    assert!(directory_contains(ancestor_fd.as_raw_fd(), descendant_fd.as_raw_fd()).unwrap());

    // A descendant does not contain its ancestor.
    assert!(!directory_contains(descendant_fd.as_raw_fd(), ancestor_fd.as_raw_fd()).unwrap());

    // Sibling directories do not contain one another.
    assert!(!directory_contains(ancestor_fd.as_raw_fd(), sibling_fd.as_raw_fd()).unwrap());
    assert!(!directory_contains(sibling_fd.as_raw_fd(), ancestor_fd.as_raw_fd()).unwrap());

    // Invalid descriptors must produce errors, never a false containment result.
    assert!(directory_contains(-1, descendant_fd.as_raw_fd()).is_err());
    assert!(directory_contains(ancestor_fd.as_raw_fd(), -1).is_err());

    drop(sibling_fd);
    drop(descendant_fd);
    drop(ancestor_fd);

    fs::remove_dir_all(base).unwrap();
}
