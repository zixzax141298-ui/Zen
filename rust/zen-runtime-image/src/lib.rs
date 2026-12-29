#![cfg(any(target_os = "linux", target_os = "android"))]

pub mod error;
pub mod filesystem;
pub mod manifest;
pub mod publish;

pub use error::{Result, RuntimeImageError};
pub use manifest::{RuntimeManifest, parse_manifest};
pub use publish::{
    MaterializeReport, PublishReport, VerifyImageReport, materialize, publish, verify_manifest,
    verify_published,
};
