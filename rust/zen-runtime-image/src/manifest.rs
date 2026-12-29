use serde::{Deserialize, Serialize};

use crate::error::{Result, RuntimeImageError};

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct RuntimeManifest {
    pub manifest_version: u32,
    pub runtime_id: String,
    pub version: String,
    pub rootfs_sha256: String,
    pub entrypoints: Vec<String>,
}

impl RuntimeManifest {
    pub fn validate(&self) -> Result<()> {
        if self.manifest_version != 1 {
            return Err(RuntimeImageError::Invalid(
                "unsupported manifest_version".into(),
            ));
        }
        validate_component(&self.runtime_id, "runtime_id")?;
        validate_component(&self.version, "version")?;
        if self.rootfs_sha256.len() != 64
            || !self
                .rootfs_sha256
                .bytes()
                .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        {
            return Err(RuntimeImageError::Invalid(
                "rootfs_sha256 must be 64 lowercase hexadecimal characters".into(),
            ));
        }
        if self.entrypoints.is_empty() || self.entrypoints.len() > 64 {
            return Err(RuntimeImageError::Invalid(
                "entrypoints must contain between 1 and 64 entries".into(),
            ));
        }
        let mut seen = std::collections::BTreeSet::new();
        for entry in &self.entrypoints {
            validate_relative_path(entry)?;
            if !seen.insert(entry) {
                return Err(RuntimeImageError::Invalid("duplicate entrypoint".into()));
            }
        }
        Ok(())
    }
}

pub fn validate_component(value: &str, field: &str) -> Result<()> {
    if value.is_empty()
        || value.len() > 96
        || !value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'_' || b == b'-')
        || value == "."
        || value == ".."
    {
        return Err(RuntimeImageError::Invalid(format!(
            "{field} is not a safe path component"
        )));
    }
    Ok(())
}

pub fn validate_relative_path(value: &str) -> Result<()> {
    if value.is_empty()
        || value.len() > 4096
        || value.starts_with('/')
        || value.contains('\\')
        || value.as_bytes().contains(&0)
    {
        return Err(RuntimeImageError::Invalid(
            "entrypoint must be a bounded relative POSIX path".into(),
        ));
    }
    let parts: Vec<&str> = value.split('/').collect();
    if parts
        .iter()
        .any(|p| p.is_empty() || *p == "." || *p == "..")
    {
        return Err(RuntimeImageError::Invalid(
            "entrypoint contains an unsafe path component".into(),
        ));
    }
    Ok(())
}
