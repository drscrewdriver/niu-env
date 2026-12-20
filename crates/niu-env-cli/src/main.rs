//! `niu-env` — verify and describe the portable tree it lives in.
//!
//! Subcommands:
//!
//! * `niu-env --version` / `-V` — print the CLI version.
//! * `niu-env manifest` — print what the adjacent `environment.lock.json`
//!   declares (upstream version, index version, package and command counts).
//!   Offline; never touches the network.
//! * `niu-env doctor [--json] [--quiet]` — verify that every command the lock
//!   declares resolves inside this tree and passes its probe.
//!
//! Exit codes (part of the contract):
//!
//! * `0` — everything passed;
//! * `1` — at least one command is missing, shadowed or failed its probe;
//! * `2` — usage error, or the lock is missing/corrupt (an internal problem,
//!   not a tree problem).
//!
//! `doctor` deliberately runs the *sibling* `niu.exe` with a scrubbed
//! environment: an inherited `NIU_ROOT` would point it at an installed Niubash,
//! and a full `PATH` would let host tools satisfy the checks.

mod doctor;
mod lock;
mod probes;

use std::path::PathBuf;
use std::process::ExitCode;

use lock::Lock;

const USAGE: &str = "Usage: niu-env <command> [options]\n\
\n\
Commands:\n\
  doctor [--json] [--quiet]   verify every declared command in this tree\n\
  manifest                    print the locked versions and counts\n\
  --version, -V               print the version and exit\n\
  --help, -h                  print this help and exit\n\
\n\
Exit codes: 0 ok, 1 verification failure, 2 usage or manifest error.\n";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let Some(command) = args.first() else {
        eprint!("{USAGE}");
        return ExitCode::from(2);
    };

    match command.as_str() {
        "--help" | "-h" | "help" => {
            print!("{USAGE}");
            ExitCode::SUCCESS
        }
        "--version" | "-V" => {
            println!("niu-env {}", env!("CARGO_PKG_VERSION"));
            ExitCode::SUCCESS
        }
        "manifest" => run_manifest(),
        "doctor" => run_doctor(&args[1..]),
        other => {
            eprintln!("niu-env: unknown command '{other}'");
            eprint!("{USAGE}");
            ExitCode::from(2)
        }
    }
}

/// Directory holding this executable — the tree root.
fn tree_root() -> Result<PathBuf, String> {
    let exe = std::env::current_exe().map_err(|error| format!("cannot locate own executable: {error}"))?;
    let exe = exe.canonicalize().unwrap_or(exe);
    exe.parent()
        .map(PathBuf::from)
        .ok_or_else(|| "own executable has no parent directory".to_string())
}

fn load_lock() -> Result<(PathBuf, Lock), String> {
    let root = tree_root()?;
    let path = root.join("environment.lock.json");
    if !path.is_file() {
        return Err(format!("manifest not found: {}", path.display()));
    }
    let lock = Lock::from_path(&path)?;
    Ok((root, lock))
}

fn run_manifest() -> ExitCode {
    let (root, lock) = match load_lock() {
        Ok(found) => found,
        Err(message) => {
            eprintln!("niu-env: {message}");
            return ExitCode::from(2);
        }
    };
    println!("tree:      {}", root.display());
    println!(
        "upstream:  {} {} ({} bytes, sha256 {}…)",
        lock.upstream.name,
        lock.upstream.version,
        lock.upstream.artifact.size,
        &lock.upstream.artifact.sha256[..16.min(lock.upstream.artifact.sha256.len())]
    );
    println!(
        "bundled:   winuxcmd {}, wpm {}",
        lock.upstream.bundled.winuxcmd, lock.upstream.bundled.wpm
    );
    println!(
        "index:     {} ({} packages, schema {})",
        lock.index.version, lock.index.packages, lock.index.schema
    );
    println!("packages:  {} locked, {} self-provided", lock.packages.len(), lock.self_packages.len());
    println!("commands:  {} declared", lock.commands.len());
    for package in &lock.packages {
        println!("  - {} {} [{}]", package.name, package.version, package.license);
    }
    for package in &lock.self_packages {
        println!("  - {} {} [{}] (self)", package.name, package.version, package.license);
    }
    ExitCode::SUCCESS
}

fn run_doctor(args: &[String]) -> ExitCode {
    let mut json = false;
    let mut quiet = false;
    for arg in args {
        match arg.as_str() {
            "--json" => json = true,
            "--quiet" | "-q" => quiet = true,
            "--help" | "-h" => {
                println!("Usage: niu-env doctor [--json] [--quiet]");
                println!();
                println!("  --json    emit one JSON object (stable interface)");
                println!("  --quiet   only print failures");
                return ExitCode::SUCCESS;
            }
            other => {
                eprintln!("niu-env doctor: unknown option '{other}'");
                return ExitCode::from(2);
            }
        }
    }

    let (root, lock) = match load_lock() {
        Ok(found) => found,
        Err(message) => {
            if json {
                println!(
                    "{}",
                    serde_json::json!({
                        "schema": "niu-env/doctor@1",
                        "ok": false,
                        "error": message,
                        "checks": [],
                    })
                );
            } else {
                eprintln!("niu-env: {message}");
            }
            return ExitCode::from(2);
        }
    };

    let report = doctor::run(&root, &lock);

    if json {
        match serde_json::to_string_pretty(&report) {
            Ok(text) => println!("{text}"),
            Err(error) => {
                eprintln!("niu-env: cannot serialise the report: {error}");
                return ExitCode::from(2);
            }
        }
    } else {
        doctor::print_human(&report, quiet);
    }

    if report.ok {
        ExitCode::SUCCESS
    } else {
        ExitCode::from(1)
    }
}
