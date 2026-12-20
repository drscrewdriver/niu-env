//! `unzip` — list, test and extract ZIP archives without external tools.
//!
//! Supported surface (see docs/README.md for the full contract):
//!
//! ```text
//! unzip [-l] [-t] [-q] [-o] [-d DIR] archive[.zip] [entry ...]
//! unzip -p archive entry ...        # write entry contents to stdout
//! unzip --help | --version
//! ```
//!
//! Safety rules that are deliberately *not* configurable:
//!
//! * an entry whose name is absolute, contains a drive prefix, or escapes the
//!   destination with `..` is rejected and the run fails before anything is
//!   written;
//! * without `-o` the run refuses to overwrite: every destination is checked
//!   first, and a single conflict means nothing is written at all;
//! * a corrupt or unsupported archive (encrypted, bzip2/zstd-compressed) is an
//!   error, never a silently truncated extraction.
//!
//! Exit codes: 0 success, 1 operational failure (bad archive, conflict,
//! rejected entry, CRC mismatch), 2 usage error.

use std::fs::{self, File};
use std::io::{self, BufWriter, Read, Write};
use std::path::{Component, Path, PathBuf};

use zip::ZipArchive;

const USAGE: &str = "Usage: unzip [-l] [-t] [-q] [-o] [-d DIR] archive[.zip] [entry ...]\n\
       unzip -p archive entry ...\n\
       unzip --help | --version\n\
\n\
  -l          list archive contents\n\
  -t          test archive integrity\n\
  -p          pipe entry contents to stdout (binary safe)\n\
  -d DIR      extract into DIR (created if missing)\n\
  -q          quiet: suppress the per-entry listing\n\
  -o          overwrite existing files without asking\n\
  --help      show this help and exit\n\
  --version   show version information and exit\n";

#[derive(Debug, PartialEq, Eq)]
enum Mode {
    Extract,
    List,
    Test,
    Pipe,
}

#[derive(Debug)]
struct Options {
    mode: Mode,
    quiet: bool,
    overwrite: bool,
    destination: Option<PathBuf>,
    archive: String,
    entries: Vec<String>,
}

enum Parsed {
    Run(Options),
    Help,
    Version,
    Usage(String),
}

fn parse_args(args: &[String]) -> Parsed {
    let mut mode = Mode::Extract;
    let mut quiet = false;
    let mut overwrite = false;
    let mut destination: Option<PathBuf> = None;
    let mut operands: Vec<String> = Vec::new();
    let mut options_done = false;
    let mut index = 0;

    while index < args.len() {
        let arg = &args[index];
        if options_done || arg == "-" || !arg.starts_with('-') {
            operands.push(arg.clone());
            index += 1;
            continue;
        }
        match arg.as_str() {
            "--" => {
                options_done = true;
                index += 1;
            }
            "--help" => return Parsed::Help,
            "--version" => return Parsed::Version,
            "--list" => {
                mode = Mode::List;
                index += 1;
            }
            "--test" => {
                mode = Mode::Test;
                index += 1;
            }
            "--quiet" => {
                quiet = true;
                index += 1;
            }
            "--overwrite" => {
                overwrite = true;
                index += 1;
            }
            "--directory" => {
                let Some(value) = args.get(index + 1) else {
                    return Parsed::Usage("unzip: option '--directory' requires an argument".into());
                };
                destination = Some(PathBuf::from(value));
                index += 2;
            }
            other => {
                let body = &other[1..];
                // `-d DIR` takes a value; the rest are boolean bundles.
                if let Some(rest) = body.strip_prefix('d') {
                    if rest.is_empty() {
                        let Some(value) = args.get(index + 1) else {
                            return Parsed::Usage("unzip: option '-d' requires an argument".into());
                        };
                        destination = Some(PathBuf::from(value));
                        index += 2;
                        continue;
                    }
                    destination = Some(PathBuf::from(rest));
                    index += 1;
                    continue;
                }
                let mut consumed = true;
                for flag in body.chars() {
                    match flag {
                        'l' => mode = Mode::List,
                        't' => mode = Mode::Test,
                        'p' => mode = Mode::Pipe,
                        'q' => quiet = true,
                        'o' => overwrite = true,
                        other => {
                            return Parsed::Usage(format!(
                                "unzip: unknown option '-{other}' (supported: -l -t -p -q -o -d DIR)"
                            ))
                        }
                    }
                }
                if !consumed {
                    consumed = true;
                }
                let _ = consumed;
                index += 1;
            }
        }
    }

    if operands.is_empty() {
        return Parsed::Usage("unzip: no archive specified".into());
    }
    let archive = operands.remove(0);
    Parsed::Run(Options {
        mode,
        quiet,
        overwrite,
        destination,
        archive,
        entries: operands,
    })
}

/// Reject entry names that would escape the destination directory.
///
/// This is the `zip-slip` defence: `..` components, absolute paths, Windows
/// drive prefixes (`C:`), UNC prefixes and NUL bytes are all refused.
pub fn safe_relative_path(name: &str) -> Result<PathBuf, String> {
    if name.is_empty() {
        return Err("empty entry name".to_string());
    }
    if name.contains('\0') {
        return Err("entry name contains a NUL byte".to_string());
    }
    // Normalise separators first: archives are written with `/`, but hostile
    // ones may use `\`.
    let unified = name.replace('\\', "/");
    if unified.starts_with('/') {
        return Err(format!("absolute entry path '{name}'"));
    }
    // `C:/...`, `C:...`, and UNC-ish `//server` are all rejected here.
    let bytes = unified.as_bytes();
    if bytes.len() >= 2 && bytes[1] == b':' && bytes[0].is_ascii_alphabetic() {
        return Err(format!("entry path '{name}' has a drive prefix"));
    }
    let mut out = PathBuf::new();
    for component in Path::new(&unified).components() {
        match component {
            Component::Normal(part) => out.push(part),
            Component::CurDir => {}
            Component::ParentDir => {
                return Err(format!("entry path '{name}' escapes the destination with '..'"))
            }
            Component::RootDir | Component::Prefix(_) => {
                return Err(format!("absolute entry path '{name}'"))
            }
        }
    }
    if out.as_os_str().is_empty() {
        return Err(format!("entry path '{name}' resolves to nothing"));
    }
    Ok(out)
}

fn open_archive(path: &Path) -> Result<ZipArchive<File>, String> {
    let file = File::open(path).map_err(|error| format!("cannot open {}: {error}", path.display()))?;
    ZipArchive::new(file).map_err(|error| format!("{} is not a readable zip archive: {error}", path.display()))
}

/// Resolve the archive operand the way `unzip` does: an exact name first, then
/// `name.zip`.
fn resolve_archive(operand: &str) -> Result<PathBuf, String> {
    let direct = PathBuf::from(operand);
    if direct.is_file() {
        return Ok(direct);
    }
    if direct.extension().is_none() {
        let with_extension = PathBuf::from(format!("{operand}.zip"));
        if with_extension.is_file() {
            return Ok(with_extension);
        }
    }
    Err(format!("cannot find or open {operand}"))
}

fn format_datetime(archive: &mut ZipArchive<File>, index: usize) -> String {
    match archive.by_index_raw(index) {
        Ok(entry) => match entry.last_modified() {
            Some(stamp) => format!(
                "{:04}-{:02}-{:02} {:02}:{:02}",
                stamp.year(),
                stamp.month(),
                stamp.day(),
                stamp.hour(),
                stamp.minute()
            ),
            None => "0000-00-00 00:00".to_string(),
        },
        Err(_) => "0000-00-00 00:00".to_string(),
    }
}

fn list_archive(archive: &mut ZipArchive<File>, quiet: bool) -> Result<(), String> {
    let count = archive.len();
    let mut total_size: u64 = 0;
    let mut rows: Vec<(String, u64, u64, String)> = Vec::new();
    for index in 0..count {
        let entry = archive
            .by_index_raw(index)
            .map_err(|error| format!("cannot read entry {index}: {error}"))?;
        let name = entry.name().to_string();
        let size = entry.size();
        let compressed = entry.compressed_size();
        drop(entry);
        total_size += size;
        let stamp = format_datetime(archive, index);
        rows.push((name, size, compressed, stamp));
    }

    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    let _ = writeln!(out, "  Length      Date    Time    Name");
    let _ = writeln!(out, " ---------  ---------- -----   ----");
    for (name, size, _compressed, stamp) in &rows {
        let _ = writeln!(out, " {:>9}  {}   {}", size, stamp, name);
    }
    let _ = writeln!(out, " ---------                     -------");
    let _ = writeln!(out, " {:>9}                     {} files", total_size, rows.len());
    let _ = out.flush();
    let _ = quiet;
    Ok(())
}

fn test_archive(archive: &mut ZipArchive<File>) -> Result<(), String> {
    let count = archive.len();
    let mut buffer = vec![0u8; 64 * 1024];
    let mut failures = 0usize;
    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    for index in 0..count {
        let name = archive
            .by_index_raw(index)
            .map(|entry| entry.name().to_string())
            .unwrap_or_else(|_| format!("<entry {index}>"));
        let mut entry = match archive.by_index(index) {
            Ok(entry) => entry,
            Err(error) => {
                let _ = writeln!(out, "error: {name}: {error}");
                failures += 1;
                continue;
            }
        };
        let mut crc_ok = true;
        loop {
            match entry.read(&mut buffer) {
                Ok(0) => break,
                Ok(_) => {}
                Err(error) => {
                    let _ = writeln!(out, "error: {name}: {error}");
                    crc_ok = false;
                    failures += 1;
                    break;
                }
            }
        }
        if crc_ok {
            let _ = writeln!(out, "    testing: {name}   OK");
        }
    }
    let _ = out.flush();
    if failures > 0 {
        Err(format!("{failures} entr{} failed the integrity test", if failures == 1 { "y" } else { "ies" }))
    } else {
        Ok(())
    }
}

fn pipe_entries(archive: &mut ZipArchive<File>, entries: &[String]) -> Result<(), String> {
    if entries.is_empty() {
        return Err("unzip: -p needs at least one entry name".to_string());
    }
    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    for wanted in entries {
        let index = (0..archive.len())
            .find(|index| {
                archive
                    .by_index_raw(*index)
                    .map(|entry| entry.name() == wanted)
                    .unwrap_or(false)
            })
            .ok_or_else(|| format!("unzip: entry not found: {wanted}"))?;
        let mut entry = archive
            .by_index(index)
            .map_err(|error| format!("cannot read {wanted}: {error}"))?;
        io::copy(&mut entry, &mut out).map_err(|error| format!("cannot write {wanted}: {error}"))?;
    }
    out.flush().map_err(|error| format!("cannot flush stdout: {error}"))
}

/// Plan the extraction: validate every entry name before writing anything.
fn plan_extraction(
    archive: &mut ZipArchive<File>,
    entries: &[String],
) -> Result<Vec<(usize, String, PathBuf, bool)>, String> {
    let count = archive.len();
    let mut plan = Vec::new();
    let mut rejected: Vec<String> = Vec::new();
    for index in 0..count {
        let entry = archive
            .by_index_raw(index)
            .map_err(|error| format!("cannot read entry {index}: {error}"))?;
        let name = entry.name().to_string();
        let is_dir = entry.is_dir();
        drop(entry);

        if !entries.is_empty() && !entry_matches(&name, entries) {
            continue;
        }
        match safe_relative_path(&name) {
            Ok(relative) => plan.push((index, name, relative, is_dir)),
            Err(message) => rejected.push(message),
        }
    }
    if !rejected.is_empty() {
        for message in &rejected {
            eprintln!("unzip: rejected {message}");
        }
        return Err(format!(
            "{} unsafe entr{} refused; nothing was extracted",
            rejected.len(),
            if rejected.len() == 1 { "y" } else { "ies" }
        ));
    }
    if plan.is_empty() {
        return Err("unzip: no matching entries in the archive".to_string());
    }

    // Refuse anything the build cannot decode *before* creating files, so an
    // encrypted or bzip2/zstd archive never leaves a partial extraction.
    let mut unsupported: Vec<String> = Vec::new();
    for (index, name, _, is_dir) in &plan {
        if *is_dir {
            continue;
        }
        let entry = archive
            .by_index_raw(*index)
            .map_err(|error| format!("cannot read entry {index}: {error}"))?;
        if entry.encrypted() {
            unsupported.push(format!(
                "{name}: encrypted entry (password-protected archives are not supported)"
            ));
            continue;
        }
        let method = entry.compression();
        if !matches!(
            method,
            zip::CompressionMethod::Stored | zip::CompressionMethod::Deflated
        ) {
            unsupported.push(format!(
                "{name}: unsupported compression {method:?} (supported: stored, deflate; \
                 use 7z for bzip2/zstd archives)"
            ));
        }
    }
    if !unsupported.is_empty() {
        for message in &unsupported {
            eprintln!("unzip: {message}");
        }
        return Err(format!(
            "{} entr{} cannot be decoded; nothing was extracted",
            unsupported.len(),
            if unsupported.len() == 1 { "y" } else { "ies" }
        ));
    }

    Ok(plan)
}

/// Does an archive entry satisfy one of the requested selectors?
fn entry_matches(name: &str, selectors: &[String]) -> bool {
    for selector in selectors {
        if name == selector {
            return true;
        }
        let trimmed = selector.trim_end_matches('/');
        if name.starts_with(&format!("{trimmed}/")) {
            return true;
        }
        if let Some(suffix) = selector.strip_prefix("*.") {
            if name.to_ascii_lowercase().ends_with(&format!(".{}", suffix.to_ascii_lowercase())) {
                return true;
            }
        }
    }
    false
}

fn extract(
    archive: &mut ZipArchive<File>,
    plan: &[(usize, String, PathBuf, bool)],
    destination: &Path,
    overwrite: bool,
    quiet: bool,
) -> Result<(), String> {
    // Preflight: refuse the whole run if any regular file would be clobbered.
    if !overwrite {
        let mut conflicts = Vec::new();
        for (_, name, relative, is_dir) in plan {
            if *is_dir {
                continue;
            }
            let target = destination.join(relative);
            if target.exists() {
                conflicts.push(name.clone());
            }
        }
        if !conflicts.is_empty() {
            for name in &conflicts {
                eprintln!("unzip: {name} already exists (use -o to overwrite)");
            }
            return Err(format!(
                "{} destination{} already exist{}; nothing was extracted",
                conflicts.len(),
                if conflicts.len() == 1 { "" } else { "s" },
                if conflicts.len() == 1 { "s" } else { "" }
            ));
        }
    }

    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    for (index, name, relative, is_dir) in plan {
        let target = destination.join(relative);
        if *is_dir {
            fs::create_dir_all(&target)
                .map_err(|error| format!("cannot create {}: {error}", target.display()))?;
            if !quiet {
                let _ = writeln!(out, "   creating: {name}");
            }
            continue;
        }
        if let Some(parent) = target.parent() {
            fs::create_dir_all(parent)
                .map_err(|error| format!("cannot create {}: {error}", parent.display()))?;
        }
        let mut entry = archive
            .by_index(*index)
            .map_err(|error| format!("cannot read {name}: {error}"))?;
        let file = File::create(&target)
            .map_err(|error| format!("cannot create {}: {error}", target.display()))?;
        let mut writer = BufWriter::new(file);
        io::copy(&mut entry, &mut writer)
            .map_err(|error| format!("cannot write {}: {error}", target.display()))?;
        writer
            .flush()
            .map_err(|error| format!("cannot flush {}: {error}", target.display()))?;
        if !quiet {
            let _ = writeln!(out, "  inflating: {name}");
        }
    }
    let _ = out.flush();
    Ok(())
}

pub fn run(args: &[String]) -> u8 {
    let options = match parse_args(args) {
        Parsed::Help => {
            print!("{USAGE}");
            return 0;
        }
        Parsed::Version => {
            println!("unzip (niu-env) {}", env!("CARGO_PKG_VERSION"));
            println!("ZIP support: deflate, stored, zip64, UTF-8 names");
            return 0;
        }
        Parsed::Usage(message) => {
            eprintln!("{message}");
            eprintln!("Try 'unzip --help' for more information.");
            return 2;
        }
        Parsed::Run(options) => options,
    };

    let archive_path = match resolve_archive(&options.archive) {
        Ok(path) => path,
        Err(message) => {
            eprintln!("unzip: {message}");
            return 1;
        }
    };
    let mut archive = match open_archive(&archive_path) {
        Ok(archive) => archive,
        Err(message) => {
            eprintln!("unzip: {message}");
            return 1;
        }
    };

    let result = match options.mode {
        Mode::List => {
            if !options.quiet {
                println!("Archive:  {}", archive_path.display());
            }
            list_archive(&mut archive, options.quiet)
        }
        Mode::Test => {
            if !options.quiet {
                println!("Archive:  {}", archive_path.display());
            }
            test_archive(&mut archive)
        }
        Mode::Pipe => pipe_entries(&mut archive, &options.entries),
        Mode::Extract => {
            let destination = options
                .destination
                .clone()
                .unwrap_or_else(|| PathBuf::from("."));
            match plan_extraction(&mut archive, &options.entries) {
                Ok(plan) => {
                    if let Err(error) = fs::create_dir_all(&destination) {
                        eprintln!(
                            "unzip: cannot create destination {}: {error}",
                            destination.display()
                        );
                        return 1;
                    }
                    if !options.quiet {
                        println!("Archive:  {}", archive_path.display());
                    }
                    extract(&mut archive, &plan, &destination, options.overwrite, options.quiet)
                }
                Err(message) => Err(message),
            }
        }
    };

    match result {
        Ok(()) => 0,
        Err(message) => {
            eprintln!("unzip: {message}");
            1
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn safe_path_accepts_normal_entries() {
        assert_eq!(
            safe_relative_path("nested/a.txt").unwrap(),
            PathBuf::from("nested").join("a.txt")
        );
        assert_eq!(safe_relative_path("a.txt").unwrap(), PathBuf::from("a.txt"));
        assert_eq!(
            safe_relative_path("dir/").unwrap(),
            PathBuf::from("dir")
        );
    }

    #[test]
    fn safe_path_accepts_non_ascii_names() {
        assert_eq!(
            safe_relative_path("目录/中文 文件.txt").unwrap(),
            PathBuf::from("目录").join("中文 文件.txt")
        );
    }

    #[test]
    fn safe_path_rejects_absolute_posix() {
        assert!(safe_relative_path("/etc/passwd").is_err());
    }

    #[test]
    fn safe_path_rejects_drive_prefix() {
        assert!(safe_relative_path("C:/Windows/System32/x.dll").is_err());
        assert!(safe_relative_path("C:evil.txt").is_err());
    }

    #[test]
    fn safe_path_rejects_parent_escape() {
        assert!(safe_relative_path("../evil.txt").is_err());
        assert!(safe_relative_path("a/../../evil.txt").is_err());
        assert!(safe_relative_path("a\\..\\..\\evil.txt").is_err());
    }

    #[test]
    fn safe_path_rejects_nul() {
        assert!(safe_relative_path("a\0b").is_err());
    }

    #[test]
    fn safe_path_rejects_empty() {
        assert!(safe_relative_path("").is_err());
        assert!(safe_relative_path("./").is_err());
    }

    #[test]
    fn entry_selection_by_prefix_and_glob() {
        let selectors = vec!["nested".to_string()];
        assert!(entry_matches("nested/a.txt", &selectors));
        assert!(!entry_matches("other/a.txt", &selectors));
        let glob = vec!["*.txt".to_string()];
        assert!(entry_matches("a.txt", &glob));
        assert!(entry_matches("A.TXT", &glob));
        assert!(!entry_matches("a.md", &glob));
    }

    fn args(items: &[&str]) -> Vec<String> {
        items.iter().map(|item| item.to_string()).collect()
    }

    #[test]
    fn parse_list_mode() {
        match parse_args(&args(&["-l", "a.zip"])) {
            Parsed::Run(options) => {
                assert_eq!(options.mode, Mode::List);
                assert_eq!(options.archive, "a.zip");
            }
            _ => panic!("expected Run"),
        }
    }

    #[test]
    fn parse_bundled_flags_and_destination() {
        match parse_args(&args(&["-qo", "-d", "out", "a.zip", "x"])) {
            Parsed::Run(options) => {
                assert!(options.quiet);
                assert!(options.overwrite);
                assert_eq!(options.destination, Some(PathBuf::from("out")));
                assert_eq!(options.entries, vec!["x".to_string()]);
            }
            _ => panic!("expected Run"),
        }
    }

    #[test]
    fn parse_attached_destination() {
        match parse_args(&args(&["-dout", "a.zip"])) {
            Parsed::Run(options) => assert_eq!(options.destination, Some(PathBuf::from("out"))),
            _ => panic!("expected Run"),
        }
    }

    #[test]
    fn parse_unknown_option_is_usage_error() {
        assert!(matches!(parse_args(&args(&["-Z", "a.zip"])), Parsed::Usage(_)));
    }

    #[test]
    fn parse_missing_archive_is_usage_error() {
        assert!(matches!(parse_args(&args(&["-l"])), Parsed::Usage(_)));
    }

    #[test]
    fn parse_pipe_mode() {
        match parse_args(&args(&["-p", "a.zip", "e.txt"])) {
            Parsed::Run(options) => {
                assert_eq!(options.mode, Mode::Pipe);
                assert_eq!(options.entries, vec!["e.txt".to_string()]);
            }
            _ => panic!("expected Run"),
        }
    }
}
