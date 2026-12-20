//! Probe execution for `niu-env doctor`.
//!
//! Every probe is a shell snippet run through the *tree's own* `niu.exe` with a
//! scrubbed environment, so a probe can only pass if the tree really provides
//! the command.

use std::process::Command;

use crate::lock::Environment;

/// Build the environment for a probe subprocess.
///
/// * `PATH` is restricted to the Windows system directories (plus the tree's
///   own `usr/bin`, which `niu` injects itself when it starts).
/// * `NIU_ROOT` / `WINUXCMD_HOME` / `WINUXCMD_PATH` are removed: inherited
///   values would point the tree's `niu.exe` at an *installed* WinuxCmd, which
///   would make the doctor pass on a machine where the tree is broken.
/// * `HOME` / `USERPROFILE` are redirected into an empty temp directory so a
///   user profile (`~/.niubashrc`, a stray `~/.cargo/bin`) cannot leak in.
pub fn scrubbed_environment(spec: &Environment, isolated_home: &std::path::Path) -> Vec<(String, String)> {
    let mut vars: Vec<(String, String)> = std::env::vars()
        .filter(|(key, _)| {
            !spec.clear_vars.iter().any(|clear| clear.eq_ignore_ascii_case(key))
                && !key.eq_ignore_ascii_case("PATH")
                && !key.eq_ignore_ascii_case("HOME")
                && !key.eq_ignore_ascii_case("USERPROFILE")
        })
        .collect();
    vars.push(("PATH".to_string(), expand_env(&spec.probe_path)));
    vars.push(("HOME".to_string(), isolated_home.display().to_string()));
    vars.push(("USERPROFILE".to_string(), isolated_home.display().to_string()));
    vars
}

/// Expand `%VAR%` references the way Windows does, so the lock can carry a
/// readable `%SystemRoot%\System32;%SystemRoot%` instead of a machine path.
pub fn expand_env(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    let bytes = value.as_bytes();
    let mut index = 0;
    while index < bytes.len() {
        if bytes[index] == b'%' {
            if let Some(end) = value[index + 1..].find('%') {
                let name = &value[index + 1..index + 1 + end];
                if !name.is_empty() && !name.contains('\\') && !name.contains(';') {
                    match std::env::var(name) {
                        Ok(resolved) => {
                            out.push_str(&resolved);
                            index += end + 2;
                            continue;
                        }
                        Err(_) => {}
                    }
                }
            }
        }
        out.push(bytes[index] as char);
        index += 1;
    }
    out
}

/// Run `niu.exe -lc <script>` and return `(exit_code, stdout, stderr)`.
pub fn run_niu(
    niu: &std::path::Path,
    script: &str,
    cwd: &std::path::Path,
    spec: &Environment,
    isolated_home: &std::path::Path,
) -> Result<(i32, String, String), String> {
    if !niu.is_file() {
        return Err(format!("{} is missing", niu.display()));
    }
    let mut command = Command::new(niu);
    command.arg("-lc").arg(script).current_dir(cwd);
    command.env_clear();
    for (key, value) in scrubbed_environment(spec, isolated_home) {
        command.env(key, value);
    }
    let output = command
        .output()
        .map_err(|error| format!("cannot start {}: {error}", niu.display()))?;
    Ok((
        output.status.code().unwrap_or(-1),
        String::from_utf8_lossy(&output.stdout).into_owned(),
        String::from_utf8_lossy(&output.stderr).into_owned(),
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    #[test]
    fn expand_env_resolves_systemroot() {
        let expanded = expand_env(r"%SystemRoot%\System32");
        assert!(!expanded.contains('%'), "{expanded}");
        assert!(expanded.to_lowercase().contains("system32"), "{expanded}");
    }

    #[test]
    fn expand_env_leaves_unknown_names_alone() {
        assert_eq!(expand_env("%DEFINITELY_NOT_SET_XYZ%"), "%DEFINITELY_NOT_SET_XYZ%");
    }

    #[test]
    fn expand_env_passes_through_plain_text() {
        assert_eq!(expand_env(r"C:\Windows\System32"), r"C:\Windows\System32");
    }

    #[test]
    fn scrubbed_environment_drops_roots_and_pins_path() {
        let spec = Environment::default();
        let home = PathBuf::from(r"C:\tmp\isolated");
        let vars = scrubbed_environment(&spec, &home);
        let get = |name: &str| {
            vars.iter()
                .find(|(key, _)| key.eq_ignore_ascii_case(name))
                .map(|(_, value)| value.clone())
        };
        assert!(get("NIU_ROOT").is_none(), "NIU_ROOT must be cleared");
        assert!(get("WINUXCMD_HOME").is_none());
        assert!(get("WINUXCMD_PATH").is_none());
        assert_eq!(get("HOME").as_deref(), Some(r"C:\tmp\isolated"));
        assert_eq!(get("USERPROFILE").as_deref(), Some(r"C:\tmp\isolated"));
        let path = get("PATH").unwrap();
        assert!(!path.contains("%"), "PATH must be expanded: {path}");
        assert!(path.to_lowercase().contains("system32"), "{path}");
    }

    #[test]
    fn missing_niu_is_an_error_not_a_panic() {
        let spec = Environment::default();
        let home = std::env::temp_dir();
        let result = run_niu(
            std::path::Path::new("definitely-not-a-niu.exe"),
            "true",
            &home,
            &spec,
            &home,
        );
        assert!(result.is_err());
    }
}
