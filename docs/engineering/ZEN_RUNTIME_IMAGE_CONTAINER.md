# ZEN Runtime Image Tool — Container Packaging

## Purpose

`rust/zen-runtime-image/Dockerfile` packages the Rust
`zen-runtime-image` verifier/publisher CLI into a versioned Linux
container image.

This image is a **trusted control-plane utility**. It is not a sandbox
workload image, does not contain a workload root filesystem, and does not
start `runsc`, Docker, or untrusted code.

The tool retains its existing responsibilities:

- Compute a bounded content digest for a runtime root filesystem.
- Verify a protected local runtime manifest.
- Verify a previously published runtime image.
- Materialize or publish a runtime image using the existing descriptor-relative
  filesystem implementation.

## Build

Run from the repository root:

```bash
docker build \
  --file rust/zen-runtime-image/Dockerfile \
  --tag zen-runtime-image:local \
  .
```

The builder uses the crate's minimum supported Rust compiler line and the
runtime stage uses Debian Bookworm. Cargo dependencies are locked by
`Cargo.lock`. The `rust:1.85-bookworm` and `debian:bookworm-slim` base-image
tags are not digest-pinned, so the complete image is **not bit-for-bit
reproducible across time**. Pin verified base-image digests before a release
that requires immutable supply-chain inputs.

## Smoke test

The following checks the packaged CLI against an empty, read-only rootfs
directory without network access:

```bash
set -euo pipefail
mkdir -p artifacts/empty-rootfs
docker run --rm \
  --network none \
  --read-only \
  --cap-drop ALL \
  --security-opt no-new-privileges:true \
  --pids-limit 64 \
  --memory 256m \
  --cpus 1 \
  --mount "type=bind,src=$PWD/artifacts/empty-rootfs,dst=/input,readonly" \
  zen-runtime-image:local digest /input
```

The container runs as UID/GID 65532. Bind-mounted input and output paths
must be accessible to that identity. Do not mount host credentials, Docker
socket, repository write credentials, or unrelated host paths.

## Security and verification boundary

- The image runs as a non-root user and has no default network requirement.
- The image is not granted extra Linux capabilities.
- The image does not establish gVisor host compatibility or sandbox isolation.
- A successful image build or digest smoke test does not prove runtime-image
  publisher authentication, signature verification, or immutable storage
  against a privileged host administrator.
- Do not use this utility image as the workload rootfs itself.
- The Docker build context excludes Git metadata, local credentials, and
  common development/build outputs through the repository `.dockerignore`.

The runtime-image Rust unit and integration tests remain the source of
behavioral verification. Docker packaging smoke tests only the container
entrypoint and a bounded digest operation.
