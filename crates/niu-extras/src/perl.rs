//! `perl` — forwarder to the vendored Strawberry Perl runtime.
//!
//! The tree installs Strawberry Perl's portable distribution under
//! `winuxcmd/opt/perl/` (the same `shim` layout WPM uses for packages that need
//! their own directory tree). `perl.exe` itself has to live next to its `lib/`
//! directory, so `winuxcmd/usr/bin/perl.exe` is this small forwarder: it
//! locates the real interpreter relative to itself and hands over argv and the
//! exit code unchanged.
//!
//! This is a launcher, not a Perl emulation: `perl -v`, `-e`, `-M`, `-pi -e`
//! and everything else are executed by the real `perl.exe`.

use std::path::PathBuf;
use std::process::Command;

/// Locate `winuxcmd/opt/perl/bin/perl.exe` relative to this executable.
pub fn vendored_perl(exe: &std::path::Path) -> PathBuf {
    // exe = <tree>/winuxcmd/usr/bin/perl.exe
    let winuxcmd = exe
        .parent() // usr/bin
        .and_then(|p| p.parent()) // usr
        .and_then(|p| p.parent()); // winuxcmd
    match winuxcmd {
        Some(root) => root.join("opt").join("perl").join("bin").join("perl.exe"),
        None => PathBuf::from("perl.exe"),
    }
}

pub fn run(args: &[String]) -> u8 {
    let exe = match std::env::current_exe() {
        Ok(path) => path,
        Err(error) => {
            eprintln!("perl: cannot locate own executable: {error}");
            return 1;
        }
    };
    let real = vendored_perl(&exe);
    if !real.is_file() {
        eprintln!(
            "perl: vendored runtime not found at {} (the tree was built without Strawberry Perl)",
            real.display()
        );
        return 1;
    }
    match Command::new(&real).args(args).status() {
        Ok(status) => status.code().unwrap_or(1) as u8,
        Err(error) => {
            eprintln!("perl: cannot start {}: {error}", real.display());
            1
        }
    }
}

#[cfg(test)]
mod tests {
    use super::vendored_perl;
    use std::path::Path;

    #[test]
    fn resolves_opt_perl_relative_to_usr_bin() {
        let exe = Path::new(r"E:\tree\niu-env\winuxcmd\usr\bin\perl.exe");
        let expected = Path::new(r"E:\tree\niu-env\winuxcmd\opt\perl\bin\perl.exe");
        assert_eq!(vendored_perl(exe), expected);
    }

    #[test]
    fn resolves_from_posix_style_path_too() {
        let exe = Path::new("/tmp/tree/winuxcmd/usr/bin/perl.exe");
        let expected = Path::new("/tmp/tree/winuxcmd/opt/perl/bin/perl.exe");
        assert_eq!(vendored_perl(exe), expected);
    }
}
