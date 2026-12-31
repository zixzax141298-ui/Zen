# Build the trusted runtime-image verifier/publisher CLI.
# This image is a control-plane utility; it is NOT a sandbox workload image.
FROM rust:1.85-bookworm AS builder

WORKDIR /build

COPY rust/zen-runtime-image/Cargo.toml ./Cargo.toml
COPY rust/zen-runtime-image/Cargo.lock ./Cargo.lock
COPY rust/zen-runtime-image/src ./src

RUN cargo build --release --locked

FROM debian:bookworm-slim AS runtime

LABEL org.opencontainers.image.title="ZEN Runtime Image Tool" \
      org.opencontainers.image.description="Non-root verifier and publisher for trusted ZEN runtime root filesystems" \
      org.opencontainers.image.source="https://github.com/zixzax141298-ui/Zen"

COPY --from=builder /build/target/release/zen-runtime-image /usr/local/bin/zen-runtime-image

WORKDIR /work
USER 65532:65532

ENTRYPOINT ["/usr/local/bin/zen-runtime-image"]
