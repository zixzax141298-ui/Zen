use zen_runtime_image::{RuntimeManifest, parse_manifest};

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

#[test]
fn parses_canonical_manifest_bytes() {
    let manifest = valid();
    let bytes = serde_json::to_vec(&manifest).unwrap();
    assert_eq!(parse_manifest(&bytes).unwrap(), manifest);
}

#[test]
fn rejects_duplicate_manifest_keys_including_escaped_duplicates() {
    let digest = "a".repeat(64);
    let duplicate = format!(
        r#"{{"manifest_version":1,"runtime_id":"zen-python","version":"3.12.1","rootfs_sha256":"{digest}","rootfs_sha256":"{digest}","entrypoints":["usr/bin/python3"]}}"#
    );
    let error = parse_manifest(duplicate.as_bytes()).unwrap_err();
    assert!(error.to_string().contains("duplicate"), "{error}");

    let escaped = format!(
        "{{\"manifest_version\":1,\"runtime_id\":\"zen-python\",\"version\":\"3.12.1\",\"rootfs_sha256\":\"{digest}\",\"\\u0072ootfs_sha256\":\"{digest}\",\"entrypoints\":[\"usr/bin/python3\"]}}"
    );
    let error = parse_manifest(escaped.as_bytes()).unwrap_err();
    assert!(error.to_string().contains("duplicate"), "{error}");
}
