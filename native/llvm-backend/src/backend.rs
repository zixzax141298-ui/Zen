use std::fmt;
use std::path::Path;

use inkwell::builder::{Builder, BuilderError};
use inkwell::context::Context;
use inkwell::module::Module;
use inkwell::types::{BasicType, BasicTypeEnum};
use inkwell::values::{BasicValue, BasicValueEnum, InstructionValue, PointerValue};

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

/// Minimal LLVM backend owner.
///
/// The Context is borrowed from the caller. The Module and Builder
/// are owned by this backend and share the Context lifetime.
pub struct LlvmBackend<'ctx> {
    module: Module<'ctx>,
    builder: Builder<'ctx>,
}

impl<'ctx> LlvmBackend<'ctx> {
    /// Create a module and builder using an existing LLVM Context.
    pub fn new(context: &'ctx Context, module_name: &str) -> Self {
        Self {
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
