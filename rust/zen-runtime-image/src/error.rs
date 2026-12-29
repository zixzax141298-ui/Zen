use std::{fmt, io};

#[derive(Debug)]
pub enum RuntimeImageError {
    Io(io::Error),
    Invalid(String),
    Integrity(String),
    Unsupported(String),
}

impl fmt::Display for RuntimeImageError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Io(e) => write!(f, "I/O error: {e}"),
            Self::Invalid(s) => write!(f, "invalid input: {s}"),
            Self::Integrity(s) => write!(f, "integrity failure: {s}"),
            Self::Unsupported(s) => write!(f, "unsupported platform or operation: {s}"),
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
