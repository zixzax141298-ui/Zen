use inkwell::context::Context;
use zen_llvm_backend::{BackendError, LlvmBackend};

#[test]
fn builds_function_with_parameters_and_integer_add() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_function_add");

    let i64_type = context.i64_type();
    let function_type = i64_type.fn_type(&[i64_type.into(), i64_type.into()], false);

    let function = backend.create_function("zen_add", function_type).unwrap();
    let entry = backend.append_block(function, "entry").unwrap();
    backend.position_at_end(entry);

    let lhs = backend.parameter(function, 0).unwrap();
    let rhs = backend.parameter(function, 1).unwrap();

    let result = backend.add(lhs, rhs, "sum").unwrap();
    backend.return_value(function, result).unwrap();

    backend.verify().unwrap();

    let ir = backend.module().print_to_string().to_string();

    assert!(ir.contains("define i64 @zen_add(i64"));
    assert!(ir.contains("add i64"));
    assert!(ir.contains("ret i64"));
}

#[test]
fn builds_integer_subtraction_and_multiplication() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_arithmetic");

    let i64_type = context.i64_type();
    let function_type = i64_type.fn_type(&[i64_type.into(), i64_type.into()], false);

    let function = backend
        .create_function("zen_arithmetic", function_type)
        .unwrap();
    let entry = backend.append_block(function, "entry").unwrap();
    backend.position_at_end(entry);

    let lhs = backend.parameter(function, 0).unwrap();
    let rhs = backend.parameter(function, 1).unwrap();

    let difference = backend.sub(lhs, rhs, "difference").unwrap();
    let product = backend.mul(difference, rhs, "product").unwrap();

    backend.return_value(function, product).unwrap();
    backend.verify().unwrap();

    let ir = backend.module().print_to_string().to_string();

    assert!(ir.contains("sub i64"));
    assert!(ir.contains("mul i64"));
}

#[test]
fn rejects_parameter_index_out_of_range() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_parameter_bounds");

    let i64_type = context.i64_type();
    let function_type = i64_type.fn_type(&[i64_type.into()], false);

    let function = backend
        .create_function("zen_one_param", function_type)
        .unwrap();

    let result = backend.parameter(function, 1);

    assert!(matches!(
        result,
        Err(BackendError::ParameterOutOfRange { .. })
    ));
}

#[test]
fn rejects_arithmetic_with_mismatched_integer_types() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_type_mismatch");

    let i64_type = context.i64_type();
    let i32_type = context.i32_type();

    let function_type = i64_type.fn_type(&[i64_type.into(), i32_type.into()], false);

    let function = backend
        .create_function("zen_mismatch", function_type)
        .unwrap();
    let entry = backend.append_block(function, "entry").unwrap();
    backend.position_at_end(entry);

    let lhs = backend.parameter(function, 0).unwrap();
    let rhs = backend.parameter(function, 1).unwrap();

    let result = backend.add(lhs, rhs, "invalid_sum");

    assert!(matches!(result, Err(BackendError::TypeMismatch { .. })));
}

#[test]
fn rejects_return_value_for_void_function() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_void_return");

    let void_type = context.void_type();
    let i64_type = context.i64_type();

    let function_type = void_type.fn_type(&[], false);
    let function = backend.create_function("zen_void", function_type).unwrap();
    let entry = backend.append_block(function, "entry").unwrap();
    backend.position_at_end(entry);

    let value = i64_type.const_int(42, false);
    let result = backend.return_value(function, value);

    assert!(matches!(result, Err(BackendError::VoidReturnValue)));
}

#[test]
fn builds_and_verifies_void_return() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_void_function");

    let function_type = context.void_type().fn_type(&[], false);
    let function = backend.create_function("zen_void", function_type).unwrap();
    let entry = backend.append_block(function, "entry").unwrap();
    backend.position_at_end(entry);

    backend.return_void(function).unwrap();
    backend.verify().unwrap();

    let ir = backend.module().print_to_string().to_string();

    assert!(ir.contains("define void @zen_void"));
    assert!(ir.contains("ret void"));
}

#[test]
fn rejects_return_value_with_mismatched_type() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_return_mismatch");

    let i64_type = context.i64_type();
    let i32_type = context.i32_type();

    let function_type = i64_type.fn_type(&[], false);
    let function = backend
        .create_function("zen_return_mismatch", function_type)
        .unwrap();
    let entry = backend.append_block(function, "entry").unwrap();
    backend.position_at_end(entry);

    let value = i32_type.const_int(42, false);
    let result = backend.return_value(function, value);

    assert!(matches!(
        result,
        Err(BackendError::ReturnTypeMismatch { .. })
    ));
}

#[test]
fn rejects_void_return_for_non_void_function() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_missing_return");

    let function_type = context.i64_type().fn_type(&[], false);
    let function = backend
        .create_function("zen_missing_return", function_type)
        .unwrap();
    let entry = backend.append_block(function, "entry").unwrap();
    backend.position_at_end(entry);

    let result = backend.return_void(function);

    assert!(matches!(result, Err(BackendError::MissingReturnValue)));
}

#[test]
fn rejects_non_integer_function_parameter() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_float_parameter");

    let float_type = context.f32_type();
    let function_type = float_type.fn_type(&[float_type.into()], false);
    let function = backend
        .create_function("zen_float_parameter", function_type)
        .unwrap();

    let result = backend.parameter(function, 0);

    assert!(matches!(result, Err(BackendError::TypeMismatch { .. })));
}

#[test]
fn rejects_return_without_insertion_block() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_no_insertion_block");

    let function_type = context.void_type().fn_type(&[], false);
    let function = backend
        .create_function("zen_no_block", function_type)
        .unwrap();

    let result = backend.return_void(function);

    assert!(matches!(result, Err(BackendError::NoInsertionBlock)));
}

#[test]
fn rejects_void_return_for_different_function() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_function_mismatch");

    let function_type = context.void_type().fn_type(&[], false);

    let function_a = backend
        .create_function("zen_function_a", function_type)
        .unwrap();
    let function_b = backend
        .create_function("zen_function_b", function_type)
        .unwrap();

    let block_a = backend.append_block(function_a, "entry").unwrap();
    backend.position_at_end(block_a);

    let result = backend.return_void(function_b);

    assert!(matches!(result, Err(BackendError::FunctionMismatch)));
}

#[test]
fn rejects_value_return_for_different_function() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_value_function_mismatch");

    let i64_type = context.i64_type();
    let function_type = i64_type.fn_type(&[], false);

    let function_a = backend
        .create_function("zen_value_a", function_type)
        .unwrap();
    let function_b = backend
        .create_function("zen_value_b", function_type)
        .unwrap();

    let block_a = backend.append_block(function_a, "entry").unwrap();
    backend.position_at_end(block_a);

    let value = i64_type.const_int(42, false);
    let result = backend.return_value(function_b, value);

    assert!(matches!(result, Err(BackendError::FunctionMismatch)));
}

#[test]
fn rejects_function_from_another_module() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_owned_module");
    let foreign_module = context.create_module("zen_foreign_module");
    let function_type = context.void_type().fn_type(&[], false);
    let foreign_function = foreign_module.add_function("foreign_function", function_type, None);

    let result = backend.append_block(foreign_function, "entry");

    assert!(matches!(result, Err(BackendError::ForeignFunction)));
}

#[test]
fn rejects_function_type_from_another_context() {
    let backend_context = Context::create();
    let foreign_context = Context::create();
    let backend = LlvmBackend::new(&backend_context, "zen_context_check");
    let foreign_type = foreign_context.void_type().fn_type(&[], false);

    let result = backend.create_function("foreign_type_function", foreign_type);

    assert!(matches!(result, Err(BackendError::ContextMismatch)));
}

#[test]
fn rejects_integer_operand_from_another_context() {
    let context = Context::create();
    let foreign_context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_foreign_operand");
    let local_value = context.i64_type().const_int(1, false);
    let foreign_value = foreign_context.i64_type().const_int(2, false);

    let result = backend.add(local_value, foreign_value, "invalid_sum");

    assert!(matches!(result, Err(BackendError::ContextMismatch)));
}

#[test]
fn rejects_add_without_insertion_point() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_add_no_position");
    let ty = context.i64_type();
    let lhs = ty.const_int(1, false);
    let rhs = ty.const_int(2, false);

    let result = backend.add(lhs, rhs, "sum");

    assert!(matches!(result, Err(BackendError::Builder(_))));
}

#[test]
fn rejects_sub_without_insertion_point() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_sub_no_position");
    let ty = context.i64_type();
    let lhs = ty.const_int(1, false);
    let rhs = ty.const_int(2, false);

    let result = backend.sub(lhs, rhs, "difference");

    assert!(matches!(result, Err(BackendError::Builder(_))));
}

#[test]
fn rejects_mul_without_insertion_point() {
    let context = Context::create();
    let backend = LlvmBackend::new(&context, "zen_mul_no_position");
    let ty = context.i64_type();
    let lhs = ty.const_int(1, false);
    let rhs = ty.const_int(2, false);

    let result = backend.mul(lhs, rhs, "product");

    assert!(matches!(result, Err(BackendError::Builder(_))));
}
