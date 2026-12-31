use std::{env, io::Read, os::fd::AsRawFd};
use zen_runtime_image::{
    RuntimeImageError,
    filesystem,
    publish::{materialize, publish, verify_manifest, verify_published},
    template::{build_template, parse_template_spec},
};

fn usage() -> ! {
    eprintln!(
        "usage:\n  zen-runtime-image digest <rootfs-directory>\n  zen-runtime-image verify-manifest <trust-dir> <manifest-relative-path>\n  zen-runtime-image verify-image <store-dir> <runtime-id> <version>\n  zen-runtime-image materialize <store-dir> <runtime-id> <version> <empty-target-rootfs>\n  zen-runtime-image publish <source-rootfs> <trust-dir> <manifest-relative-path> <store-dir>\n  zen-runtime-image template-build <prepared-rootfs> <trust-dir> <store-dir> < template-spec.json"
    );
    std::process::exit(2);
}

fn template_build(args: &[String]) -> zen_runtime_image::Result<serde_json::Value> {
    let mut bytes = Vec::new();
    std::io::stdin()
        .take(64 * 1024 + 1)
        .read_to_end(&mut bytes)?;
    if bytes.len() > 64 * 1024 {
        return Err(RuntimeImageError::Invalid(
            "template spec exceeds 64 KiB".into(),
        ));
    }
    let spec = parse_template_spec(&bytes)?;
    let report = build_template(&args[2], &args[3], &args[4], &spec)?;
    serde_json::to_value(report)
        .map_err(|e| RuntimeImageError::Invalid(format!("report serialization failed: {e}")))
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let result = match args.get(1).map(String::as_str) {
        Some("digest") if args.len() == 3 => filesystem::open_absolute_dir(&args[2])
            .and_then(|fd| {
                filesystem::hash_rootfs_fd(fd.as_raw_fd(), 100_000, 4 * 1024 * 1024 * 1024)
            })
            .map(|digest| {
                serde_json::json!({
                    "status":"DIGEST_COMPUTED",
                    "rootfs_sha256":digest,
                    "note":"digest is content identity, not publisher authentication"
                })
            }),
        Some("verify-manifest") if args.len() == 4 => verify_manifest(&args[2], &args[3])
            .map(|m| {
                serde_json::json!({
                    "status":"VERIFIED",
                    "runtime_id":m.runtime_id,
                    "version":m.version,
                    "rootfs_sha256":m.rootfs_sha256,
                    "entrypoints":m.entrypoints,
                    "trust_basis":"protected local manifest; no signature authentication"
                })
            }),
        Some("verify-image") if args.len() == 5 => verify_published(&args[2], &args[3], &args[4])
            .and_then(|r| {
                serde_json::to_value(r)
                    .map_err(|e| RuntimeImageError::Invalid(e.to_string()))
            }),
        Some("materialize") if args.len() == 6 => {
            materialize(&args[2], &args[3], &args[4], &args[5]).and_then(|r| {
                serde_json::to_value(r)
                    .map_err(|e| RuntimeImageError::Invalid(e.to_string()))
            })
        }
        Some("publish") if args.len() == 6 => {
            publish(&args[2], &args[3], &args[4], &args[5]).and_then(|r| {
                serde_json::to_value(r)
                    .map_err(|e| RuntimeImageError::Invalid(e.to_string()))
            })
        }
        Some("template-build") if args.len() == 5 => template_build(&args),
        _ => usage(),
    };
    match result {
        Ok(value) => println!("{value}"),
        Err(error) => {
            eprintln!("ZEN_RUNTIME_IMAGE_ERROR: {error}");
            std::process::exit(1);
        }
    }
}
