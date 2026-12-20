//! `shasum` — streaming SHA digest with GNU/Perl `shasum` compatible output.
//!
//! Contract (see docs/README.md):
//!
//! * default algorithm is SHA-1, like Perl's `shasum`;
//! * `-a 1|224|256|384|512` selects the algorithm; `sha224sum`-style
//!   invocation names (`sha1sum`, `sha256sum`, `sha512sum`) pick a default;
//! * every operand is hashed and printed as `<hex>  <name>` (two spaces);
//! * with no operands, stdin is hashed and named `-`;
//! * `-b` / `-t` are accepted for compatibility (Windows has no text mode, so
//!   both behave identically) and print the `*` binary marker for `-b`;
//! * a missing or unreadable operand writes a diagnostic to stderr, the
//!   remaining operands are still processed, and the process exits 1.
//!
//! Hashing is streaming: 64 KiB blocks are fed to the digest, so a 4 GB file
//! costs 64 KiB of memory.

use std::fs::File;
use std::io::{self, BufReader, Read, Write};

use sha1::Sha1;
use sha2::{Digest, Sha224, Sha256, Sha384, Sha512};

const BLOCK: usize = 64 * 1024;

/// The digest families `shasum` can compute.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Algorithm {
    Sha1,
    Sha224,
    Sha256,
    Sha384,
    Sha512,
}

impl Algorithm {
    fn from_name(name: &str) -> Option<Self> {
        match name {
            "1" | "sha1" => Some(Algorithm::Sha1),
            "224" | "sha224" => Some(Algorithm::Sha224),
            "256" | "sha256" => Some(Algorithm::Sha256),
            "384" | "sha384" => Some(Algorithm::Sha384),
            "512" | "sha512" => Some(Algorithm::Sha512),
            _ => None,
        }
    }

    /// The default algorithm implied by the name the binary was invoked as.
    fn from_invocation(stem: &str) -> Option<Self> {
        match stem {
            "sha1sum" => Some(Algorithm::Sha1),
            "sha256sum" => Some(Algorithm::Sha256),
            "sha512sum" => Some(Algorithm::Sha512),
            _ => None,
        }
    }

    fn as_str(self) -> &'static str {
        match self {
            Algorithm::Sha1 => "SHA-1",
            Algorithm::Sha224 => "SHA-224",
            Algorithm::Sha256 => "SHA-256",
            Algorithm::Sha384 => "SHA-384",
            Algorithm::Sha512 => "SHA-512",
        }
    }
}

/// Incremental digest over one of the supported algorithms.
enum Hasher {
    Sha1(Sha1),
    Sha224(Sha224),
    Sha256(Sha256),
    Sha384(Sha384),
    Sha512(Sha512),
}

impl Hasher {
    fn new(algorithm: Algorithm) -> Self {
        match algorithm {
            Algorithm::Sha1 => Hasher::Sha1(Sha1::new()),
            Algorithm::Sha224 => Hasher::Sha224(Sha224::new()),
            Algorithm::Sha256 => Hasher::Sha256(Sha256::new()),
            Algorithm::Sha384 => Hasher::Sha384(Sha384::new()),
            Algorithm::Sha512 => Hasher::Sha512(Sha512::new()),
        }
    }

    fn update(&mut self, block: &[u8]) {
        match self {
            Hasher::Sha1(h) => h.update(block),
            Hasher::Sha224(h) => h.update(block),
            Hasher::Sha256(h) => h.update(block),
            Hasher::Sha384(h) => h.update(block),
            Hasher::Sha512(h) => h.update(block),
        }
    }

    fn finish(self) -> Vec<u8> {
        match self {
            Hasher::Sha1(h) => h.finalize().to_vec(),
            Hasher::Sha224(h) => h.finalize().to_vec(),
            Hasher::Sha256(h) => h.finalize().to_vec(),
            Hasher::Sha384(h) => h.finalize().to_vec(),
            Hasher::Sha512(h) => h.finalize().to_vec(),
        }
    }
}

fn to_hex(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(DIGITS[(byte >> 4) as usize] as char);
        out.push(DIGITS[(byte & 0x0f) as usize] as char);
    }
    out
}

/// Hash a reader to completion, 64 KiB at a time.
pub fn hash_reader<R: Read>(reader: R, algorithm: Algorithm) -> io::Result<String> {
    let mut hasher = Hasher::new(algorithm);
    let mut reader = BufReader::with_capacity(BLOCK, reader);
    let mut buffer = vec![0u8; BLOCK];
    loop {
        let read = reader.read(&mut buffer)?;
        if read == 0 {
            break;
        }
        hasher.update(&buffer[..read]);
    }
    Ok(to_hex(&hasher.finish()))
}

fn hash_file(path: &str, algorithm: Algorithm) -> io::Result<String> {
    let file = File::open(path)?;
    hash_reader(file, algorithm)
}

fn usage(stem: &str) -> String {
    format!(
        "Usage: {stem} [OPTION]... [FILE]...\n\
         Print or check SHA checksums.\n\
         \n\
         With no FILE, or when FILE is -, read standard input.\n\
         \n\
           -a, --algorithm   1 (default), 224, 256, 384, 512\n\
           -b, --binary      read in binary mode (no-op on Windows; marks output with '*')\n\
           -t, --text        read in text mode (no-op on Windows; default)\n\
               --tag         BSD-style output (SHA256 (file) = hex)\n\
               --help        display this help and exit\n\
               --version     output version information and exit\n\
         \n\
         The sums are computed as described in FIPS-180-2.  When checking, the\n\
         input should be a former output of this program."
    )
}

#[derive(Debug)]
struct Options {
    algorithm: Algorithm,
    binary: bool,
    tag: bool,
    files: Vec<String>,
}

enum Parsed {
    Run(Options),
    Help,
    Version,
    Usage(String),
}

fn parse_args(stem: &str, args: &[String]) -> Parsed {
    let mut algorithm = Algorithm::from_invocation(stem).unwrap_or(Algorithm::Sha1);
    let mut binary = false;
    let mut tag = false;
    let mut files: Vec<String> = Vec::new();
    let mut index = 0;
    let mut options_done = false;

    while index < args.len() {
        let arg = &args[index];
        if options_done || arg == "-" || !arg.starts_with('-') {
            files.push(arg.clone());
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
            "--binary" => {
                binary = true;
                index += 1;
            }
            "--text" => {
                binary = false;
                index += 1;
            }
            "--tag" => {
                tag = true;
                index += 1;
            }
            "--algorithm" => {
                let Some(value) = args.get(index + 1) else {
                    return Parsed::Usage(format!("{stem}: option '--algorithm' requires an argument"));
                };
                match Algorithm::from_name(value) {
                    Some(found) => algorithm = found,
                    None => {
                        return Parsed::Usage(format!(
                            "{stem}: invalid algorithm '{value}' (expected 1, 224, 256, 384 or 512)"
                        ))
                    }
                }
                index += 2;
            }
            other => {
                // Bundled short flags: `-a256`, `-b`, `-t`, `-bt`.
                let body = &other[1..];
                if let Some(rest) = body.strip_prefix('a') {
                    if rest.is_empty() {
                        let Some(value) = args.get(index + 1) else {
                            return Parsed::Usage(format!("{stem}: option '-a' requires an argument"));
                        };
                        match Algorithm::from_name(value) {
                            Some(found) => algorithm = found,
                            None => {
                                return Parsed::Usage(format!(
                                    "{stem}: invalid algorithm '{value}' (expected 1, 224, 256, 384 or 512)"
                                ))
                            }
                        }
                        index += 2;
                        continue;
                    }
                    match Algorithm::from_name(rest) {
                        Some(found) => algorithm = found,
                        None => {
                            return Parsed::Usage(format!(
                                "{stem}: invalid algorithm '{rest}' (expected 1, 224, 256, 384 or 512)"
                            ))
                        }
                    }
                    index += 1;
                    continue;
                }
                if body.chars().all(|c| c == 'b' || c == 't') {
                    // `-b` wins if both are present, matching GNU's "last flag" feel
                    // while staying deterministic for the common `-bt` typo.
                    binary = body.contains('b');
                    index += 1;
                    continue;
                }
                return Parsed::Usage(format!("{stem}: invalid option -- '{other}'"));
            }
        }
    }

    Parsed::Run(Options {
        algorithm,
        binary,
        tag,
        files,
    })
}

/// Entry point for every `shasum`-family invocation name.
pub fn run(stem: &str, args: &[String]) -> u8 {
    let options = match parse_args(stem, args) {
        Parsed::Help => {
            println!("{}", usage(stem));
            return 0;
        }
        Parsed::Version => {
            println!("{stem} (niu-env) {}", env!("CARGO_PKG_VERSION"));
            return 0;
        }
        Parsed::Usage(message) => {
            eprintln!("{message}");
            eprintln!("Try '{stem} --help' for more information.");
            return 2;
        }
        Parsed::Run(options) => options,
    };

    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    let mut failed = false;

    if options.files.is_empty() {
        match hash_reader(io::stdin().lock(), options.algorithm) {
            Ok(digest) => {
                let _ = write_digest(&mut out, &digest, "-", options.binary, options.tag, options.algorithm, stem);
            }
            Err(error) => {
                eprintln!("{stem}: -: {error}");
                failed = true;
            }
        }
    } else {
        for name in &options.files {
            let result = if name == "-" {
                hash_reader(io::stdin().lock(), options.algorithm)
            } else {
                hash_file(name, options.algorithm)
            };
            match result {
                Ok(digest) => {
                    let _ = write_digest(&mut out, &digest, name, options.binary, options.tag, options.algorithm, stem);
                    // Flush per operand so a later error on stderr keeps its
                    // position relative to the digests already printed.
                    let _ = out.flush();
                }
                Err(error) => {
                    // GNU order: the diagnostic goes to stderr immediately, and
                    // the remaining operands are still processed.
                    eprintln!("{stem}: {name}: {error}");
                    failed = true;
                }
            }
        }
    }

    let _ = out.flush();
    if failed {
        1
    } else {
        0
    }
}

fn write_digest<W: Write>(
    out: &mut W,
    digest: &str,
    name: &str,
    binary: bool,
    tag: bool,
    algorithm: Algorithm,
    _stem: &str,
) -> io::Result<()> {
    if tag {
        let label = algorithm.as_str().replace('-', "");
        writeln!(out, "{label} ({name}) = {digest}")
    } else {
        let marker = if binary { '*' } else { ' ' };
        writeln!(out, "{digest} {marker}{name}")
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    const HELLO_SHA1: &str = "aaf4c61ddcc5e8a2dabede0f3b482cd9aea9434d";
    const HELLO_SHA256: &str = "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824";
    const HELLO_SHA224: &str = "ea09ae9cc6768c50fcee903ed054556e5bfc8347907f12598aa24193";
    const HELLO_SHA384: &str =
        "59e1748777448c69de6b800d7a33bbfb9ff1b463e44354c3553bcdb9c666fa90125a3c79f90397bdf5f6a13de828684f";
    const HELLO_SHA512: &str = "9b71d224bd62f3785d96d46ad3ea3d73319bfbc2890caadae2dff72519673ca72323c3d99ba5c11d7c7acc6e14b8c5da0c4663475c2e5c3adef46f73bcdec043";

    fn hash_str(text: &str, algorithm: Algorithm) -> String {
        hash_reader(Cursor::new(text.as_bytes().to_vec()), algorithm).unwrap()
    }

    #[test]
    fn shasum_core_sha1_default() {
        assert_eq!(hash_str("hello", Algorithm::Sha1), HELLO_SHA1);
    }

    #[test]
    fn shasum_core_sha224() {
        assert_eq!(hash_str("hello", Algorithm::Sha224), HELLO_SHA224);
    }

    #[test]
    fn shasum_core_sha256() {
        assert_eq!(hash_str("hello", Algorithm::Sha256), HELLO_SHA256);
    }

    #[test]
    fn shasum_core_sha384() {
        assert_eq!(hash_str("hello", Algorithm::Sha384), HELLO_SHA384);
    }

    #[test]
    fn shasum_core_sha512() {
        assert_eq!(hash_str("hello", Algorithm::Sha512), HELLO_SHA512);
    }

    #[test]
    fn empty_input_vectors() {
        assert_eq!(
            hash_str("", Algorithm::Sha1),
            "da39a3ee5e6b4b0d3255bfef95601890afd80709"
        );
        assert_eq!(
            hash_str("", Algorithm::Sha256),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );
    }

    #[test]
    fn streaming_matches_single_shot_for_large_input() {
        // Larger than one 64 KiB block, and not a multiple of it.
        let data = vec![0x5au8; BLOCK * 3 + 1234];
        let streamed = hash_reader(Cursor::new(data.clone()), Algorithm::Sha256).unwrap();
        let mut hasher = Sha256::new();
        hasher.update(&data);
        assert_eq!(streamed, to_hex(&hasher.finalize()));
    }

    #[test]
    fn binary_safe_payload() {
        // NUL bytes and invalid UTF-8 must not change the digest.
        let data: Vec<u8> = vec![0x00, 0xff, 0xfe, 0x80, 0x01, 0x0a, 0x0d];
        let streamed = hash_reader(Cursor::new(data.clone()), Algorithm::Sha1).unwrap();
        let mut hasher = Sha1::new();
        hasher.update(&data);
        assert_eq!(streamed, to_hex(&hasher.finalize()));
    }

    #[test]
    fn hex_is_lowercase_and_fixed_width() {
        for (algorithm, width) in [
            (Algorithm::Sha1, 40),
            (Algorithm::Sha224, 56),
            (Algorithm::Sha256, 64),
            (Algorithm::Sha384, 96),
            (Algorithm::Sha512, 128),
        ] {
            let digest = hash_str("hello", algorithm);
            assert_eq!(digest.len(), width, "{algorithm:?}");
            assert!(digest.chars().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()));
        }
    }

    #[test]
    fn invocation_name_sets_default_algorithm() {
        assert_eq!(Algorithm::from_invocation("shasum"), None);
        assert_eq!(Algorithm::from_invocation("sha1sum"), Some(Algorithm::Sha1));
        assert_eq!(Algorithm::from_invocation("sha256sum"), Some(Algorithm::Sha256));
        assert_eq!(Algorithm::from_invocation("sha512sum"), Some(Algorithm::Sha512));
    }

    #[test]
    fn algorithm_names_parse() {
        assert_eq!(Algorithm::from_name("1"), Some(Algorithm::Sha1));
        assert_eq!(Algorithm::from_name("224"), Some(Algorithm::Sha224));
        assert_eq!(Algorithm::from_name("256"), Some(Algorithm::Sha256));
        assert_eq!(Algorithm::from_name("384"), Some(Algorithm::Sha384));
        assert_eq!(Algorithm::from_name("512"), Some(Algorithm::Sha512));
        assert_eq!(Algorithm::from_name("md5"), None);
    }

    fn args(items: &[&str]) -> Vec<String> {
        items.iter().map(|item| item.to_string()).collect()
    }

    #[test]
    fn parse_default_is_sha1_and_stdin() {
        match parse_args("shasum", &args(&[])) {
            Parsed::Run(options) => {
                assert_eq!(options.algorithm, Algorithm::Sha1);
                assert!(options.files.is_empty());
                assert!(!options.binary);
            }
            _ => panic!("expected Run"),
        }
    }

    #[test]
    fn parse_bundled_short_flags() {
        match parse_args("shasum", &args(&["-a256", "file.txt"])) {
            Parsed::Run(options) => {
                assert_eq!(options.algorithm, Algorithm::Sha256);
                assert_eq!(options.files, vec!["file.txt".to_string()]);
            }
            _ => panic!("expected Run"),
        }
        match parse_args("shasum", &args(&["-bt", "f"])) {
            Parsed::Run(options) => assert!(options.binary),
            _ => panic!("expected Run"),
        }
    }

    #[test]
    fn parse_double_dash_ends_options() {
        match parse_args("shasum", &args(&["--", "-weird-name"])) {
            Parsed::Run(options) => assert_eq!(options.files, vec!["-weird-name".to_string()]),
            _ => panic!("expected Run"),
        }
    }

    #[test]
    fn parse_unknown_option_is_a_usage_error() {
        assert!(matches!(parse_args("shasum", &args(&["--nope"])), Parsed::Usage(_)));
    }

    #[test]
    fn parse_bad_algorithm_is_a_usage_error() {
        assert!(matches!(parse_args("shasum", &args(&["-a", "md5"])), Parsed::Usage(_)));
    }

    #[test]
    fn output_format_has_two_spaces() {
        let mut buffer: Vec<u8> = Vec::new();
        write_digest(&mut buffer, "abc", "file.txt", false, false, Algorithm::Sha1, "shasum").unwrap();
        assert_eq!(String::from_utf8(buffer).unwrap(), "abc  file.txt\n");
    }

    #[test]
    fn binary_marker_is_star() {
        let mut buffer: Vec<u8> = Vec::new();
        write_digest(&mut buffer, "abc", "file.txt", true, false, Algorithm::Sha1, "shasum").unwrap();
        assert_eq!(String::from_utf8(buffer).unwrap(), "abc *file.txt\n");
    }

    #[test]
    fn tag_output_names_the_algorithm() {
        let mut buffer: Vec<u8> = Vec::new();
        write_digest(&mut buffer, "abc", "f", false, true, Algorithm::Sha256, "shasum").unwrap();
        assert_eq!(String::from_utf8(buffer).unwrap(), "SHA256 (f) = abc\n");
    }
}
