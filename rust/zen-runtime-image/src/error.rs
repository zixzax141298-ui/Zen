use std::{fmt, io};

#[derive(Debug)]
pub enum RuntimeImageError {
    Io(io::Error),
    Invalid(String),
    Integrity(String),
    Unsupported(String),
    OperationAndCleanup {
        operation: Box<RuntimeImageError>,
        cleanup: Box<RuntimeImageError>,
    },
    PublicationDurabilityUnconfirmed {
        runtime_id: String,
        version: String,
        published_path: String,
        cause: Box<RuntimeImageError>,
    },
}

impl fmt::Display for RuntimeImageError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Io(e) => write!(f, "I/O error: {e}"),
            Self::Invalid(s) => write!(f, "invalid input: {s}"),
            Self::Integrity(s) => write!(f, "integrity failure: {s}"),
            Self::Unsupported(s) => write!(f, "unsupported platform or operation: {s}"),
            Self::OperationAndCleanup { operation, cleanup } => {
                write!(
                    f,
                    "operation failed: {operation}; cleanup also failed: {cleanup}"
                )
            }
            Self::PublicationDurabilityUnconfirmed {
                runtime_id,
                version,
                published_path,
                cause,
            } => {
                write!(
                    f,
                    "publication namespace update completed but durability is unconfirmed for {runtime_id}@{version} at {published_path}: {cause}"
                )
            }
        }
    }
}

impl std::error::Error for RuntimeImageError {}
impl From<io::Error> for RuntimeImageError {
    fn from(value: io::Error) -> Self {
        Self::Io(value)
    }
}

pub type Result<T> = std::result::Result<T, RuntimeImageError>;
