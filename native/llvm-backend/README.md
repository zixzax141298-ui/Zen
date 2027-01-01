# ZEN LLVM Backend (Experimental)

An isolated experimental foundation for LLVM integration.

## Current capabilities

- Owns an LLVM module and instruction builder.
- Uses an externally owned LLVM Context.
- Tracks opaque pointers separately from logical storage types.
- Provides typed slot allocation, load, and store operations.
- Rejects mismatched slot stores before emitting LLVM instructions.
- Verifies generated LLVM modules.
- Exports LLVM bitcode.

## Toolchain

- Rust 1.85 or newer
- Inkwell 0.11.0
- LLVM 21.1.x
- LLVM shared-library linking

Selected Inkwell feature: `llvm21-1-prefer-dynamic`.

## Scope and limitations

This crate does not yet:

- Consume ZEN MIR or the existing Python IR.
- Replace or modify the production C backend.
- Compile complete ZEN programs.
- Implement target-machine object emission.
- Implement runtime integration or execution.
- Claim performance improvements over the C backend.

This is an experimental LLVM API and module-verification
foundation, not a production compiler backend.

## Testing

From the repository root:

```bash
LLVM_SYS_211_PREFIX="$PREFIX" \
cargo test --manifest-path native/llvm-backend/Cargo.toml
```
