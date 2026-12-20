# Third-party licenses and provenance

Every artifact in `manifest/environment.lock.json` is pinned by version, URL,
SHA-256 and license. License texts live in this directory and are copied into
the built tree's `LICENSES/` (on Windows the same directory as the upstream
`licenses/`).

## Bundled with upstream Niubash 1.5.8

| Component | Version | License | License text |
|---|---|---|---|
| Niubash | 1.5.8 | MIT | `licenses/niubash/` (in the tree, from upstream) |
| WinuxCmd | 1.2.9 | see upstream | `licenses/winuxcmd/` |
| niu-git | 2.56.0 | GPL-2.0-only WITH GCC-exception-2.0 (git) | `licenses/niugit/` |
| gawk | — | GPL-3.0-or-later | `licenses/gawk/` |
| fd, ripgrep | — | MIT / Apache-2.0 OR MIT | `licenses/fd/`, `licenses/ripgrep/` |

## Added by this repository (P0)

| Package | Version | License | Source | License text |
|---|---|---|---|---|
| niu-extras (unzip, shasum, perl forwarder) | 0.1.0 | MIT | built from `crates/niu-extras` | `niu-env-LICENSE.txt` |
| Strawberry Perl (portable) | 5.42.3.2 | GPL-1.0-or-later OR Artistic-1.0-Perl | https://github.com/StrawberryPerl/Perl-Dist-Strawberry/releases/download/SP_54232_64bit/strawberry-perl-5.42.3.2-64bit-portable.zip | `strawberry-perl-LICENSE.txt` |
| bsdtar (tar, bsdtar) | 3.8.1 | BSD-2-Clause | official WPM index | upstream license inside the binary's package metadata |

## Installed from the official WPM index (P1)

| Package | Version | License | Provides | Artifact SHA-256 (first 16) |
|---|---|---|---|---|
| bsdtar | 3.8.1 | BSD-2-Clause | tar, bsdtar | `550fc86489a24c07…` |
| zstd | 1.5.7 | BSD-3-Clause OR GPL-2.0-only | zstd, unzstd, zstdcat | `acb4e8111511749d…` |
| openssl | 4.0.2 | Apache-2.0 | openssl | `680d58facb249743…` |
| zip | 3.0 | Info-ZIP | zip | `1c36a57ecb35eb1b…` |
| 7zip | 9.20 | LGPL-2.1-or-later | 7z, 7za | `2a3afe19c180f837…` |

The official WPM index records each package's license string; full texts for
WPM packages are redistributed with the packages themselves (e.g. OpenSSL's
`LICENSE.txt` inside `winuxcmd/opt/openssl/`).

## Artifact hashes

| Artifact | SHA-256 | Size (bytes) |
|---|---|---|
| niubash-v1.5.8-win-x64.tar.gz | `256bd2f3a3f2ce9c6abfd2fa85f099ec02ac3bc17cfa4bc2ad7a0c50cedbac61` | 35646887 |
| strawberry-perl-5.42.3.2-64bit-portable.zip | `102f1c85d0b12e3e03931e07bf755a12d556726fac2f1a5f18f64f09f74f1cca` | 304799903 |
| bsdtar 3.8.1 (exe) | `550fc86489a24c0774d3cafbe326c1da01f374521154e9f0b9b77332b48e8b46` | 1960448 |
| zstd 1.5.7 (zip) | `acb4e8111511749dc7a3ebedca9b04190e37a17afeb73f55d4425dbf0b90fad9` | 1747181 |
| openssl 4.0.2 (zip) | `680d58facb2497437e4a747c5ae1d06892746ca28774393ea58377bd64562f20` | 6895318 |
| zip 3.0 (zip) | `1c36a57ecb35eb1b398aa05173297ad6b163b4ec1f5d5919ba33cecc91f8cf52` | 234341 |
| 7zip 9.20 (zip) | `2a3afe19c180f8373fa02ff00254d5394fec0349f5804e0ad2f6067854ff28ac` | 384846 |
