use serde::Serialize;
use std::io::Read;
use std::path::Path;

#[derive(Serialize)]
pub(crate) struct SetupChoice {
    mode: &'static str,
    language: Option<&'static str>,
    id: String,
}

fn parse(contents: &str) -> Option<(&'static str, Option<&'static str>)> {
    let mut in_setup = false;
    let mut mode = None;
    let mut language = None;
    for line in contents
        .trim_start_matches('\u{feff}')
        .lines()
        .map(str::trim)
    {
        if line.starts_with('[') {
            in_setup = line.eq_ignore_ascii_case("[setup]");
        } else if in_setup {
            if let Some((key, value)) = line.split_once('=') {
                match key.trim() {
                    "detection" => {
                        mode = match value.trim() {
                            "essential" => Some("essential"),
                            "ready" => Some("ready"),
                            "advanced" => Some("advanced"),
                            _ => None,
                        }
                    }
                    "language" => {
                        language = match value.trim() {
                            "en" => Some("en"),
                            "fr" => Some("fr"),
                            _ => None,
                        }
                    }
                    _ => {}
                }
            }
        }
    }
    Some((mode?, language))
}

fn read_choice(path: &Path) -> Option<SetupChoice> {
    let metadata = std::fs::symlink_metadata(path).ok()?;
    if !metadata.is_file() || metadata.len() > 4096 {
        return None;
    }
    let mut bytes = Vec::new();
    std::fs::File::open(path)
        .ok()?
        .take(4097)
        .read_to_end(&mut bytes)
        .ok()?;
    if bytes.len() > 4096 {
        return None;
    }
    let contents = if let Some(utf16) = bytes.strip_prefix(&[0xff, 0xfe]) {
        if utf16.len() % 2 != 0 {
            return None;
        }
        String::from_utf16(
            &utf16
                .chunks_exact(2)
                .map(|pair| u16::from_le_bytes([pair[0], pair[1]]))
                .collect::<Vec<_>>(),
        )
        .ok()?
    } else {
        String::from_utf8(bytes).ok()?
    };
    let (mode, language) = parse(&contents)?;
    let written = metadata
        .modified()
        .ok()?
        .duration_since(std::time::UNIX_EPOCH)
        .ok()?;
    Some(SetupChoice {
        mode,
        language,
        id: format!("{mode}-{}", written.as_nanos()),
    })
}

#[tauri::command]
pub(crate) fn installer_setup_choice() -> Option<SetupChoice> {
    if !cfg!(windows) {
        return None;
    }
    let executable = std::env::current_exe().ok()?;
    read_choice(&executable.parent()?.join("veil-setup.ini"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn installer_setup_only_accepts_supported_modes_and_language() {
        assert_eq!(
            parse("[setup]\r\ndetection=ready\r\nlanguage=fr\r\n"),
            Some(("ready", Some("fr")))
        );
        assert_eq!(
            parse("[setup]\ndetection=essential"),
            Some(("essential", None))
        );
        assert_eq!(parse("[setup]\ndetection=advanced"), Some(("advanced", None)));
        assert_eq!(parse("[setup]\ndetection=unknown"), None);
        assert_eq!(parse("[other]\ndetection=ready"), None);
    }
}
