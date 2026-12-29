use crate::{
    error::{Result, RuntimeImageError},
    filesystem as fs,
    manifest::{RuntimeManifest, validate_relative_path},
};
use serde::Serialize;
use std::{
    os::fd::{AsRawFd, OwnedFd},
    sync::atomic::{AtomicU64, Ordering},
};

static NEXT_ID: AtomicU64 = AtomicU64::new(1);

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
        fs::fsync_fd(store.as_raw_fd())?;
        Ok(PublishReport {
            status: "PUBLISHED",
            runtime_id: manifest.runtime_id.clone(),
            version: manifest.version.clone(),
            rootfs_sha256: copied_digest,
            published_path: format!("{store_dir}/{final_name}"),
            entrypoints_checked: manifest.entrypoints.len(),
            trust_basis: "protected local manifest owned by effective service UID and GID; no publisher-signature authentication is performed",
            immutability_note: "canonical modes are checked on verify, but this does not prevent the service UID or host administrator from modifying the store",
        })
    })();
    if published.is_err() && !renamed {
        let _ = fs::remove_tree_at(store.as_raw_fd(), &stage_name);
    }
    published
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
    if fs::directory_contains(store.as_raw_fd(), target.as_raw_fd())?
        || fs::directory_contains(target.as_raw_fd(), store.as_raw_fd())?
    {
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
        fs::fsync_fd(target.as_raw_fd())?;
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
    if started && materialized.is_err() {
        let _ = fs::clear_directory(target.as_raw_fd());
    }
    materialized
}
