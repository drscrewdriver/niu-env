//! `niu-extras` — one binary, several invocation names.
//!
//! The portable tree ships a single executable and exposes it under the names
//! the shell needs (`unzip.exe`, `shasum.exe`). Dispatch is by `argv[0]`
//! stem, so a copy or hard link named after the tool is enough.

mod niu;
mod perl;
mod shasum;
mod unzip;

use std::process::ExitCode;

fn invocation_stem(argv0: Option<&str>) -> Option<String> {
    let raw = argv0?;
    let file = raw
        .rsplit(['/', '\\'])
        .next()
        .unwrap_or(raw);
    let stem = file.strip_suffix(".exe").or_else(|| file.strip_suffix(".EXE")).unwrap_or(file);
    let stem = stem.trim();
    if stem.is_empty() {
        None
    } else {
        Some(stem.to_ascii_lowercase())
    }
}

fn main() -> ExitCode {
    let mut args = std::env::args();
    let argv0 = args.next();
    let rest: Vec<String> = args.collect();

    let stem = invocation_stem(argv0.as_deref());
    let Some(stem) = stem else {
        eprintln!("niu-extras: cannot determine invocation name from argv[0]");
        return ExitCode::from(2);
    };

    match stem.as_str() {
        "unzip" => ExitCode::from(unzip::run(&rest)),
        "perl" => ExitCode::from(perl::run(&rest)),
        "niu" => ExitCode::from(niu::run(&rest)),
        "shasum" | "sha1sum" | "sha256sum" | "sha512sum" => {
            ExitCode::from(shasum::run(&stem, &rest))
        }
        other => {
            eprintln!(
                "niu-extras: unknown invocation name '{other}' (expected unzip, shasum, perl or niu)"
            );
            ExitCode::from(2)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::invocation_stem;

    #[test]
    fn stem_handles_windows_and_posix_paths() {
        assert_eq!(invocation_stem(Some(r"C:\x\unzip.exe")).as_deref(), Some("unzip"));
        assert_eq!(invocation_stem(Some("/tmp/shasum")).as_deref(), Some("shasum"));
        assert_eq!(invocation_stem(Some("UNZIP.EXE")).as_deref(), Some("unzip"));
        assert_eq!(invocation_stem(Some("  ")).as_deref(), None);
        assert_eq!(invocation_stem(None).as_deref(), None);
    }
}
