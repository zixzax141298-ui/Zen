use std::{
    fs,
    os::fd::AsRawFd,
    os::unix::fs::{PermissionsExt, symlink},
};
use zen_runtime_image::{
    filesystem::{clear_directory, hash_rootfs_fd, open_absolute_dir},
    publish::{materialize, publish, verify_published},
};

fn temp_dir(label: &str) -> std::path::PathBuf {
    let p = std::env::temp_dir().join(format!(
        "zen-runtime-publish-{label}-{}-{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    ));
    fs::create_dir(&p).unwrap();
    fs::canonicalize(p).unwrap()
}

fn remove_tree(path: &std::path::Path) {
    if path.is_dir() {
        fs::set_permissions(path, fs::Permissions::from_mode(0o700)).unwrap();
        for entry in fs::read_dir(path).unwrap() {
            remove_tree(&entry.unwrap().path());
        }
    }
}

fn cleanup(base: &std::path::Path) {
    remove_tree(base);
    fs::remove_dir_all(base).unwrap();
}

fn setup() -> (
    std::path::PathBuf,
    std::path::PathBuf,
    std::path::PathBuf,
    String,
) {
    let base = temp_dir("case");
    let source = base.join("source");
    let trust = base.join("trust");
    let store = base.join("store");
    fs::create_dir(&source).unwrap();
    fs::create_dir(&trust).unwrap();
    fs::create_dir(&store).unwrap();
    fs::set_permissions(&trust, fs::Permissions::from_mode(0o700)).unwrap();
    fs::set_permissions(&store, fs::Permissions::from_mode(0o700)).unwrap();
    for mountpoint in ["dev", "proc", "tmp", "workspace"] {
        fs::create_dir(source.join(mountpoint)).unwrap();
    }
    fs::create_dir_all(source.join("usr/bin")).unwrap();
    fs::write(source.join("usr/bin/tool"), b"#!/bin/sh\nexit 0\n").unwrap();
    fs::set_permissions(
        source.join("usr/bin/tool"),
        fs::Permissions::from_mode(0o755),
    )
    .unwrap();
    let source_fd = open_absolute_dir(source.to_str().unwrap()).unwrap();
    let digest = hash_rootfs_fd(source_fd.as_raw_fd(), 100, 1024 * 1024).unwrap();
    drop(source_fd);
    let manifest = format!(
        r#"{{"manifest_version":1,"runtime_id":"test-runtime","version":"1.0.0","rootfs_sha256":"{digest}","entrypoints":["usr/bin/tool"]}}"#
    );
    fs::write(trust.join("runtime.json"), manifest).unwrap();
    fs::set_permissions(
        trust.join("runtime.json"),
        fs::Permissions::from_mode(0o600),
    )
    .unwrap();
    (base, source, trust, digest)
}

#[test]
fn publishes_verified_image_and_resolves_it_again() {
    let (base, source, trust, digest) = setup();
    let store = base.join("store");
    let report = publish(
        source.to_str().unwrap(),
        trust.to_str().unwrap(),
        "runtime.json",
        store.to_str().unwrap(),
    )
    .unwrap();
    assert_eq!(report.rootfs_sha256, digest);
    let verified = verify_published(store.to_str().unwrap(), "test-runtime", "1.0.0").unwrap();
    assert_eq!(verified.rootfs_sha256, digest);
    assert_eq!(verified.status, "VERIFIED");
    assert_eq!(
        fs::metadata(std::path::Path::new(&verified.rootfs_path).join("usr/bin/tool"))
            .unwrap()
            .permissions()
            .mode()
            & 0o777,
        0o555
    );
    cleanup(&base);
}

#[test]
fn refuses_to_overwrite_existing_runtime_identity() {
    let (base, source, trust, _) = setup();
    let store = base.join("store");
    publish(
        source.to_str().unwrap(),
        trust.to_str().unwrap(),
        "runtime.json",
        store.to_str().unwrap(),
    )
    .unwrap();
    assert!(
        publish(
            source.to_str().unwrap(),
            trust.to_str().unwrap(),
            "runtime.json",
            store.to_str().unwrap()
        )
        .is_err()
    );
    cleanup(&base);
}

#[test]
fn rejects_rootfs_digest_mismatch() {
    let (base, source, trust, _) = setup();
    fs::write(source.join("usr/bin/tool"), b"changed after manifest\n").unwrap();
    let store = base.join("store");
    assert!(
        publish(
            source.to_str().unwrap(),
            trust.to_str().unwrap(),
            "runtime.json",
            store.to_str().unwrap()
        )
        .is_err()
    );
    cleanup(&base);
}

#[test]
fn materializes_only_verified_image_into_empty_private_rootfs() {
    let (base, source, trust, digest) = setup();
    let store = base.join("store");
    publish(
        source.to_str().unwrap(),
        trust.to_str().unwrap(),
        "runtime.json",
        store.to_str().unwrap(),
    )
    .unwrap();
    let target = base.join("bundle-rootfs");
    fs::create_dir(&target).unwrap();
    fs::set_permissions(&target, fs::Permissions::from_mode(0o700)).unwrap();
    let report = materialize(
        store.to_str().unwrap(),
        "test-runtime",
        "1.0.0",
        target.to_str().unwrap(),
    )
    .unwrap();
    assert_eq!(report.status, "MATERIALIZED");
    assert_eq!(report.rootfs_sha256, digest);
    assert_eq!(
        fs::metadata(target.join("usr/bin/tool"))
            .unwrap()
            .permissions()
            .mode()
            & 0o777,
        0o555
    );
    cleanup(&base);
}

#[test]
fn detects_mutation_after_publication_before_use() {
    let (base, source, trust, _) = setup();
    let store = base.join("store");
    publish(
        source.to_str().unwrap(),
        trust.to_str().unwrap(),
        "runtime.json",
        store.to_str().unwrap(),
    )
    .unwrap();
    let file = store.join("test-runtime-1.0.0/rootfs/usr/bin/tool");
    fs::set_permissions(&file, fs::Permissions::from_mode(0o644)).unwrap();
    fs::write(&file, b"tampered after publication").unwrap();
    assert!(verify_published(store.to_str().unwrap(), "test-runtime", "1.0.0").is_err());
    cleanup(&base);
}

#[test]
fn rejects_missing_oci_mountpoint_directory() {
    let (base, source, trust, _) = setup();
    fs::remove_dir(source.join("workspace")).unwrap();
    let store = base.join("store");
    assert!(
        publish(
            source.to_str().unwrap(),
            trust.to_str().unwrap(),
            "runtime.json",
            store.to_str().unwrap()
        )
        .is_err()
    );
    cleanup(&base);
}

#[test]
fn rejects_nonempty_oci_mountpoint_directory() {
    let (base, source, trust, _) = setup();
    fs::write(
        source.join("workspace/hidden-input"),
        b"not visible after bind mount",
    )
    .unwrap();
    let store = base.join("store");
    assert!(
        publish(
            source.to_str().unwrap(),
            trust.to_str().unwrap(),
            "runtime.json",
            store.to_str().unwrap()
        )
        .is_err()
    );
    cleanup(&base);
}

#[test]
fn rejects_permission_tampering_even_when_content_is_unchanged() {
    let (base, source, trust, _) = setup();
    let store = base.join("store");
    publish(
        source.to_str().unwrap(),
        trust.to_str().unwrap(),
        "runtime.json",
        store.to_str().unwrap(),
    )
    .unwrap();
    let file = store.join("test-runtime-1.0.0/rootfs/usr/bin/tool");
    fs::set_permissions(&file, fs::Permissions::from_mode(0o644)).unwrap();
    assert!(verify_published(store.to_str().unwrap(), "test-runtime", "1.0.0").is_err());
    cleanup(&base);
}

#[test]
fn failed_republish_removes_staging_directory() {
    let (base, source, trust, _) = setup();
    let store = base.join("store");
    publish(
        source.to_str().unwrap(),
        trust.to_str().unwrap(),
        "runtime.json",
        store.to_str().unwrap(),
    )
    .unwrap();
    assert!(
        publish(
            source.to_str().unwrap(),
            trust.to_str().unwrap(),
            "runtime.json",
            store.to_str().unwrap()
        )
        .is_err()
    );
    let leftovers: Vec<String> = fs::read_dir(&store)
        .unwrap()
        .map(|entry| entry.unwrap().file_name().into_string().unwrap())
        .filter(|name| name.starts_with('.'))
        .collect();
    assert!(leftovers.is_empty(), "{leftovers:?}");
    cleanup(&base);
}

#[test]
fn rejects_symlink_entrypoint() {
    let (base, source, trust, _) = setup();
    fs::remove_file(source.join("usr/bin/tool")).unwrap();
    symlink("missing", source.join("usr/bin/tool")).unwrap();
    let error = publish(
        source.to_str().unwrap(),
        trust.to_str().unwrap(),
        "runtime.json",
        base.join("store").to_str().unwrap(),
    )
    .unwrap_err();
    assert!(error.to_string().contains("unsupported"), "{error}");
    cleanup(&base);
}

#[test]
fn rejects_untrusted_directory_mode() {
    let (base, source, trust, _) = setup();
    fs::set_permissions(&trust, fs::Permissions::from_mode(0o755)).unwrap();
    let error = publish(
        source.to_str().unwrap(),
        trust.to_str().unwrap(),
        "runtime.json",
        base.join("store").to_str().unwrap(),
    )
    .unwrap_err();
    assert!(error.to_string().contains("trust directory"), "{error}");
    cleanup(&base);
}

#[test]
fn materialize_rejects_overlap_and_nonempty_target() {
    let (base, source, trust, _) = setup();
    let store = base.join("store");
    publish(
        source.to_str().unwrap(),
        trust.to_str().unwrap(),
        "runtime.json",
        store.to_str().unwrap(),
    )
    .unwrap();
    assert!(
        materialize(
            store.to_str().unwrap(),
            "test-runtime",
            "1.0.0",
            store.to_str().unwrap()
        )
        .is_err()
    );
    assert!(
        materialize(
            store.to_str().unwrap(),
            "test-runtime",
            "1.0.0",
            base.to_str().unwrap()
        )
        .is_err()
    );
    let target = base.join("bundle-rootfs");
    fs::create_dir(&target).unwrap();
    fs::write(target.join("preexisting"), b"keep").unwrap();
    fs::set_permissions(&target, fs::Permissions::from_mode(0o700)).unwrap();
    assert!(
        materialize(
            store.to_str().unwrap(),
            "test-runtime",
            "1.0.0",
            target.to_str().unwrap()
        )
        .is_err()
    );
    assert!(target.join("preexisting").is_file());
    cleanup(&base);
}

#[test]
fn detects_sticky_bit_added_after_publication() {
    let (base, source, trust, _) = setup();
    let store = base.join("store");
    publish(
        source.to_str().unwrap(),
        trust.to_str().unwrap(),
        "runtime.json",
        store.to_str().unwrap(),
    )
    .unwrap();
    let file = store.join("test-runtime-1.0.0/rootfs/usr/bin/tool");
    fs::set_permissions(&file, fs::Permissions::from_mode(0o1555)).unwrap();
    assert!(verify_published(store.to_str().unwrap(), "test-runtime", "1.0.0").is_err());
    cleanup(&base);
}

#[test]
fn clear_directory_removes_readonly_nested_tree() {
    let base = temp_dir("readonly-cleanup");
    let target = base.join("target");
    let nested = target.join("nested");
    let deep = nested.join("deep");

    fs::create_dir_all(&deep).unwrap();
    fs::write(deep.join("payload"), b"cleanup-test").unwrap();

    fs::set_permissions(deep.join("payload"), fs::Permissions::from_mode(0o444)).unwrap();
    fs::set_permissions(&deep, fs::Permissions::from_mode(0o555)).unwrap();
    fs::set_permissions(&nested, fs::Permissions::from_mode(0o555)).unwrap();
    fs::set_permissions(&target, fs::Permissions::from_mode(0o555)).unwrap();

    let target_fd = open_absolute_dir(target.to_str().unwrap()).unwrap();
    clear_directory(target_fd.as_raw_fd()).unwrap();

    assert!(
        fs::read_dir(&target).unwrap().next().is_none(),
        "read-only nested contents must be removed"
    );

    drop(target_fd);
    cleanup(&base);
}
