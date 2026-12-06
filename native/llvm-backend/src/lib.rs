//! Experimental LLVM backend foundation for ZEN.
//!
//! This crate is intentionally isolated from the production C backend.
//! It provides LLVM module construction, verification, typed storage
//! slots, and bitcode serialization.

mod backend;

pub use backend::{LlvmBackend, Slot, SlotError};
