//! `doctor` — prove that the tree provides what the lock declares.
//!
//! Each declared command is checked in three steps, in this order:
//!
//! 1. **resolve** — `command -v <name>` inside `niu.exe -lc`, with a scrubbed
//!    environment. A command that resolves outside `<tree>/winuxcmd/...` is
//!    reported as `shadowed`, because something else on the machine answered
//!    instead of the tree.
//! 2. **execute** — the probe snippet runs; a non-zero exit is `probe_failed`.
//! 3. **report** — one row per command with a stable JSON shape.
//!
//! Status values: `ok`, `missing`, `shadowed`, `probe_failed`.

use std::path::{Path, PathBuf};

use serde::Serialize;

use crate::lock::{Command as CommandSpec, Lock};
use crate::probes;

#[derive(Debug, Serialize, Clone)]
pub struct Check {
    pub command: String,
    pub expected_path: String,
    pub resolved_path: Option<String>,
    pub status: String,
    pub detail: String,
    pub exit_code: Option<i32>,
}

#[derive(Debug, Serialize)]
pub struct Report {
    pub schema: &'static str,
    pub ok: bool,
    pub tree: String,
    pub niu: String,
    pub upstream_version: String,
    pub winuxcmd_version: String,
    pub index_version: String,
    pub probe_path: String,
    pub checks: Vec<Check>,
    pub summary: Summary,
}

#[derive(Debug, Serialize)]
pub struct Summary {
    pub total: usize,
    pub ok: usize,
    pub missing: usize,
    pub shadowed: usize,
    pub probe_failed: usize,
}

impl Summary {
    fn from(checks: &[Check]) -> Self {
        let count = |status: &str| checks.iter().filter(|check| check.status == status).count();
        Summary {
            total: checks.len(),
            ok: count("ok"),
            missing: count("missing"),
            shadowed: count("shadowed"),
            probe_failed: count("probe_failed"),
        }
    }
}

/// Normalise a path so a shell-reported path can be compared with a native one.
///
/// `command -v` inside `niu -lc` prints POSIX-style paths (`/e/test/...`), while
/// the tree path is native (`E:\test\...`). Both are reduced to the same
/// lowercase backslash form, with a leading `/<drive>/` rewritten to `<drive>:\`.
fn normalise(path: &str) -> String {
    let trimmed = path.trim().trim_end_matches(['/', '\\']);
    // `canonicalize()` returns extended-length paths (`\\?\E:\...`); the shell
    // never prints that prefix, so drop it before comparing.
    let trimmed = trimmed.strip_prefix(r"\\?\").unwrap_or(trimmed);
    let mut unified = trimmed.replace('/', "\\");
    let bytes = unified.as_bytes();
    if bytes.len() >= 3 && bytes[0] == b'\\' && bytes[1].is_ascii_alphabetic() && bytes[2] == b'\\' {
        // `/e/test/...` -> `e:\test\...`
        let drive = unified[1..2].to_string();
        unified = format!("{drive}:{}", &unified[2..]);
    }
    unified.to_lowercase()
}

pub fn run(root: &Path, lock: &Lock) -> Report {
    let niu = root.join("niu.exe");
    let isolated_home = std::env::temp_dir().join(format!("niu-env-doctor-{}", std::process::id()));
    let _ = std::fs::create_dir_all(&isolated_home);
    let tree_winuxcmd = root.join("winuxcmd");
    let tree_winuxcmd_norm = normalise(&tree_winuxcmd.display().to_string());

    let mut checks: Vec<Check> = Vec::with_capacity(lock.commands.len());
    for spec in &lock.commands {
        checks.push(check_one(&niu, root, &tree_winuxcmd_norm, spec, &lock.environment, &isolated_home));
    }

    let summary = Summary::from(&checks);
    let ok = summary.missing == 0 && summary.shadowed == 0 && summary.probe_failed == 0;
    let report = Report {
        schema: "niu-env/doctor@1",
        ok,
        tree: root.display().to_string(),
        niu: niu.display().to_string(),
        upstream_version: lock.upstream.version.clone(),
        winuxcmd_version: lock.upstream.bundled.winuxcmd.clone(),
        index_version: lock.index.version.clone(),
        probe_path: probes::expand_env(&lock.environment.probe_path),
        checks,
        summary,
    };
    let _ = std::fs::remove_dir_all(&isolated_home);
    report
}

fn check_one(
    niu: &Path,
    root: &Path,
    tree_winuxcmd_norm: &str,
    spec: &CommandSpec,
    environment: &crate::lock::Environment,
    isolated_home: &Path,
) -> Check {
    let expected_path = root.join(&spec.expected_dir).join(format!("{}.exe", spec.command));

    // Step 1: resolve. `command -v` prints the resolved path and exits non-zero
    // when the command is not found at all.
    let resolve_script = format!("command -v {}", shell_quote(&spec.command));
    let resolved = match probes::run_niu(niu, &resolve_script, root, environment, isolated_home) {
        Ok((code, stdout, stderr)) => {
            if code != 0 || stdout.trim().is_empty() {
                return Check {
                    command: spec.command.clone(),
                    expected_path: expected_path.display().to_string(),
                    resolved_path: None,
                    status: "missing".to_string(),
                    detail: if stderr.trim().is_empty() {
                        "command -v found nothing".to_string()
                    } else {
                        format!("command -v failed: {}", first_line(&stderr))
                    },
                    exit_code: Some(code),
                };
            }
            stdout.trim().to_string()
        }
        Err(message) => {
            return Check {
                command: spec.command.clone(),
                expected_path: expected_path.display().to_string(),
                resolved_path: None,
                status: "missing".to_string(),
                detail: message,
                exit_code: None,
            };
        }
    };

    // A resolved path outside the tree means something else answered.
    let resolved_norm = normalise(&resolved);
    if !resolved_norm.contains(tree_winuxcmd_norm) {
        return Check {
            command: spec.command.clone(),
            expected_path: expected_path.display().to_string(),
            resolved_path: Some(resolved),
            status: "shadowed".to_string(),
            detail: format!(
                "resolved outside the tree (expected under {})",
                root.join("winuxcmd").display()
            ),
            exit_code: None,
        };
    }

    // Step 2: execute the probe.
    match probes::run_niu(niu, &spec.probe, root, environment, isolated_home) {
        Ok((code, _stdout, stderr)) => {
            if code == 0 {
                Check {
                    command: spec.command.clone(),
                    expected_path: expected_path.display().to_string(),
                    resolved_path: Some(resolved),
                    status: "ok".to_string(),
                    detail: spec.kind.clone(),
                    exit_code: Some(code),
                }
            } else {
                Check {
                    command: spec.command.clone(),
                    expected_path: expected_path.display().to_string(),
                    resolved_path: Some(resolved),
                    status: "probe_failed".to_string(),
                    detail: format!("probe exited {code}: {}", first_line(&stderr)),
                    exit_code: Some(code),
                }
            }
        }
        Err(message) => Check {
            command: spec.command.clone(),
            expected_path: expected_path.display().to_string(),
            resolved_path: Some(resolved),
            status: "probe_failed".to_string(),
            detail: message,
            exit_code: None,
        },
    }
}

fn first_line(text: &str) -> String {
    let line = text.lines().next().unwrap_or("").trim();
    if line.len() > 200 {
        format!("{}…", &line[..200])
    } else {
        line.to_string()
    }
}

/// Quote a token for the `-lc` script. Command names are simple, but a probe
/// must never be able to inject shell syntax from the lock file.
fn shell_quote(value: &str) -> String {
    if value.chars().all(|c| c.is_ascii_alphanumeric() || "_-+.".contains(c)) {
        value.to_string()
    } else {
        format!("'{}'", value.replace('\'', r"'\''"))
    }
}

pub fn print_human(report: &Report, quiet: bool) {
    println!(
        "niu-env doctor — tree {}, Niubash {}, WinuxCmd {}, index {}",
        report.tree, report.upstream_version, report.winuxcmd_version, report.index_version
    );
    println!("probe PATH: {}", report.probe_path);
    for check in &report.checks {
        if quiet && check.status == "ok" {
            continue;
        }
        let marker = match check.status.as_str() {
            "ok" => "ok      ",
            "missing" => "MISSING ",
            "shadowed" => "SHADOWED",
            "probe_failed" => "PROBE   ",
            _ => "?       ",
        };
        let resolved = check.resolved_path.as_deref().unwrap_or("-");
        println!(
            "  {marker} {:<10} {:<22} {}",
            check.command,
            resolved,
            if check.detail.is_empty() { "" } else { &check.detail }
        );
    }
    let summary = &report.summary;
    println!(
        "{}: {} ok, {} missing, {} shadowed, {} probe_failed (of {})",
        if report.ok { "PASS" } else { "FAIL" },
        summary.ok,
        summary.missing,
        summary.shadowed,
        summary.probe_failed,
        summary.total
    );
}

/// Path helper kept for callers that need the canonical tree layout.
pub fn tree_winuxcmd(root: &Path) -> PathBuf {
    root.join("winuxcmd")
}
