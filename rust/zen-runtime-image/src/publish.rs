use crate::{
    error::{Result, RuntimeImageError},
    filesystem as fs,
    manifest::{RuntimeManifest, validate_relative_path},
};
use serde::Serialize;
use std::{
    os::fd::{AsRawFd, OwnedFd, RawFd},
    sync::atomic::{AtomicU64, Ordering},
};

static NEXT_ID: AtomicU64 = AtomicU64::new(1);

fn confirm_publication_durability(
    runtime_id: &str,
    version: &str,
    published_path: &str,
    sync: impl FnOnce() -> Result<()>,
) -> Result<()> {
    sync().map_err(
        |cause| RuntimeImageError::PublicationDurabilityUnconfirmed {
            runtime_id: runtime_id.to_owned(),
            version: version.to_owned(),
            published_path: published_path.to_owned(),
            cause: Box::new(cause),
        },
    )
}

fn finish_with_cleanup<T>(operation: Result<T>, cleanup: impl FnOnce() -> Result<()>) -> Result<T> {
    match operation {
        Ok(value) => Ok(value),
        Err(operation_error) => match cleanup() {
            Ok(()) => Err(operation_error),
            Err(cleanup_error) => Err(RuntimeImageError::OperationAndCleanup {
                operation: Box::new(operation_error),
                cleanup: Box::new(cleanup_error),
            }),
        },
    }
}

#[derive(Debug, Serialize)]
pub struct PublishReport {
    pub status: &'static str,
    pub runtime_id: String,
    pub version: String,
    pub rootfs_sha256: String,
    pub published_path: String,
    pub entrypoints_checked: usize,
    pub trust_basis: &'static str,
    pub immutability_note: &'static str,
}

fn protected_directory(path: &str, label: &str) -> Result<OwnedFd> {
    if fs::effective_uid() == 0 {
        return Err(RuntimeImageError::Integrity(
            "runtime-image publisher must not run as root".into(),
        ));
    }
    let fd = fs::open_absolute_dir(path)?;
    let (uid, gid, mode, _) = fs::mode_owner(fd.as_raw_fd())?;
    if uid != fs::effective_uid() || gid != fs::effective_gid() || mode != 0o700 {
        return Err(RuntimeImageError::Integrity(format!(
            "{label} must be owned by the effective service UID and GID and inaccessible to group/other"
        )));
    }
    Ok(fd)
}

pub fn verify_manifest(trust_dir: &str, manifest_relpath: &str) -> Result<RuntimeManifest> {
    validate_relative_path(manifest_relpath)?;
    let trust = protected_directory(trust_dir, "trust directory")?;
    let bytes = fs::read_private_regular_file_at(trust.as_raw_fd(), manifest_relpath, 64 * 1024)?;
    // Every manifest path component was opened descriptor-relative with O_NOFOLLOW.
    crate::manifest::parse_manifest(&bytes)
}

pub fn publish(
    source_rootfs: &str,
    trust_dir: &str,
    manifest_relpath: &str,
    store_dir: &str,
) -> Result<PublishReport> {
    publish_with_sync(
        source_rootfs,
        trust_dir,
        manifest_relpath,
        store_dir,
        fs::fsync_fd,
    )
}

fn publish_with_sync(
    source_rootfs: &str,
    trust_dir: &str,
    manifest_relpath: &str,
    store_dir: &str,
    sync_store: impl FnOnce(RawFd) -> Result<()>,
) -> Result<PublishReport> {
    let manifest = verify_manifest(trust_dir, manifest_relpath)?;
    let source = fs::open_absolute_dir(source_rootfs)?;
    fs::validate_runtime_rootfs_layout(source.as_raw_fd())?;
    let observed = fs::hash_rootfs_fd(source.as_raw_fd(), 100_000, 4 * 1024 * 1024 * 1024)?;
    if observed != manifest.rootfs_sha256 {
        return Err(RuntimeImageError::Integrity(format!(
            "rootfs digest mismatch: expected {}, observed {observed}",
            manifest.rootfs_sha256
        )));
    }
    for entry in &manifest.entrypoints {
        let _ = fs::open_regular_at(source.as_raw_fd(), entry)?;
    }

    let store = protected_directory(store_dir, "runtime store")?;
    let final_name = format!("{}-{}", manifest.runtime_id, manifest.version);
    let stage_name = format!(
        ".staging-{}-{}-{}",
        std::process::id(),
        NEXT_ID.fetch_add(1, Ordering::Relaxed),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|duration| duration.as_nanos())
            .unwrap_or(0)
    );
    let stage = fs::create_dir_at(store.as_raw_fd(), &stage_name, 0o700)?;
    let mut renamed = false;
    let published = (|| -> Result<PublishReport> {
        let rootfs = fs::create_dir_at(stage.as_raw_fd(), "rootfs", 0o700)?;
        let mut entries = 0;
        let mut bytes = 0;
        fs::copy_tree(
            source.as_raw_fd(),
            rootfs.as_raw_fd(),
            &mut entries,
            &mut bytes,
        )?;
        fs::chmod_fd(rootfs.as_raw_fd(), 0o555)?;
        fs::fsync_fd(rootfs.as_raw_fd())?;
        let copied_digest =
            fs::hash_readonly_rootfs_fd(rootfs.as_raw_fd(), 100_000, 4 * 1024 * 1024 * 1024)?;
        if copied_digest != manifest.rootfs_sha256 {
            return Err(RuntimeImageError::Integrity(
                "copied rootfs digest differs from trusted manifest".into(),
            ));
        }
        fs::validate_runtime_rootfs_layout(rootfs.as_raw_fd())?;
        for entry in &manifest.entrypoints {
            let _ = fs::open_regular_at(rootfs.as_raw_fd(), entry)?;
        }
        let manifest_bytes = serde_json::to_vec(&manifest).map_err(|e| {
            RuntimeImageError::Invalid(format!("manifest serialization failed: {e}"))
        })?;
        let mf = fs::create_file_at(stage.as_raw_fd(), "manifest.json", 0o444)?;
        fs::write_all_fd(mf.as_raw_fd(), &manifest_bytes)?;
        fs::chmod_fd(mf.as_raw_fd(), 0o444)?;
        fs::fsync_fd(mf.as_raw_fd())?;
        fs::chmod_fd(stage.as_raw_fd(), 0o555)?;
        fs::fsync_fd(stage.as_raw_fd())?;
        fs::rename_noreplace(
            store.as_raw_fd(),
            &stage_name,
            store.as_raw_fd(),
            &final_name,
        )?;
        renamed = true;
        let published_path = format!("{store_dir}/{final_name}");
        confirm_publication_durability(
            &manifest.runtime_id,
            &manifest.version,
            &published_path,
            || sync_store(store.as_raw_fd()),
        )?;
        Ok(PublishReport {
            status: "PUBLISHED",
            runtime_id: manifest.runtime_id.clone(),
            version: manifest.version.clone(),
            rootfs_sha256: copied_digest,
            published_path: published_path.clone(),
            entrypoints_checked: manifest.entrypoints.len(),
            trust_basis: "protected local manifest owned by effective service UID and GID; no publisher-signature authentication is performed",
            immutability_note: "canonical modes are checked on verify, but this does not prevent the service UID or host administrator from modifying the store",
        })
    })();
    if !renamed {
        finish_with_cleanup(published, || {
            fs::remove_tree_at(store.as_raw_fd(), &stage_name)
        })
    } else {
        published
    }
}

#[derive(Debug, Serialize)]
pub struct VerifyImageReport {
    pub status: &'static str,
    pub runtime_id: String,
    pub version: String,
    pub rootfs_sha256: String,
    pub published_path: String,
    pub rootfs_path: String,
    pub entrypoints_checked: usize,
    pub entrypoints: Vec<String>,
    pub immutability_note: &'static str,
}

pub fn verify_published(
    store_dir: &str,
    runtime_id: &str,
    version: &str,
) -> Result<VerifyImageReport> {
    crate::manifest::validate_component(runtime_id, "runtime_id")?;
    crate::manifest::validate_component(version, "version")?;
    let store = protected_directory(store_dir, "runtime store")?;
    let image_name = format!("{runtime_id}-{version}");
    let image = fs::open_dir_at(store.as_raw_fd(), &image_name)?;
    let (image_uid, image_gid, image_mode, _) = fs::mode_owner(image.as_raw_fd())?;
    if image_uid != fs::effective_uid() || image_gid != fs::effective_gid() || image_mode != 0o555 {
        return Err(RuntimeImageError::Integrity(
            "published image directory ownership or permissions changed".into(),
        ));
    }
    let manifest_bytes = fs::read_regular_file_at(image.as_raw_fd(), "manifest.json", 64 * 1024)?;
    let manifest = crate::manifest::parse_manifest(&manifest_bytes)?;
    if manifest.runtime_id != runtime_id || manifest.version != version {
        return Err(RuntimeImageError::Integrity(
            "published manifest identity does not match requested runtime".into(),
        ));
    }
    let rootfs = fs::open_dir_at(image.as_raw_fd(), "rootfs")?;
    let (root_uid, root_gid, root_mode, _) = fs::mode_owner(rootfs.as_raw_fd())?;
    if root_uid != fs::effective_uid() || root_gid != fs::effective_gid() || root_mode != 0o555 {
        return Err(RuntimeImageError::Integrity(
            "published rootfs ownership or permissions changed".into(),
        ));
    }
    fs::validate_runtime_rootfs_layout(rootfs.as_raw_fd())?;
    let observed =
        fs::hash_readonly_rootfs_fd(rootfs.as_raw_fd(), 100_000, 4 * 1024 * 1024 * 1024)?;
    if observed != manifest.rootfs_sha256 {
        return Err(RuntimeImageError::Integrity(
            "published rootfs digest no longer matches its manifest".into(),
        ));
    }
    for entry in &manifest.entrypoints {
        let _ = fs::open_regular_at(rootfs.as_raw_fd(), entry)?;
    }
    Ok(VerifyImageReport {
        status: "VERIFIED",
        runtime_id: manifest.runtime_id,
        version: manifest.version,
        rootfs_sha256: observed,
        published_path: format!("{store_dir}/{image_name}"),
        rootfs_path: format!("{store_dir}/{image_name}/rootfs"),
        entrypoints_checked: manifest.entrypoints.len(),
        entrypoints: manifest.entrypoints,
        immutability_note: "canonical modes are checked on verify, but this does not prevent the service UID or host administrator from modifying the store",
    })
}

#[derive(Debug, Serialize)]
pub struct MaterializeReport {
    pub status: &'static str,
    pub runtime_id: String,
    pub version: String,
    pub rootfs_sha256: String,
    pub target_rootfs: String,
    pub entrypoints_checked: usize,
}

pub fn materialize(
    store_dir: &str,
    runtime_id: &str,
    version: &str,
    target_rootfs: &str,
) -> Result<MaterializeReport> {
    materialize_with_sync(store_dir, runtime_id, version, target_rootfs, fs::fsync_fd)
}

fn materialize_with_sync(
    store_dir: &str,
    runtime_id: &str,
    version: &str,
    target_rootfs: &str,
    sync_target: impl FnOnce(RawFd) -> Result<()>,
) -> Result<MaterializeReport> {
    let store_path = std::path::Path::new(store_dir);
    let target_path = std::path::Path::new(target_rootfs);
    if target_path.starts_with(store_path) || store_path.starts_with(target_path) {
        return Err(RuntimeImageError::Invalid(
            "target rootfs must not overlap the runtime store".into(),
        ));
    }
    let verified = verify_published(store_dir, runtime_id, version)?;

    let store = protected_directory(store_dir, "runtime store")?;

    let image_name = format!("{runtime_id}-{version}");
    let image = fs::open_dir_at(store.as_raw_fd(), &image_name)?;

    let source_rootfs = fs::open_dir_at(image.as_raw_fd(), "rootfs")?;

    let target = fs::open_absolute_dir(target_rootfs)?;

    let store_contains_target = fs::directory_contains(store.as_raw_fd(), target.as_raw_fd())?;

    let target_contains_store = fs::directory_contains(target.as_raw_fd(), store.as_raw_fd())?;

    if store_contains_target || target_contains_store {
        return Err(RuntimeImageError::Invalid(
            "target rootfs must not overlap the runtime store".into(),
        ));
    }

    let (target_uid, target_gid, target_mode, _) = fs::mode_owner(target.as_raw_fd())?;

    if target_uid != fs::effective_uid()
        || target_gid != fs::effective_gid()
        || target_mode != 0o700
        || !fs::directory_is_empty(target.as_raw_fd())?
    {
        return Err(RuntimeImageError::Integrity(
            "target rootfs must be an empty private directory owned by the service UID and GID"
                .into(),
        ));
    }

    let mut started = false;
    let materialized = (|| -> Result<MaterializeReport> {
        let mut entries = 0;
        let mut bytes = 0;
        started = true;
        fs::copy_tree(
            source_rootfs.as_raw_fd(),
            target.as_raw_fd(),
            &mut entries,
            &mut bytes,
        )?;

        fs::chmod_fd(target.as_raw_fd(), 0o555)?;

        sync_target(target.as_raw_fd())?;

        fs::validate_runtime_rootfs_layout(target.as_raw_fd())?;

        let copied_digest =
            fs::hash_readonly_rootfs_fd(target.as_raw_fd(), 100_000, 4 * 1024 * 1024 * 1024)?;
        if copied_digest != verified.rootfs_sha256 {
            return Err(RuntimeImageError::Integrity(
                "materialized rootfs digest mismatch".into(),
            ));
        }
        Ok(MaterializeReport {
            status: "MATERIALIZED",
            runtime_id: runtime_id.to_owned(),
            version: version.to_owned(),
            rootfs_sha256: copied_digest,
            target_rootfs: target_rootfs.to_owned(),
            entrypoints_checked: verified.entrypoints_checked,
        })
    })();
    if started {
        finish_with_cleanup(materialized, || fs::clear_directory(target.as_raw_fd()))
    } else {
        materialized
    }
}

#[cfg(test)]
mod cleanup_error_tests {
    use super::finish_with_cleanup;
    use crate::error::RuntimeImageError;
    use std::io;

    fn injected_error(message: &str) -> RuntimeImageError {
        RuntimeImageError::Io(io::Error::other(message))
    }

    #[test]
    fn preserves_operation_error_when_cleanup_succeeds() {
        let result: crate::Result<()> =
            finish_with_cleanup(Err(injected_error("operation failure")), || Ok(()));

        let error = result.unwrap_err();
        assert!(error.to_string().contains("operation failure"));
        assert!(!error.to_string().contains("cleanup also failed"));
    }

    #[test]
    fn preserves_both_errors_when_cleanup_fails() {
        let result: crate::Result<()> =
            finish_with_cleanup(Err(injected_error("operation failure")), || {
                Err(injected_error("cleanup failure"))
            });

        match result.unwrap_err() {
            RuntimeImageError::OperationAndCleanup { operation, cleanup } => {
                assert!(operation.to_string().contains("operation failure"));
                assert!(cleanup.to_string().contains("cleanup failure"));
            }
            other => panic!("expected combined error, got {other}"),
        }
    }

    #[test]
    fn does_not_run_cleanup_when_operation_succeeds() {
        let mut cleanup_called = false;

        let result = finish_with_cleanup(Ok(42), || {
            cleanup_called = true;
            Err(injected_error("unexpected cleanup"))
        });

        assert_eq!(result.unwrap(), 42);
        assert!(!cleanup_called);
    }
}

#[cfg(test)]
mod publication_durability_tests {
    use super::confirm_publication_durability;
    use crate::error::RuntimeImageError;
    use std::io;

    #[test]
    fn reports_explicit_uncertain_state_after_rename() {
        let result = confirm_publication_durability(
            "test-runtime",
            "1.0.0",
            "/store/test-runtime-1.0.0",
            || Err(io::Error::other("injected directory fsync failure").into()),
        );

        match result.unwrap_err() {
            RuntimeImageError::PublicationDurabilityUnconfirmed {
                runtime_id,
                version,
                published_path,
                cause,
            } => {
                assert_eq!(runtime_id, "test-runtime");
                assert_eq!(version, "1.0.0");
                assert_eq!(published_path, "/store/test-runtime-1.0.0");
                assert!(
                    cause
                        .to_string()
                        .contains("injected directory fsync failure")
                );
            }
            other => panic!("expected durability uncertainty, got {other}"),
        }
    }

    #[test]
    fn accepts_confirmed_directory_durability() {
        let result = confirm_publication_durability(
            "test-runtime",
            "1.0.0",
            "/store/test-runtime-1.0.0",
            || Ok(()),
        );

        assert!(result.is_ok());
    }
}

#[cfg(test)]
mod publication_durability_integration_tests {
    use super::{publish_with_sync, verify_published};
    use crate::{
        RuntimeImageError,
        filesystem::{hash_rootfs_fd, open_absolute_dir, remove_tree_at},
    };
    use std::{fs, io, os::fd::AsRawFd, os::unix::fs::PermissionsExt, path::PathBuf};

    fn setup() -> (PathBuf, PathBuf, PathBuf, PathBuf) {
        let base = std::env::temp_dir().join(format!(
            "zen-publish-fsync-failure-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));

        let source = base.join("source");
        let trust = base.join("trust");
        let store = base.join("store");

        fs::create_dir_all(&source).unwrap();
        fs::create_dir(&trust).unwrap();
        fs::create_dir(&store).unwrap();

        fs::set_permissions(&trust, fs::Permissions::from_mode(0o700)).unwrap();
        fs::set_permissions(&store, fs::Permissions::from_mode(0o700)).unwrap();

        for name in ["dev", "proc", "tmp", "workspace"] {
            fs::create_dir(source.join(name)).unwrap();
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

        (base, source, trust, store)
    }

    #[test]
    fn real_rename_survives_injected_store_fsync_failure() {
        if crate::filesystem::effective_uid() == 0 {
            return;
        }

        let (base, source, trust, store) = setup();

        let result = publish_with_sync(
            source.to_str().unwrap(),
            trust.to_str().unwrap(),
            "runtime.json",
            store.to_str().unwrap(),
            |_store_fd| Err(io::Error::other("injected post-rename fsync failure").into()),
        );

        match result.unwrap_err() {
            RuntimeImageError::PublicationDurabilityUnconfirmed {
                runtime_id,
                version,
                published_path,
                cause,
            } => {
                assert_eq!(runtime_id, "test-runtime");
                assert_eq!(version, "1.0.0");
                assert_eq!(
                    published_path,
                    store.join("test-runtime-1.0.0").to_string_lossy()
                );
                assert!(
                    cause
                        .to_string()
                        .contains("injected post-rename fsync failure")
                );
            }
            other => panic!("expected durability uncertainty, got {other}"),
        }

        let final_path = store.join("test-runtime-1.0.0");
        assert!(
            final_path.is_dir(),
            "final directory must survive fsync failure"
        );

        let verified = verify_published(store.to_str().unwrap(), "test-runtime", "1.0.0").unwrap();

        assert_eq!(verified.status, "VERIFIED");

        let store_fd = open_absolute_dir(store.to_str().unwrap()).unwrap();
        remove_tree_at(store_fd.as_raw_fd(), "test-runtime-1.0.0").unwrap();
        drop(store_fd);

        fs::remove_dir_all(&base).unwrap();
    }
}

#[cfg(test)]
mod materialize_cleanup_integration_tests {
    use super::{materialize_with_sync, publish};
    use crate::filesystem::{hash_rootfs_fd, open_absolute_dir};
    use std::{
        fs, io,
        os::fd::AsRawFd,
        os::unix::fs::PermissionsExt,
        path::{Path, PathBuf},
    };

    fn setup() -> (PathBuf, PathBuf, PathBuf, PathBuf, PathBuf) {
        let base = std::env::temp_dir().join(format!(
            "zen-materialize-cleanup-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));

        let source = base.join("source");
        let trust = base.join("trust");
        let store = base.join("store");
        let target = base.join("target");

        fs::create_dir_all(&source).unwrap();
        fs::create_dir(&trust).unwrap();
        fs::create_dir(&store).unwrap();
        fs::create_dir(&target).unwrap();

        for path in [&trust, &store, &target] {
            fs::set_permissions(path, fs::Permissions::from_mode(0o700)).unwrap();
        }

        for name in ["dev", "proc", "tmp", "workspace"] {
            fs::create_dir(source.join(name)).unwrap();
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

        (base, source, trust, store, target)
    }

    fn remove_tree(path: &Path) {
        if path.is_dir() {
            fs::set_permissions(path, fs::Permissions::from_mode(0o700)).unwrap();

            for entry in fs::read_dir(path).unwrap() {
                remove_tree(&entry.unwrap().path());
            }

            fs::remove_dir(path).unwrap();
        } else {
            fs::remove_file(path).unwrap();
        }
    }

    #[test]
    fn materialize_failure_after_readonly_chmod_cleans_target() {
        let (base, source, trust, store, target) = setup();

        publish(
            source.to_str().unwrap(),
            trust.to_str().unwrap(),
            "runtime.json",
            store.to_str().unwrap(),
        )
        .unwrap();

        let result = materialize_with_sync(
            store.to_str().unwrap(),
            "test-runtime",
            "1.0.0",
            target.to_str().unwrap(),
            |_target_fd| Err(io::Error::other("injected target fsync failure").into()),
        );

        let error = result.unwrap_err();
        assert!(
            error.to_string().contains("injected target fsync failure"),
            "primary operation error must be preserved: {error}"
        );

        let metadata = fs::metadata(&target).unwrap();
        assert_eq!(
            metadata.permissions().mode() & 0o777,
            0o700,
            "cleanup must restore target directory permissions"
        );

        assert!(
            fs::read_dir(&target).unwrap().next().is_none(),
            "cleanup must leave target empty"
        );

        remove_tree(&base);
    }
}
