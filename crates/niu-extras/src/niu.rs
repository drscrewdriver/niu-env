//! `niu` — forwarder to the tree's own shell.
//!
//! The portable tree keeps `niu.exe` at its root, while `PATH` only carries the
//! `winuxcmd` directories. Without a forwarder a script run inside the tree
//! cannot name the shell it is running under (`niu -lc …` fails with
//! "command not found"), which is exactly the gap the ranking found: 26 calls,
//! 9 of them failing.
//!
//! `winuxcmd/usr/bin/niu.exe` is this launcher: it resolves `<tree>/niu.exe`
//! relative to itself and hands over argv and the exit code unchanged. Nested
//! shells are normal for `bash` too, so this is not a recursion hazard; the
//! only thing it must not do is run `niu` through a shell (that would add a
//! quoting layer), so it execs the binary directly.

use std::path::PathBuf;
use std::process::Command;

/// Locate `<tree>/niu.exe` starting from this executable's directory.
pub fn tree_niu(exe: &std::path::Path) -> PathBuf {
    // exe = <tree>/winuxcmd/usr/bin/niu.exe -> <tree>/niu.exe
    let tree = exe
        .parent() // usr/bin
        .and_then(|p| p.parent()) // usr
        .and_then(|p| p.parent()) // winuxcmd
        .and_then(|p| p.parent()); // tree root
    match tree {
        Some(root) => root.join("niu.exe"),
        None => PathBuf::from("niu.exe"),
    }
}

pub fn run(args: &[String]) -> u8 {
    let exe = match std::env::current_exe() {
        Ok(path) => path,
        Err(error) => {
            eprintln!("niu: cannot locate own executable: {error}");
            return 1;
        }
    };
    let real = tree_niu(&exe);
    if !real.is_file() {
        eprintln!("niu: the tree's shell is missing at {}", real.display());
        return 1;
    }
    match Command::new(&real).args(args).status() {
        Ok(status) => status.code().unwrap_or(1) as u8,
        Err(error) => {
            eprintln!("niu: cannot start {}: {error}", real.display());
            1
        }
    }
}

#[cfg(test)]
mod tests {
    use super::tree_niu;
    use std::path::Path;

    #[test]
    fn resolves_the_tree_root_from_usr_bin() {
        let exe = Path::new(r"E:\tree\niu-env\winuxcmd\usr\bin\niu.exe");
        assert_eq!(
            tree_niu(exe),
            Path::new(r"E:\tree\niu-env").join("niu.exe")
        );
    }

    #[test]
    fn posix_shaped_path_also_resolves() {
        let exe = Path::new("/e/tree/niu-env/winuxcmd/usr/bin/niu.exe");
        assert_eq!(
            tree_niu(exe),
            Path::new("/e/tree/niu-env").join("niu.exe")
        );
    }
}