use serde::{Deserialize, Serialize};
use uuid::Uuid;
use zeroize::{Zeroize, Zeroizing};

use super::workspace::{Output, Transfer, sha};

pub(super) const REVIEW_BYTES: usize = 256 * 1024;
pub(super) const REVIEW_ITEMS: usize = 1_000;

#[derive(Clone, Deserialize, Serialize)]
pub struct Source {
    pub id: String,
    pub revision: u32,
    pub version: u32,
}

#[derive(Clone, Deserialize, Serialize)]
pub struct Publish {
    pub source: Source,
    pub request_id: Uuid,
    pub length: usize,
    pub sha256: [u8; 32],
    #[serde(default)]
    pub preview: bool,
    #[serde(default)]
    pub confirmation: Option<Uuid>,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Mode {
    Pseudonymize,
    Anonymize,
}

#[derive(Deserialize, Serialize)]
pub struct Review {
    pub mode: Mode,
    pub replacements: Vec<Replacement>,
}

#[derive(Deserialize, Serialize)]
pub struct Span {
    pub category: String,
    pub start: usize,
    pub end: usize,
}

#[derive(Deserialize, Serialize)]
pub struct Replacement {
    #[serde(flatten)]
    pub span: Span,
    pub identity: Option<Identity>,
}

#[derive(Deserialize, Serialize)]
#[serde(tag = "choice", rename_all = "snake_case")]
pub enum Identity {
    Auto,
    New,
    Existing { token: String },
    Earlier { start: usize },
}

#[derive(Deserialize, Serialize)]
pub(super) struct Occurrence {
    pub start: usize,
    pub end: usize,
    pub original: String,
}

impl Drop for Occurrence {
    fn drop(&mut self) {
        self.original.zeroize();
    }
}

pub(super) fn scalars(text: &str) -> Vec<usize> {
    text.char_indices()
        .map(|(offset, _)| offset)
        .chain([text.len()])
        .collect()
}

pub(super) fn range(span: &Span, offsets: &[usize]) -> Result<(usize, usize), String> {
    if span.start >= span.end || span.end >= offsets.len() || span.end - span.start > 500 {
        return Err("Select a valid text range of up to 500 characters.".into());
    }
    Ok((offsets[span.start], offsets[span.end]))
}

pub(super) fn category(code: &str) -> Result<(&str, &str), String> {
    let canonical = crate::protection::canonical_category(code);
    let prefix = crate::protection::category_prefix(canonical)
        .or_else(|| crate::review::custom_entity(canonical).then(|| &canonical[7..]))
        .ok_or("Choose a supported data category.")?;
    Ok((canonical, prefix))
}

pub(super) fn text_transfer(bytes: Zeroizing<Vec<u8>>, name: &str) -> Transfer {
    Transfer {
        output: Output::File {
            warnings: Vec::new(),
            name: name.into(),
            length: bytes.len(),
            sha256: sha(&bytes),
        },
        bytes: Some(bytes),
    }
}

pub(super) fn unpack_text(transfer: Transfer) -> Result<String, String> {
    let (Output::File { length, sha256, .. }, Some(bytes)) = (transfer.output, transfer.bytes)
    else {
        return Err("The Office did not return the requested text.".into());
    };
    if bytes.len() != length || sha(&bytes) != sha256 {
        return Err("Office text failed its integrity check.".into());
    }
    std::str::from_utf8(&bytes)
        .map(str::to_owned)
        .map_err(|_| "Office text is not valid UTF-8.".into())
}
