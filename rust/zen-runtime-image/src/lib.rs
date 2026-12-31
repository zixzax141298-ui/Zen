#![cfg(any(target_os = "linux", target_os = "android"))]

pub mod error;
pub mod filesystem;
pub mod manifest;
pub mod publish;
pub mod template;

pub use error::{Result, RuntimeImageError};
pub use manifest::{RuntimeManifest, parse_manifest};
pub use publish::{
    MaterializeReport, PublishReport, VerifyImageReport, materialize, publish, verify_manifest,
    verify_published,
};
pub use template::{TemplateBuildReport, TemplateSpec, build_template, parse_template_spec};
