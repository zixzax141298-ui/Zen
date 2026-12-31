//! Safe publication of a prepared sandbox rootfs as a versioned ZEN template.
//!
//! This module deliberately does not execute Dockerfiles or arbitrary build steps.
//! The input rootfs must be produced by a separately isolated build worker. This
//! process validates, hashes, and publishes that prepared filesystem only.
use crate::{
    error::{Result, RuntimeImageError},
    filesystem as fs,
    manifest::{RuntimeManifest, reject_duplicate_json_keys, validate_component},
    publish::{PublishReport, publish},
};
use serde::{Deserialize, Serialize};
use std::{
    os::fd::AsRawFd,
    sync::atomic::{AtomicU64, Ordering},
};

static NEXT_MANIFEST_ID: AtomicU64 = AtomicU64::new(1);
const MAX_TEMPLATE_SPEC_BYTES: usize = 64 * 1024;
const MAX_ROOTFS_ENTRIES: u64 = 100_000;
const MAX_ROOTFS_BYTES: u64 = 4 * 1024 * 1024 * 1024;

#[derive(Debug, Clone, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct TemplateSpec {
    pub template_version: u32,
    pub runtime_id: String,
    pub version: String,
    pub entrypoints: Vec<String>,
}

impl TemplateSpec {
    pub fn validate(&self) -> Result<()> {
        if self.template_version != 1 {
            return Err(RuntimeImageError::Invalid(
                "unsupported template_version".into(),
            ));
        }
        validate_component(&self.runtime_id, "runtime_id")?;
        validate_component(&self.version, "version")?;
        RuntimeManifest {
            manifest_version: 1,
            runtime_id: self.runtime_id.clone(),
            version: self.version.clone(),
            rootfs_sha256: "0".repeat(64),
            entrypoints: self.entrypoints.clone(),
        }
        .validate()
    }
}

pub fn parse_template_spec(bytes: &[u8]) -> Result<TemplateSpec> {
    if bytes.is_empty() || bytes.len() > MAX_TEMPLATE_SPEC_BYTES {
        return Err(RuntimeImageError::Invalid(
            "template spec must be between 1 byte and 64 KiB".into(),
        ));
    }
    reject_duplicate_json_keys(bytes)?;
    let spec: TemplateSpec = serde_json::from_slice(bytes)
        .map_err(|e| RuntimeImageError::Invalid(format!("template spec JSON rejected: {e}")))?;
    spec.validate()?;
    Ok(spec)
}

#[derive(Debug, Serialize)]
pub struct TemplateBuildReport {
    pub status: &'static str,
    pub runtime_id: String,
    pub version: String,
    pub rootfs_sha256: String,
    pub published_path: String,
    pub manifest_path: String,
    pub entrypoints: Vec<String>,
    pub trust_basis: &'static str,
    pub build_boundary: &'static str,
}

fn require_private_service_directory(fd: i32, label: &str) -> Result<()> {
    let (uid, gid, mode, _) = fs::mode_owner(fd)?;
    if uid != fs::effective_uid() || gid != fs::effective_gid() || mode != 0o700 {
        return Err(RuntimeImageError::Integrity(format!(
            "{label} must be owned by the effective service UID/GID with mode 0700"
        )));
    }
    Ok(())
}

fn require_disjoint_directories(source: i32, trust: i32, store: i32) -> Result<()> {
    for (left, right) in [(source, trust), (source, store), (trust, store)] {
        if fs::directory_contains(left, right)? || fs::directory_contains(right, left)? {
            return Err(RuntimeImageError::Invalid(
                "source rootfs, trust directory, and runtime store must be disjoint".into(),
            ));
        }
    }
    Ok(())
}

/// Publish a rootfs already produced by an isolated build environment.
///
/// This function never invokes Docker, a shell, package managers, or workload
/// entrypoints. It creates a protected local manifest from the measured rootfs
/// digest, then delegates immutable publication to the existing runtime-image
/// publisher. The generated manifest is retained in the private trust directory
/// for auditability.
pub fn build_template(
    source_rootfs: &str,
    trust_dir: &str,
    store_dir: &str,
    spec: &TemplateSpec,
) -> Result<TemplateBuildReport> {
    if fs::effective_uid() == 0 {
        return Err(RuntimeImageError::Integrity(
            "template publisher must not run as root".into(),
        ));
    }
    spec.validate()?;

    let source = fs::open_absolute_dir(source_rootfs)?;
    let trust = fs::open_absolute_dir(trust_dir)?;
    let store = fs::open_absolute_dir(store_dir)?;

    require_private_service_directory(trust.as_raw_fd(), "trust directory")?;
    require_private_service_directory(store.as_raw_fd(), "runtime store")?;
    require_disjoint_directories(source.as_raw_fd(), trust.as_raw_fd(), store.as_raw_fd())?;

    fs::validate_runtime_rootfs_layout(source.as_raw_fd())?;
    let digest = fs::hash_rootfs_fd(source.as_raw_fd(), MAX_ROOTFS_ENTRIES, MAX_ROOTFS_BYTES)?;

    let manifest = RuntimeManifest {
        manifest_version: 1,
        runtime_id: spec.runtime_id.clone(),
        version: spec.version.clone(),
        rootfs_sha256: digest.clone(),
        entrypoints: spec.entrypoints.clone(),
    };
    manifest.validate()?;

    let nonce = NEXT_MANIFEST_ID.fetch_add(1, Ordering::Relaxed);
    let timestamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(|e| RuntimeImageError::Invalid(format!("system clock error: {e}")))?
        .as_nanos();
    let manifest_name = format!(
        "template-{}-{}-{}-{}-{timestamp}.json",
        spec.runtime_id,
        spec.version,
        std::process::id(),
        nonce
    );
    let manifest_bytes = serde_json::to_vec(&manifest)
        .map_err(|e| RuntimeImageError::Invalid(format!("manifest serialization failed: {e}")))?;
    let manifest_file = fs::create_file_at(trust.as_raw_fd(), &manifest_name, 0o600)?;
    let publish_result = (|| -> Result<PublishReport> {
        fs::write_all_fd(manifest_file.as_raw_fd(), &manifest_bytes)?;
        fs::fsync_fd(manifest_file.as_raw_fd())?;
        fs::fsync_fd(trust.as_raw_fd())?;
        drop(manifest_file);
        publish(source_rootfs, trust_dir, &manifest_name, store_dir)
    })();

    let report: PublishReport = match publish_result {
        Ok(report) => report,
        Err(operation_error) => {
            if let Err(cleanup_error) = fs::remove_tree_at(trust.as_raw_fd(), &manifest_name) {
                return Err(RuntimeImageError::OperationAndCleanup {
                    operation: Box::new(operation_error),
                    cleanup: Box::new(cleanup_error),
                });
            }
            return Err(operation_error);
        }
    };

    Ok(TemplateBuildReport {
        status: "TEMPLATE_PUBLISHED",
        runtime_id: report.runtime_id,
        version: report.version,
        rootfs_sha256: report.rootfs_sha256,
        published_path: report.published_path,
        manifest_path: format!("{trust_dir}/{manifest_name}"),
        entrypoints: spec.entrypoints.clone(),
        trust_basis: report.trust_basis,
        build_boundary: "prepared rootfs only; Dockerfile execution and untrusted build steps are not implemented",
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::publish::verify_published;
    use std::{
        fs as host_fs,
        os::unix::fs::PermissionsExt,
        path::{Path, PathBuf},
    };

    fn temp_dir(label: &str) -> PathBuf {
        let path = std::env::temp_dir().join(format!(
            "zen-template-{label}-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        host_fs::create_dir(&path).unwrap();
        host_fs::canonicalize(path).unwrap()
    }

    fn remove_tree(path: &Path) {
        if path.is_dir() {
            host_fs::set_permissions(path, host_fs::Permissions::from_mode(0o700)).unwrap();
            for entry in host_fs::read_dir(path).unwrap() {
                remove_tree(&entry.unwrap().path());
            }
        } else if path.exists() {
            host_fs::set_permissions(path, host_fs::Permissions::from_mode(0o600)).unwrap();
        }
    }

    fn cleanup(path: &Path) {
        remove_tree(path);
        host_fs::remove_dir_all(path).unwrap();
    }

    fn valid_spec() -> TemplateSpec {
        TemplateSpec {
            template_version: 1,
            runtime_id: "zen-python".into(),
            version: "3.12.1".into(),
            entrypoints: vec!["usr/bin/python3".into()],
        }
    }

    #[test]
    fn parses_canonical_template_spec() {
        let spec = valid_spec();
        let bytes = serde_json::to_vec(&spec).unwrap();
        assert_eq!(parse_template_spec(&bytes).unwrap(), spec);
    }

    #[test]
    fn rejects_unknown_fields_and_duplicate_keys() {
        let unknown = br#"{"template_version":1,"runtime_id":"zen-python","version":"3.12.1","entrypoints":["usr/bin/python3"],"command":"sh"}"#;
        assert!(parse_template_spec(unknown).is_err());

        let duplicate = br#"{"template_version":1,"runtime_id":"zen-python","runtime_id":"evil","version":"3.12.1","entrypoints":["usr/bin/python3"]}"#;
        assert!(parse_template_spec(duplicate).is_err());
    }

    #[test]
    fn rejects_unsafe_identity_and_entrypoints() {
        let mut spec = valid_spec();
        spec.runtime_id = "../escape".into();
        assert!(spec.validate().is_err());

        let mut spec = valid_spec();
        spec.entrypoints = vec!["../../bin/sh".into()];
        assert!(spec.validate().is_err());
    }

    #[test]
    fn publishes_only_a_prepared_rootfs_and_verifies_it() {
        if fs::effective_uid() == 0 {
            eprintln!("NOT_TESTED: template publisher intentionally refuses root");
            return;
        }

        let base = temp_dir("publish");
        let source = base.join("source");
        let trust = base.join("trust");
        let store = base.join("store");
        host_fs::create_dir(&source).unwrap();
        host_fs::create_dir(&trust).unwrap();
        host_fs::create_dir(&store).unwrap();
        for mountpoint in ["dev", "proc", "tmp", "workspace"] {
            host_fs::create_dir(source.join(mountpoint)).unwrap();
        }
        host_fs::create_dir_all(source.join("usr/bin")).unwrap();
        host_fs::write(source.join("usr/bin/python3"), b"prepared-runtime").unwrap();
        host_fs::set_permissions(
            source.join("usr/bin/python3"),
            host_fs::Permissions::from_mode(0o755),
        )
        .unwrap();
        host_fs::set_permissions(&trust, host_fs::Permissions::from_mode(0o700)).unwrap();
        host_fs::set_permissions(&store, host_fs::Permissions::from_mode(0o700)).unwrap();

        let report = build_template(
            source.to_str().unwrap(),
            trust.to_str().unwrap(),
            store.to_str().unwrap(),
            &valid_spec(),
        )
        .unwrap();

        assert_eq!(report.status, "TEMPLATE_PUBLISHED");
        assert_eq!(report.runtime_id, "zen-python");
        assert_eq!(report.entrypoints, vec!["usr/bin/python3"]);
        let verified = verify_published(store.to_str().unwrap(), "zen-python", "3.12.1").unwrap();
        assert_eq!(verified.status, "VERIFIED");
        assert_eq!(verified.rootfs_sha256, report.rootfs_sha256);
        assert!(Path::new(&report.manifest_path).is_file());

        // A duplicate immutable version must fail without leaving an orphan manifest.
        assert!(
            build_template(
                source.to_str().unwrap(),
                trust.to_str().unwrap(),
                store.to_str().unwrap(),
                &valid_spec(),
            )
            .is_err()
        );
        assert_eq!(host_fs::read_dir(&trust).unwrap().count(), 1);

        cleanup(&base);
    }

    #[test]
    fn refuses_overlapping_source_trust_and_store_directories() {
        if fs::effective_uid() == 0 {
            eprintln!("NOT_TESTED: template publisher intentionally refuses root");
            return;
        }

        let base = temp_dir("overlap");
        let source = base.join("source");
        let trust = base.join("source/trust");
        let store = base.join("store");
        host_fs::create_dir(&source).unwrap();
        host_fs::create_dir(&trust).unwrap();
        host_fs::create_dir(&store).unwrap();
        for mountpoint in ["dev", "proc", "tmp", "workspace"] {
            host_fs::create_dir(source.join(mountpoint)).unwrap();
        }
        host_fs::set_permissions(&trust, host_fs::Permissions::from_mode(0o700)).unwrap();
        host_fs::set_permissions(&store, host_fs::Permissions::from_mode(0o700)).unwrap();

        assert!(
            build_template(
                source.to_str().unwrap(),
                trust.to_str().unwrap(),
                store.to_str().unwrap(),
                &valid_spec(),
            )
            .is_err()
        );

        cleanup(&base);
    }
}
