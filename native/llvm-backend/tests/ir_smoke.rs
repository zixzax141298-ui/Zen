use inkwell::context::Context;

use zen_llvm_backend::LlvmBackend;

#[test]
fn builds_and_verifies_a_typed_slot_module() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_llvm_smoke");

    let i64_type = context.i64_type();
    let i32_type = context.i32_type();

    let function_type = i64_type.fn_type(&[], false);
    let function = backend
        .module()
        .add_function("zen_probe", function_type, None);

    let entry = context.append_basic_block(function, "entry");
    backend.builder().position_at_end(entry);

    let slot = zen_llvm_backend::Slot::allocate(backend.builder(), i64_type, "value_slot")
        .expect("slot allocation should succeed");

    // A mismatched store must be rejected before reaching LLVM.
    let wrong_value = i32_type.const_int(7, false);

    assert!(slot.store(backend.builder(), wrong_value).is_err());

    // A correctly typed store should succeed.
    let value = i64_type.const_int(42, false);

    slot.store(backend.builder(), value)
        .expect("correctly typed store should succeed");

    let loaded = slot
        .load(backend.builder(), "loaded_value")
        .expect("slot load should succeed");

    backend
        .builder()
        .build_return(Some(&loaded))
        .expect("return instruction should succeed");

    backend
        .verify()
        .expect("generated LLVM module must be valid");

    let ir = backend.module().print_to_string().to_string();

    assert!(ir.contains("define i64 @zen_probe"));
    assert!(ir.contains("alloca i64"));
    assert!(ir.contains("store i64"));
    assert!(ir.contains("load i64"));
    assert!(ir.contains("ret i64"));
}
