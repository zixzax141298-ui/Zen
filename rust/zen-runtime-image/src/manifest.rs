use serde::{Deserialize, Serialize};

use crate::error::{Result, RuntimeImageError};

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct RuntimeManifest {
    pub manifest_version: u32,
    pub runtime_id: String,
    pub version: String,
    pub rootfs_sha256: String,
    pub entrypoints: Vec<String>,
}

impl RuntimeManifest {
    pub fn validate(&self) -> Result<()> {
        if self.manifest_version != 1 {
            return Err(RuntimeImageError::Invalid(
                "unsupported manifest_version".into(),
            ));
        }
        validate_component(&self.runtime_id, "runtime_id")?;
        validate_component(&self.version, "version")?;
        if self.rootfs_sha256.len() != 64
            || !self
                .rootfs_sha256
                .bytes()
                .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        {
            return Err(RuntimeImageError::Invalid(
                "rootfs_sha256 must be 64 lowercase hexadecimal characters".into(),
            ));
        }
        if self.entrypoints.is_empty() || self.entrypoints.len() > 64 {
            return Err(RuntimeImageError::Invalid(
                "entrypoints must contain between 1 and 64 entries".into(),
            ));
        }
        let mut seen = std::collections::BTreeSet::new();
        for entry in &self.entrypoints {
            validate_relative_path(entry)?;
            if !seen.insert(entry) {
                return Err(RuntimeImageError::Invalid("duplicate entrypoint".into()));
            }
        }
        Ok(())
    }
}

pub fn parse_manifest(bytes: &[u8]) -> Result<RuntimeManifest> {
    reject_duplicate_json_keys(bytes)?;
    let manifest: RuntimeManifest = serde_json::from_slice(bytes)
        .map_err(|e| RuntimeImageError::Invalid(format!("manifest JSON rejected: {e}")))?;
    manifest.validate()?;
    Ok(manifest)
}

pub fn validate_component(value: &str, field: &str) -> Result<()> {
    if value.is_empty()
        || value.len() > 96
        || !value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'_' || b == b'-')
        || value == "."
        || value == ".."
    {
        return Err(RuntimeImageError::Invalid(format!(
            "{field} is not a safe path component"
        )));
    }
    Ok(())
}

pub fn validate_relative_path(value: &str) -> Result<()> {
    if value.is_empty()
        || value.len() > 4096
        || value.starts_with('/')
        || value.contains('\\')
        || value.as_bytes().contains(&0)
    {
        return Err(RuntimeImageError::Invalid(
            "entrypoint must be a bounded relative POSIX path".into(),
        ));
    }
    let parts: Vec<&str> = value.split('/').collect();
    if parts
        .iter()
        .any(|p| p.is_empty() || *p == "." || *p == "..")
    {
        return Err(RuntimeImageError::Invalid(
            "entrypoint contains an unsafe path component".into(),
        ));
    }
    Ok(())
}

fn json_err(msg: &str) -> RuntimeImageError {
    RuntimeImageError::Invalid(format!("manifest JSON rejected: {msg}"))
}

/// serde_json keeps the last duplicate key. Reject them before parsing so a
/// manifest cannot present one digest to a reviewer and another to the parser.
pub fn reject_duplicate_json_keys(bytes: &[u8]) -> Result<()> {
    let mut scan = JsonScan { bytes, i: 0 };
    scan.skip_ws();
    scan.value(0)?;
    scan.skip_ws();
    if scan.i != scan.bytes.len() {
        return Err(json_err("trailing data"));
    }
    Ok(())
}

struct JsonScan<'a> {
    bytes: &'a [u8],
    i: usize,
}

impl<'a> JsonScan<'a> {
    fn skip_ws(&mut self) {
        while matches!(self.bytes.get(self.i), Some(b' ' | b'\t' | b'\n' | b'\r')) {
            self.i += 1;
        }
    }

    fn peek(&self) -> Result<u8> {
        self.bytes
            .get(self.i)
            .copied()
            .ok_or_else(|| json_err("truncated JSON"))
    }

    fn bump(&mut self) -> Result<u8> {
        let byte = self.peek()?;
        self.i += 1;
        Ok(byte)
    }

    fn expect(&mut self, want: u8) -> Result<()> {
        let got = self.bump()?;
        if got != want {
            return Err(json_err("unexpected character"));
        }
        Ok(())
    }

    fn value(&mut self, depth: u32) -> Result<()> {
        if depth > 128 {
            return Err(json_err("nesting limit exceeded"));
        }
        self.skip_ws();
        match self.peek()? {
            b'{' => self.object(depth),
            b'[' => self.array(depth),
            b'"' => {
                self.string()?;
                Ok(())
            }
            b't' => self.literal(b"true"),
            b'f' => self.literal(b"false"),
            b'n' => self.literal(b"null"),
            b'-' | b'0'..=b'9' => self.number(),
            _ => Err(json_err("invalid value")),
        }
    }

    fn object(&mut self, depth: u32) -> Result<()> {
        self.expect(b'{')?;
        self.skip_ws();
        if self.peek()? == b'}' {
            self.i += 1;
            return Ok(());
        }
        let mut keys = std::collections::BTreeSet::<String>::new();
        loop {
            self.skip_ws();
            if self.peek()? != b'"' {
                return Err(json_err("object key must be a string"));
            }
            let key = self.string()?;
            if !keys.insert(key) {
                return Err(json_err("duplicate object key"));
            }
            self.skip_ws();
            self.expect(b':')?;
            self.value(depth + 1)?;
            self.skip_ws();
            match self.bump()? {
                b',' => continue,
                b'}' => return Ok(()),
                _ => return Err(json_err("object is not terminated")),
            }
        }
    }

    fn array(&mut self, depth: u32) -> Result<()> {
        self.expect(b'[')?;
        self.skip_ws();
        if self.peek()? == b']' {
            self.i += 1;
            return Ok(());
        }
        loop {
            self.value(depth + 1)?;
            self.skip_ws();
            match self.bump()? {
                b',' => continue,
                b']' => return Ok(()),
                _ => return Err(json_err("array is not terminated")),
            }
        }
    }

    fn literal(&mut self, lit: &[u8]) -> Result<()> {
        if self.bytes[self.i..].starts_with(lit) {
            self.i += lit.len();
            Ok(())
        } else {
            Err(json_err("invalid literal"))
        }
    }

    fn number(&mut self) -> Result<()> {
        if self.peek()? == b'-' {
            self.i += 1;
        }
        match self.peek()? {
            b'0' => self.i += 1,
            b'1'..=b'9' => {
                self.i += 1;
                while matches!(self.bytes.get(self.i), Some(b'0'..=b'9')) {
                    self.i += 1;
                }
            }
            _ => return Err(json_err("invalid number")),
        }
        if self.bytes.get(self.i) == Some(&b'.') {
            self.i += 1;
            let start = self.i;
            while matches!(self.bytes.get(self.i), Some(b'0'..=b'9')) {
                self.i += 1;
            }
            if self.i == start {
                return Err(json_err("invalid number"));
            }
        }
        if matches!(self.bytes.get(self.i), Some(b'e' | b'E')) {
            self.i += 1;
            if matches!(self.bytes.get(self.i), Some(b'+' | b'-')) {
                self.i += 1;
            }
            let start = self.i;
            while matches!(self.bytes.get(self.i), Some(b'0'..=b'9')) {
                self.i += 1;
            }
            if self.i == start {
                return Err(json_err("invalid number"));
            }
        }
        Ok(())
    }

    fn string(&mut self) -> Result<String> {
        self.expect(b'"')?;
        let mut out = Vec::new();
        loop {
            if self.i >= self.bytes.len() {
                return Err(json_err("unterminated string"));
            }
            let byte = self.bytes[self.i];
            if byte == b'"' {
                self.i += 1;
                return String::from_utf8(out).map_err(|_| json_err("invalid utf-8"));
            }
            if byte == b'\\' {
                self.i += 1;
                match self.bump()? {
                    b'"' => out.push(b'"'),
                    b'\\' => out.push(b'\\'),
                    b'/' => out.push(b'/'),
                    b'b' => out.push(0x08),
                    b'f' => out.push(0x0c),
                    b'n' => out.push(b'\n'),
                    b'r' => out.push(b'\r'),
                    b't' => out.push(b'\t'),
                    b'u' => {
                        let ch = self.unicode_escape()?;
                        let mut buf = [0u8; 4];
                        out.extend_from_slice(ch.encode_utf8(&mut buf).as_bytes());
                    }
                    _ => return Err(json_err("invalid escape")),
                }
                continue;
            }
            if byte < 0x20 {
                return Err(json_err("unescaped control character"));
            }
            let width = match byte {
                0x00..=0x7F => 1,
                0xC2..=0xDF => 2,
                0xE0..=0xEF => 3,
                0xF0..=0xF4 => 4,
                _ => return Err(json_err("invalid utf-8")),
            };
            if self.i + width > self.bytes.len() {
                return Err(json_err("invalid utf-8"));
            }
            let slice = &self.bytes[self.i..self.i + width];
            if std::str::from_utf8(slice).is_err() {
                return Err(json_err("invalid utf-8"));
            }
            out.extend_from_slice(slice);
            self.i += width;
        }
    }

    fn unicode_escape(&mut self) -> Result<char> {
        let unit = self.hex4()?;
        if (0xD800..=0xDBFF).contains(&unit) {
            if self.bytes.get(self.i) != Some(&b'\\') || self.bytes.get(self.i + 1) != Some(&b'u') {
                return Err(json_err("lone surrogate"));
            }
            self.i += 2;
            let low = self.hex4()?;
            if !(0xDC00..=0xDFFF).contains(&low) {
                return Err(json_err("invalid surrogate pair"));
            }
            let scalar = 0x10000 + (((u32::from(unit) - 0xD800) << 10) | (u32::from(low) - 0xDC00));
            return char::from_u32(scalar).ok_or_else(|| json_err("invalid unicode scalar"));
        }
        if (0xDC00..=0xDFFF).contains(&unit) {
            return Err(json_err("lone surrogate"));
        }
        char::from_u32(u32::from(unit)).ok_or_else(|| json_err("invalid unicode scalar"))
    }

    fn hex4(&mut self) -> Result<u16> {
        let mut value = 0u16;
        for _ in 0..4 {
            let byte = self.bump()?;
            let digit = match byte {
                b'0'..=b'9' => byte - b'0',
                b'a'..=b'f' => byte - b'a' + 10,
                b'A'..=b'F' => byte - b'A' + 10,
                _ => return Err(json_err("invalid unicode escape")),
            };
            value = (value << 4) | u16::from(digit);
        }
        Ok(value)
    }
}
