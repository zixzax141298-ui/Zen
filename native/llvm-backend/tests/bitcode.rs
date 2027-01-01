use std::fs;
use std::path::PathBuf;

use inkwell::context::Context;
use zen_llvm_backend::LlvmBackend;

fn temporary_bitcode_path() -> PathBuf {
    std::env::temp_dir().join(format!(
        "zen_llvm_backend_{}_verified_module.bc",
        std::process::id()
    ))
}

#[test]
fn writes_verified_module_to_llvm_bitcode() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_bitcode_validation");

    let i64_type = context.i64_type();
    let function_type = i64_type.fn_type(&[i64_type.into()], false);

    let function = backend
        .create_function("zen_identity", function_type)
        .unwrap();

    let entry = backend.append_block(function, "entry").unwrap();
    backend.position_at_end(entry);

    let parameter = backend.parameter(function, 0).unwrap();
    backend.return_value(function, parameter).unwrap();

    backend.verify().unwrap();

    let path = temporary_bitcode_path();

    let result = (|| {
        backend.write_bitcode(&path)?;

        let bytes = fs::read(&path).map_err(|error| error.to_string())?;

        assert!(
            bytes.starts_with(b"BC\xc0\xde"),
            "output does not have the LLVM bitcode magic bytes"
        );

        assert!(
            bytes.len() > 4,
            "LLVM bitcode output must contain more than its magic bytes"
        );

        Ok::<(), String>(())
    })();

    let cleanup = fs::remove_file(&path);

    result.expect("verified module should serialize to LLVM bitcode");
    cleanup.expect("temporary bitcode file should be removable");
}
