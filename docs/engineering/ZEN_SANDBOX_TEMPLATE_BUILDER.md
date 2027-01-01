# ZEN Sandbox Template Builder (prepared-rootfs MVP)

## Purpose

The template builder turns a **prepared sandbox root filesystem** into a versioned,
integrity-checked ZEN runtime image. It reuses the existing `zen-runtime-image`
publisher and store; it does not create a second image format or storage path.

The first implementation deliberately covers the trusted packaging/publication
boundary only. It does **not** execute Dockerfiles, shell commands, package
managers, or other user-controlled build steps.

## E2B architectural mapping

E2B's template flow separates template definition/building from the Firecracker
orchestrator. Its current runtime architecture builds templates in dedicated
Firecracker build VMs, then stores the resulting root filesystem and snapshot
artifacts. ZEN adopts the separation and the immutable, content-identified
template publication boundary, but does not claim to implement E2B's build VM,
memory snapshot, or fast-resume path.

For ZEN, the intended future flow is:

1. A template definition is accepted by the control plane.
2. An isolated build worker (future component) executes approved build steps.
3. The worker exports a prepared rootfs to a private staging area.
4. This publisher validates the OCI mountpoint layout, computes the rootfs digest,
   creates a protected manifest, and publishes through the existing runtime-image
   store.
5. The runtime verifies the published image before materialization.

Until an isolated build worker exists, step 2 is **NOT_IMPLEMENTED**. Do not run
untrusted Dockerfiles with the host Docker daemon or treat Docker build isolation
as a security boundary.

## Template specification

The CLI reads one JSON document from standard input (maximum 64 KiB):

```json
{
  "template_version": 1,
  "runtime_id": "zen-python",
  "version": "3.12.1",
  "entrypoints": ["usr/bin/python3"]
}
```

Unknown fields, duplicate JSON keys, unsafe identifiers, invalid versions, empty
entrypoint lists, duplicate entrypoints, absolute paths, and path traversal are
rejected.

## Build and publish a prepared rootfs

Run the publisher as the non-root service account that owns the private trust
and runtime-store directories. Both directories must be owned by that account
and have mode `0700`. The source rootfs, trust directory, and runtime store
must be disjoint directories.

Example:

```bash
install -d -m 0700 "$HOME/.zen/template-trust" "$HOME/.zen/runtime-store"

cat > template-spec.json <<'JSON'
{
  "template_version": 1,
  "runtime_id": "zen-python",
  "version": "3.12.1",
  "entrypoints": ["usr/bin/python3"]
}
JSON

cat template-spec.json | zen-runtime-image template-build \
  /absolute/path/to/prepared-rootfs \
  "$HOME/.zen/template-trust" \
  "$HOME/.zen/runtime-store"
```

The command returns JSON with `status=TEMPLATE_PUBLISHED`, the rootfs digest,
the published path, and the generated private manifest path. The manifest is
retained in the trust directory for auditability. Re-publishing an existing
runtime ID/version is rejected by the immutable publisher.

## Security and evidence boundaries

- The publisher refuses to run as UID 0.
- The source rootfs must contain empty `/dev`, `/proc`, `/tmp`, and
  `/workspace` mountpoint directories.
- Existing descriptor-relative traversal, symlink rejection, special-file
  rejection, hard-link rejection, setuid/setgid rejection, size/entry limits,
  digest verification, immutable publication modes, and post-publication
  verification remain in force.
- The template manifest is a protected local manifest, **not** a cryptographic
  publisher signature. The digest proves content identity, not publisher
  authenticity.
- The template builder does not execute workload entrypoints.
- This feature does not prove gVisor enforcement, Firecracker isolation, process
  termination, cgroup enforcement, network isolation, or production readiness.
- Dockerfile execution in an isolated Firecracker build worker, template snapshot
  creation, snapshot storage, and runtime restore are future work.

## Tests

```bash
cargo fmt --manifest-path rust/zen-runtime-image/Cargo.toml -- --check
cargo test --locked --manifest-path rust/zen-runtime-image/Cargo.toml
```
