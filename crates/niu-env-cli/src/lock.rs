//! The `environment.lock.json` contract.
//!
//! Only the fields `doctor` and `manifest` actually need are modelled; unknown
//! fields are ignored so the lock can grow without breaking an older CLI.

use std::path::Path;

use serde::Deserialize;

#[derive(Debug, Deserialize)]
pub struct Lock {
    pub schema: String,
    pub platform: String,
    pub upstream: Upstream,
    pub index: Index,
    #[serde(default)]
    pub packages: Vec<Package>,
    #[serde(default)]
    pub self_packages: Vec<Package>,
    #[serde(default)]
    pub commands: Vec<Command>,
    #[serde(default)]
    pub environment: Environment,
}

#[derive(Debug, Deserialize)]
pub struct Upstream {
    pub name: String,
    pub version: String,
    pub artifact: Artifact,
    pub bundled: Bundled,
}

#[derive(Debug, Deserialize)]
pub struct Artifact {
    pub file: String,
    pub url: String,
    pub sha256: String,
    pub size: u64,
}

#[derive(Debug, Deserialize)]
pub struct Bundled {
    pub winuxcmd: String,
    pub wpm: String,
}

#[derive(Debug, Deserialize)]
pub struct Index {
    pub version: String,
    pub schema: u32,
    pub packages: u32,
    pub snapshot: String,
    #[serde(default)]
    pub snapshot_sha256: Option<String>,
}

#[derive(Debug, Deserialize)]
pub struct Package {
    pub name: String,
    #[serde(default)]
    pub version: String,
    #[serde(default)]
    pub license: String,
    #[serde(default)]
    pub provides: Vec<String>,
    #[serde(default)]
    pub required: bool,
    #[serde(default)]
    pub source: String,
}

/// One command the tree must provide, plus the probe that proves it works.
#[derive(Debug, Deserialize)]
pub struct Command {
    pub command: String,
    pub expected_dir: String,
    pub probe: String,
    #[serde(default)]
    pub kind: String,
    #[serde(default)]
    pub package: Option<String>,
}

#[derive(Debug, Deserialize)]
pub struct Environment {
    #[serde(default = "default_probe_path")]
    pub probe_path: String,
    #[serde(default)]
    pub clear_vars: Vec<String>,
    #[serde(default)]
    pub isolation_note: String,
}

fn default_probe_path() -> String {
    r"%SystemRoot%\System32;%SystemRoot%".to_string()
}

impl Default for Environment {
    fn default() -> Self {
        Environment {
            probe_path: default_probe_path(),
            clear_vars: vec![
                "NIU_ROOT".to_string(),
                "WINUXCMD_HOME".to_string(),
                "WINUXCMD_PATH".to_string(),
                "HOME".to_string(),
                "USERPROFILE".to_string(),
            ],
            isolation_note: String::new(),
        }
    }
}

impl Lock {
    pub fn from_path(path: &Path) -> Result<Self, String> {
        let text = std::fs::read_to_string(path)
            .map_err(|error| format!("cannot read {}: {error}", path.display()))?;
        let lock: Lock = serde_json::from_str(&text)
            .map_err(|error| format!("{} is not a valid lock file: {error}", path.display()))?;
        if lock.schema != "niu-env/environment.lock@1" {
            return Err(format!(
                "{} declares unsupported schema '{}' (expected niu-env/environment.lock@1)",
                path.display(),
                lock.schema
            ));
        }
        if lock.commands.is_empty() {
            return Err(format!("{} declares no commands to verify", path.display()));
        }
        Ok(lock)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn minimal() -> String {
        r#"{
          "schema": "niu-env/environment.lock@1",
          "platform": "windows-x64",
          "upstream": {
            "name": "niubash", "version": "1.5.8",
            "artifact": {"file": "a.tgz", "url": "https://x", "sha256": "00", "size": 1},
            "bundled": {"winuxcmd": "1.2.1", "wpm": "0.4.0"}
          },
          "index": {"version": "v1", "schema": 1, "packages": 291, "snapshot": "s.json"},
          "commands": [{"command": "grep", "expected_dir": "winuxcmd/usr/bin", "probe": "true"}]
        }"#
        .to_string()
    }

    #[test]
    fn parses_a_minimal_lock() {
        let lock: Lock = serde_json::from_str(&minimal()).unwrap();
        assert_eq!(lock.upstream.version, "1.5.8");
        assert_eq!(lock.commands.len(), 1);
        assert!(lock.packages.is_empty());
        assert_eq!(lock.environment.probe_path, r"%SystemRoot%\System32;%SystemRoot%");
    }

    /// Scratch directory for lock fixtures.
    ///
    /// `%TEMP%` is not writable from processes launched out of this repository
    /// on the build host, so the fixtures live next to the crate instead.
    fn scratch(name: &str) -> std::path::PathBuf {
        let dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("target")
            .join("lock-tests");
        std::fs::create_dir_all(&dir).expect("create scratch dir");
        dir.join(name)
    }

    #[test]
    fn rejects_an_unknown_schema() {
        let text = minimal().replace("niu-env/environment.lock@1", "something-else@9");
        let path = scratch("bad-schema.json");
        std::fs::write(&path, text).unwrap();
        let error = Lock::from_path(&path).unwrap_err();
        assert!(error.contains("unsupported schema"), "{error}");
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn rejects_a_lock_with_no_commands() {
        let text = minimal().replace(
            r#""commands": [{"command": "grep", "expected_dir": "winuxcmd/usr/bin", "probe": "true"}]"#,
            r#""commands": []"#,
        );
        let path = scratch("no-commands.json");
        std::fs::write(&path, text).unwrap();
        let error = Lock::from_path(&path).unwrap_err();
        assert!(error.contains("no commands"), "{error}");
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn missing_file_is_an_error() {
        let error = Lock::from_path(Path::new("definitely-not-here.json")).unwrap_err();
        assert!(error.contains("cannot read"), "{error}");
    }
}
