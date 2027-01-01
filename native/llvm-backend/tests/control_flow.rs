use inkwell::IntPredicate;
use inkwell::context::Context;
use zen_llvm_backend::{BackendError, LlvmBackend};

#[test]
fn builds_integer_comparison_and_conditional_branch() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_conditional");

    let i64_type = context.i64_type();
    let function_type = i64_type.fn_type(&[i64_type.into()], false);
    let function = backend
        .create_function("zen_choose", function_type)
        .unwrap();

    let entry = backend.append_block(function, "entry").unwrap();
    let then_block = backend.append_block(function, "then").unwrap();
    let else_block = backend.append_block(function, "else").unwrap();

    backend.position_at_end(entry);

    let parameter = backend.parameter(function, 0).unwrap();
    let threshold = i64_type.const_int(10, false);

    let condition = backend
        .compare_int(parameter, threshold, IntPredicate::SGT, "is_greater")
        .unwrap();

    backend
        .conditional_branch(function, condition, then_block, else_block)
        .unwrap();

    backend.position_at_end(then_block);
    backend
        .return_value(function, i64_type.const_int(1, false))
        .unwrap();

    backend.position_at_end(else_block);
    backend
        .return_value(function, i64_type.const_int(0, false))
        .unwrap();

    backend.verify().unwrap();

    let ir = backend.module().print_to_string().to_string();

    assert!(ir.contains("icmp sgt i64"));
    assert!(ir.contains("br i1"));
    assert!(ir.contains("ret i64"));
}

#[test]
fn builds_unconditional_branch() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_unconditional");

    let function_type = context.void_type().fn_type(&[], false);
    let function = backend.create_function("zen_jump", function_type).unwrap();

    let entry = backend.append_block(function, "entry").unwrap();
    let destination = backend.append_block(function, "destination").unwrap();

    backend.position_at_end(entry);
    backend.branch(function, destination).unwrap();

    backend.position_at_end(destination);
    backend.return_void(function).unwrap();

    backend.verify().unwrap();

    let ir = backend.module().print_to_string().to_string();

    assert!(ir.contains("br label"));
    assert!(ir.contains("ret void"));
}

#[test]
fn rejects_non_i1_conditional_branch_condition() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_invalid_condition");

    let function_type = context.void_type().fn_type(&[], false);
    let function = backend
        .create_function("zen_invalid_condition", function_type)
        .unwrap();

    let entry = backend.append_block(function, "entry").unwrap();
    let then_block = backend.append_block(function, "then").unwrap();
    let else_block = backend.append_block(function, "else").unwrap();

    backend.position_at_end(entry);

    let condition = context.i32_type().const_int(1, false);

    let result = backend.conditional_branch(function, condition, then_block, else_block);

    assert!(matches!(
        result,
        Err(BackendError::InvalidBranchCondition { actual_width: 32 })
    ));
}

#[test]
fn rejects_branch_target_from_another_function() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_branch_ownership");

    let function_type = context.void_type().fn_type(&[], false);

    let function_a = backend
        .create_function("function_a", function_type)
        .unwrap();

    let function_b = backend
        .create_function("function_b", function_type)
        .unwrap();

    let entry_a = backend.append_block(function_a, "entry_a").unwrap();
    let target_b = backend.append_block(function_b, "target_b").unwrap();

    backend.position_at_end(entry_a);

    let result = backend.branch(function_a, target_b);

    assert!(matches!(
        result,
        Err(BackendError::BasicBlockFunctionMismatch)
    ));
}

#[test]
fn rejects_branch_target_from_foreign_module() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_local_module");

    let function_type = context.void_type().fn_type(&[], false);
    let local_function = backend
        .create_function("local_function", function_type)
        .unwrap();

    let entry = backend.append_block(local_function, "entry").unwrap();

    let foreign_module = context.create_module("zen_foreign_module");
    let foreign_function = foreign_module.add_function("foreign_function", function_type, None);

    let foreign_block = context.append_basic_block(foreign_function, "foreign");

    backend.position_at_end(entry);

    let result = backend.branch(local_function, foreign_block);

    assert!(matches!(result, Err(BackendError::ForeignFunction)));
}

#[test]
fn rejects_integer_comparison_with_mismatched_types() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_compare_mismatch");

    let lhs = context.i64_type().const_int(10, false);
    let rhs = context.i32_type().const_int(5, false);

    let result = backend.compare_int(lhs, rhs, IntPredicate::EQ, "equal");

    assert!(matches!(result, Err(BackendError::TypeMismatch { .. })));
}

#[test]
fn rejects_integer_comparison_from_another_context() {
    let context = Context::create();
    let foreign_context = Context::create();

    let backend = LlvmBackend::new(&context, "zen_compare_context");

    let lhs = context.i64_type().const_int(10, false);
    let rhs = foreign_context.i64_type().const_int(5, false);

    let result = backend.compare_int(lhs, rhs, IntPredicate::EQ, "equal");

    assert!(matches!(result, Err(BackendError::ContextMismatch)));
}

#[test]
fn verifier_rejects_basic_block_without_terminator() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_invalid_ir");

    let function_type = context.void_type().fn_type(&[], false);
    let function = backend
        .create_function("zen_missing_terminator", function_type)
        .unwrap();

    let _entry = backend.append_block(function, "entry").unwrap();

    let result = backend.verify();

    assert!(result.is_err());
}
