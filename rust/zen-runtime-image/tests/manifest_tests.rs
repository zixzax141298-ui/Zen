use zen_runtime_image::RuntimeManifest;

fn valid() -> RuntimeManifest {
    RuntimeManifest {
        manifest_version: 1,
        runtime_id: "zen-python".into(),
        version: "3.12.1".into(),
        rootfs_sha256: "a".repeat(64),
        entrypoints: vec!["usr/bin/python3".into()],
    }
}

#[test]
fn accepts_canonical_manifest() {
    assert!(valid().validate().is_ok());
}

#[test]
fn rejects_path_traversal_entrypoint() {
    let mut m = valid();
    m.entrypoints = vec!["../../bin/sh".into()];
    assert!(m.validate().is_err());
}

#[test]
fn rejects_absolute_entrypoint() {
    let mut m = valid();
    m.entrypoints = vec!["/usr/bin/python3".into()];
    assert!(m.validate().is_err());
}

#[test]
fn rejects_duplicate_entrypoints() {
    let mut m = valid();
    m.entrypoints = vec!["usr/bin/python3".into(), "usr/bin/python3".into()];
    assert!(m.validate().is_err());
}

#[test]
fn rejects_unknown_manifest_fields() {
    let json = format!(
        r#"{{"manifest_version":1,"runtime_id":"zen-python","version":"3.12.1","rootfs_sha256":"{}","entrypoints":["usr/bin/python3"],"publisher":"untrusted"}}"#,
        "a".repeat(64)
    );
    assert!(serde_json::from_str::<RuntimeManifest>(&json).is_err());
}

#[test]
fn rejects_uppercase_or_invalid_digest() {
    let mut m = valid();
    m.rootfs_sha256 = "A".repeat(64);
    assert!(m.validate().is_err());
}
