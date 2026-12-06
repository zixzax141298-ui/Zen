use std::fmt;
use std::path::Path;

use inkwell::IntPredicate;
use inkwell::basic_block::BasicBlock;
use inkwell::builder::{Builder, BuilderError};
use inkwell::context::Context;
use inkwell::module::Module;
use inkwell::types::{BasicType, BasicTypeEnum, FunctionType};
use inkwell::values::{
    BasicValue, BasicValueEnum, FunctionValue, InstructionValue, IntValue, PointerValue,
};

/// A typed memory slot.
///
/// LLVM 15+ uses opaque pointers. Therefore, the pointer and its
/// logical storage type must be tracked separately.
#[derive(Clone, Copy)]
pub struct Slot<'ctx> {
    ptr: PointerValue<'ctx>,
    ty: BasicTypeEnum<'ctx>,
}

impl<'ctx> Slot<'ctx> {
    /// Allocate storage for `ty` at the builder's current position.
    ///
    /// Callers are responsible for positioning the builder in the
    /// intended basic block. Entry-block allocation is recommended
    /// for values that may later be promoted by LLVM optimization.
    pub fn allocate<T>(builder: &Builder<'ctx>, ty: T, name: &str) -> Result<Self, BuilderError>
    where
        T: BasicType<'ctx> + Copy,
    {
        let ptr = builder.build_alloca(ty, name)?;

        Ok(Self {
            ptr,
            ty: ty.as_basic_type_enum(),
        })
    }

    /// Return the opaque LLVM pointer.
    pub fn pointer(&self) -> PointerValue<'ctx> {
        self.ptr
    }

    /// Return the logical storage type.
    pub fn storage_type(&self) -> BasicTypeEnum<'ctx> {
        self.ty
    }

    /// Load a value using the explicitly retained storage type.
    pub fn load(
        &self,
        builder: &Builder<'ctx>,
        name: &str,
    ) -> Result<BasicValueEnum<'ctx>, BuilderError> {
        builder.build_load(self.ty, self.ptr, name)
    }

    /// Store a value after checking its LLVM type.
    pub fn store<V>(
        &self,
        builder: &Builder<'ctx>,
        value: V,
    ) -> Result<InstructionValue<'ctx>, SlotError>
    where
        V: BasicValue<'ctx>,
    {
        let actual_type = value.as_basic_value_enum().get_type();

        if actual_type != self.ty {
            return Err(SlotError::TypeMismatch {
                expected: self.ty.to_string(),
                actual: actual_type.to_string(),
            });
        }

        builder
            .build_store(self.ptr, value)
            .map_err(SlotError::Builder)
    }
}

/// Errors produced by typed slot operations.
#[derive(Debug)]
pub enum SlotError {
    TypeMismatch { expected: String, actual: String },
    Builder(BuilderError),
}

impl fmt::Display for SlotError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::TypeMismatch { expected, actual } => {
                write!(
                    formatter,
                    "slot type mismatch: expected {expected}, got {actual}"
                )
            }
            Self::Builder(error) => write!(formatter, "LLVM builder error: {error}"),
        }
    }
}

impl std::error::Error for SlotError {}

/// Errors produced by LLVM function and instruction construction.
#[derive(Debug)]
pub enum BackendError {
    ParameterOutOfRange { index: u32, count: u32 },
    TypeMismatch { expected: String, actual: String },
    ReturnTypeMismatch { expected: String, actual: String },
    ForeignFunction,
    ContextMismatch,
    VoidReturnValue,
    MissingReturnValue,
    NoInsertionBlock,
    FunctionMismatch,
    InvalidBranchCondition { actual_width: u32 },
    ForeignBasicBlock,
    BasicBlockFunctionMismatch,
    Builder(BuilderError),
}

impl fmt::Display for BackendError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::ParameterOutOfRange { index, count } => {
                write!(
                    formatter,
                    "parameter index {index} is out of range for {count} parameters"
                )
            }
            Self::TypeMismatch { expected, actual } => {
                write!(
                    formatter,
                    "type mismatch: expected {expected}, got {actual}"
                )
            }
            Self::ReturnTypeMismatch { expected, actual } => {
                write!(
                    formatter,
                    "return type mismatch: expected {expected}, got {actual}"
                )
            }
            Self::ForeignFunction => {
                write!(formatter, "function does not belong to this backend module")
            }
            Self::ContextMismatch => write!(
                formatter,
                "LLVM value or type belongs to a different context"
            ),
            Self::VoidReturnValue => {
                write!(formatter, "cannot return a value from a void function")
            }
            Self::MissingReturnValue => {
                write!(formatter, "non-void function requires a return value")
            }
            Self::NoInsertionBlock => {
                write!(formatter, "builder has no active insertion block")
            }
            Self::FunctionMismatch => {
                write!(
                    formatter,
                    "active insertion block belongs to a different function"
                )
            }
            Self::InvalidBranchCondition { actual_width } => {
                write!(
                    formatter,
                    "conditional branch requires i1, got i{actual_width}"
                )
            }
            Self::ForeignBasicBlock => {
                write!(formatter, "basic block has no owning function")
            }
            Self::BasicBlockFunctionMismatch => {
                write!(formatter, "branch target belongs to a different function")
            }
            Self::Builder(error) => write!(formatter, "LLVM builder error: {error}"),
        }
    }
}

impl std::error::Error for BackendError {}

/// Minimal LLVM backend owner.
///
/// The Context is borrowed from the caller. The Module and Builder
/// are owned by this backend and share the Context lifetime.
pub struct LlvmBackend<'ctx> {
    context: &'ctx Context,
    module: Module<'ctx>,
    builder: Builder<'ctx>,
}

impl<'ctx> LlvmBackend<'ctx> {
    /// Create a module and builder using an existing LLVM Context.
    pub fn new(context: &'ctx Context, module_name: &str) -> Self {
        Self {
            context,
            module: context.create_module(module_name),
            builder: context.create_builder(),
        }
    }

    /// Access the LLVM module.
    pub fn module(&self) -> &Module<'ctx> {
        &self.module
    }

    /// Access the LLVM instruction builder.
    pub fn builder(&self) -> &Builder<'ctx> {
        &self.builder
    }

    /// Create a function in this backend's module.
    pub fn create_function(
        &self,
        name: &str,
        function_type: FunctionType<'ctx>,
    ) -> Result<FunctionValue<'ctx>, BackendError> {
        if function_type.get_context() != *self.context {
            return Err(BackendError::ContextMismatch);
        }

        Ok(self.module.add_function(name, function_type, None))
    }

    /// Append a basic block to a function owned by this backend.
    pub fn append_block(
        &self,
        function: FunctionValue<'ctx>,
        name: &str,
    ) -> Result<BasicBlock<'ctx>, BackendError> {
        self.ensure_owned_function(function)?;
        Ok(self.context.append_basic_block(function, name))
    }

    /// Position the builder at the end of a basic block.
    pub fn position_at_end(&self, block: BasicBlock<'ctx>) {
        self.builder.position_at_end(block);
    }

    /// Retrieve an integer function parameter by zero-based index.
    pub fn parameter(
        &self,
        function: FunctionValue<'ctx>,
        index: u32,
    ) -> Result<IntValue<'ctx>, BackendError> {
        self.ensure_owned_function(function)?;

        let count = function.count_params();

        if index >= count {
            return Err(BackendError::ParameterOutOfRange { index, count });
        }

        let value = function
            .get_nth_param(index)
            .ok_or(BackendError::ParameterOutOfRange { index, count })?;

        match value {
            BasicValueEnum::IntValue(integer) => Ok(integer),
            other => Err(BackendError::TypeMismatch {
                expected: "integer".to_owned(),
                actual: other.get_type().to_string(),
            }),
        }
    }

    /// Build a typed integer addition.
    pub fn add(
        &self,
        lhs: IntValue<'ctx>,
        rhs: IntValue<'ctx>,
        name: &str,
    ) -> Result<IntValue<'ctx>, BackendError> {
        self.ensure_integer_context(lhs)?;
        self.ensure_integer_context(rhs)?;

        if lhs.get_type() != rhs.get_type() {
            return Err(BackendError::TypeMismatch {
                expected: lhs.get_type().to_string(),
                actual: rhs.get_type().to_string(),
            });
        }

        self.builder
            .build_int_add(lhs, rhs, name)
            .map_err(BackendError::Builder)
    }

    /// Build a typed integer subtraction.
    pub fn sub(
        &self,
        lhs: IntValue<'ctx>,
        rhs: IntValue<'ctx>,
        name: &str,
    ) -> Result<IntValue<'ctx>, BackendError> {
        self.ensure_integer_context(lhs)?;
        self.ensure_integer_context(rhs)?;

        if lhs.get_type() != rhs.get_type() {
            return Err(BackendError::TypeMismatch {
                expected: lhs.get_type().to_string(),
                actual: rhs.get_type().to_string(),
            });
        }

        self.builder
            .build_int_sub(lhs, rhs, name)
            .map_err(BackendError::Builder)
    }

    /// Build a typed integer multiplication.
    pub fn mul(
        &self,
        lhs: IntValue<'ctx>,
        rhs: IntValue<'ctx>,
        name: &str,
    ) -> Result<IntValue<'ctx>, BackendError> {
        self.ensure_integer_context(lhs)?;
        self.ensure_integer_context(rhs)?;

        if lhs.get_type() != rhs.get_type() {
            return Err(BackendError::TypeMismatch {
                expected: lhs.get_type().to_string(),
                actual: rhs.get_type().to_string(),
            });
        }

        self.builder
            .build_int_mul(lhs, rhs, name)
            .map_err(BackendError::Builder)
    }

    /// Compare two integers using an LLVM integer predicate.
    pub fn compare_int(
        &self,
        lhs: IntValue<'ctx>,
        rhs: IntValue<'ctx>,
        predicate: IntPredicate,
        name: &str,
    ) -> Result<IntValue<'ctx>, BackendError> {
        self.ensure_integer_context(lhs)?;
        self.ensure_integer_context(rhs)?;

        if lhs.get_type() != rhs.get_type() {
            return Err(BackendError::TypeMismatch {
                expected: lhs.get_type().to_string(),
                actual: rhs.get_type().to_string(),
            });
        }

        self.builder
            .build_int_compare(predicate, lhs, rhs, name)
            .map_err(BackendError::Builder)
    }

    /// Build an unconditional branch to a block in the current function.
    pub fn branch(
        &self,
        function: FunctionValue<'ctx>,
        destination: BasicBlock<'ctx>,
    ) -> Result<InstructionValue<'ctx>, BackendError> {
        self.ensure_current_function(function)?;
        self.ensure_block_belongs_to_function(destination, function)?;

        self.builder
            .build_unconditional_branch(destination)
            .map_err(BackendError::Builder)
    }

    /// Build a conditional branch to two blocks in the current function.
    ///
    /// LLVM requires conditional branch conditions to be exactly i1.
    pub fn conditional_branch(
        &self,
        function: FunctionValue<'ctx>,
        condition: IntValue<'ctx>,
        then_block: BasicBlock<'ctx>,
        else_block: BasicBlock<'ctx>,
    ) -> Result<InstructionValue<'ctx>, BackendError> {
        self.ensure_current_function(function)?;
        self.ensure_integer_context(condition)?;

        let actual_width = condition.get_type().get_bit_width();

        if actual_width != 1 {
            return Err(BackendError::InvalidBranchCondition { actual_width });
        }

        self.ensure_block_belongs_to_function(then_block, function)?;
        self.ensure_block_belongs_to_function(else_block, function)?;

        self.builder
            .build_conditional_branch(condition, then_block, else_block)
            .map_err(BackendError::Builder)
    }

    fn ensure_owned_function(&self, function: FunctionValue<'ctx>) -> Result<(), BackendError> {
        if self
            .module
            .get_functions()
            .any(|candidate| candidate == function)
        {
            Ok(())
        } else {
            Err(BackendError::ForeignFunction)
        }
    }

    fn ensure_integer_context(&self, value: IntValue<'ctx>) -> Result<(), BackendError> {
        if value.get_type().get_context() == *self.context {
            Ok(())
        } else {
            Err(BackendError::ContextMismatch)
        }
    }

    fn ensure_block_belongs_to_function(
        &self,
        block: BasicBlock<'ctx>,
        function: FunctionValue<'ctx>,
    ) -> Result<(), BackendError> {
        let parent = block.get_parent().ok_or(BackendError::ForeignBasicBlock)?;

        self.ensure_owned_function(parent)?;

        if parent != function {
            return Err(BackendError::BasicBlockFunctionMismatch);
        }

        Ok(())
    }

    /// Ensure the builder is positioned inside the requested function.
    fn ensure_current_function(&self, function: FunctionValue<'ctx>) -> Result<(), BackendError> {
        self.ensure_owned_function(function)?;

        let block = self
            .builder
            .get_insert_block()
            .ok_or(BackendError::NoInsertionBlock)?;

        let parent = block.get_parent().ok_or(BackendError::NoInsertionBlock)?;

        if parent != function {
            return Err(BackendError::FunctionMismatch);
        }

        Ok(())
    }

    /// Build a return instruction after validating the function return type.
    pub fn return_value<V>(
        &self,
        function: FunctionValue<'ctx>,
        value: V,
    ) -> Result<(), BackendError>
    where
        V: BasicValue<'ctx>,
    {
        self.ensure_current_function(function)?;

        let actual_type = value.as_basic_value_enum().get_type();
        let expected_type = function.get_type().get_return_type();

        let Some(expected_type) = expected_type else {
            return Err(BackendError::VoidReturnValue);
        };

        if expected_type != actual_type {
            return Err(BackendError::ReturnTypeMismatch {
                expected: expected_type.to_string(),
                actual: actual_type.to_string(),
            });
        }

        self.builder
            .build_return(Some(&value))
            .map(|_| ())
            .map_err(BackendError::Builder)
    }

    /// Build a void return instruction after validating the function type.
    pub fn return_void(&self, function: FunctionValue<'ctx>) -> Result<(), BackendError> {
        self.ensure_current_function(function)?;

        if function.get_type().get_return_type().is_some() {
            return Err(BackendError::MissingReturnValue);
        }

        self.builder
            .build_return(None)
            .map(|_| ())
            .map_err(BackendError::Builder)
    }

    /// Verify the generated LLVM module.
    pub fn verify(&self) -> Result<(), String> {
        self.module.verify().map_err(|error| error.to_string())
    }

    /// Serialize the module to LLVM bitcode.
    ///
    /// Returns an error when LLVM cannot write the requested file.
    pub fn write_bitcode(&self, path: impl AsRef<Path>) -> Result<(), String> {
        if self.module.write_bitcode_to_path(path) {
            Ok(())
        } else {
            Err("LLVM failed to write bitcode".to_owned())
        }
    }
}
