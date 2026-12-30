#Requires -Version 5.1
<#
.SYNOPSIS
    Install the portable niu-env tree on this Windows machine.

.DESCRIPTION
    Downloads the portable.tar.gz asset and SHA256SUMS from GitHub Releases,
    verifies the SHA-256, extracts the tree with the tar.exe that ships with
    Windows, runs `niu-env doctor` and swaps the verified tree into place.
    Nothing is written outside InstallDir (and the user PATH only when
    -AddToPath is given).

.PARAMETER Version
    Release version, e.g. 0.1.0. Default: latest release.

.PARAMETER InstallDir
    Target directory. Default: %LOCALAPPDATA%\Programs\niu-env.

.PARAMETER ArchivePath
    Install from a local portable.tar.gz instead of downloading. SHA256SUMS is
    read from the same directory when present.

.PARAMETER Repo
    GitHub repository that publishes the release. Default: drscrewdriver/niu-env.

.PARAMETER AddToPath
    Prepend InstallDir to the *user* PATH so `niu` and `niu-env` resolve to this
    tree in new terminals. Off by default.

.EXAMPLE
    irm https://github.com/drscrewdriver/niu-env/releases/latest/download/install.ps1 | iex

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -AddToPath
#>
[CmdletBinding()]
param(
    [string]$Version = 'latest',
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\niu-env'),
    [string]$ArchivePath,
    [string]$Repo = 'drscrewdriver/niu-env',
    [switch]$AddToPath
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
} catch {
    # Newer runtimes default to TLS 1.2+ already.
}

function Write-Step([string]$Message) { Write-Host "niu-env install: $Message" }

$InstallDir = [IO.Path]::GetFullPath($InstallDir)
$stamp = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfff')
$work = Join-Path ([IO.Path]::GetTempPath()) ('niu-env-dl-' + [guid]::NewGuid().ToString('N'))
$staging = $null
$backup = $null
$installed = $false

New-Item -ItemType Directory -Path $work -Force | Out-Null
try {
    if ($ArchivePath) {
        $archive = (Resolve-Path -LiteralPath $ArchivePath).Path
        $archiveName = Split-Path -Leaf $archive
        $sumsPath = Join-Path (Split-Path -Parent $archive) 'SHA256SUMS'
    } else {
        if ($Version -eq 'latest') {
            Write-Step 'resolving the latest release'
            $release = Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest" `
                -Headers @{ 'User-Agent' = 'niu-env-installer'; 'Accept' = 'application/vnd.github+json' }
            $tag = [string]$release.tag_name
            if (-not $tag) { throw "could not resolve the latest release of $Repo" }
            $version = $tag.TrimStart('v')
            $base = "https://github.com/$Repo/releases/download/$tag"
        } else {
            $version = $Version.TrimStart('v')
            $base = "https://github.com/$Repo/releases/download/v$version"
        }
        $archiveName = "niu-env-$version-portable.tar.gz"
        $archive = Join-Path $work $archiveName
        $sumsPath = Join-Path $work 'SHA256SUMS'
        Write-Step "downloading $archiveName"
        Invoke-WebRequest -UseBasicParsing -Uri "$base/$archiveName" -OutFile $archive
        Write-Step 'downloading SHA256SUMS'
        Invoke-WebRequest -UseBasicParsing -Uri "$base/SHA256SUMS" -OutFile $sumsPath
    }

    if (-not (Test-Path -LiteralPath $archive -PathType Leaf)) {
        throw "archive not found: $archive"
    }
    if (-not (Test-Path -LiteralPath $sumsPath -PathType Leaf)) {
        throw "SHA256SUMS not found next to the archive; refusing to install unverified bytes"
    }

    $expected = $null
    foreach ($line in Get-Content -LiteralPath $sumsPath) {
        if ($line -match '^\s*([0-9a-fA-F]{64})\s+\*?(.+?)\s*$') {
            if ($Matches[2] -eq $archiveName) { $expected = $Matches[1].ToLowerInvariant() }
        }
    }
    if (-not $expected) { throw "no SHA-256 entry for $archiveName in $sumsPath" }
    $actual = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $expected) {
        throw "SHA-256 mismatch for $archiveName`n  expected $expected`n  actual   $actual"
    }
    Write-Step "SHA-256 verified ($actual)"

    $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
    if (-not (Test-Path -LiteralPath $tar -PathType Leaf)) {
        throw "tar.exe not found at $tar (Windows 10 1803 or newer is required)"
    }

    $parent = Split-Path -Parent $InstallDir
    if ($parent) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
    $staging = "$InstallDir.staging-$stamp"
    New-Item -ItemType Directory -Path $staging -Force | Out-Null
    Write-Step 'extracting the portable tree'
    & $tar -xzf $archive -C $staging
    if ($LASTEXITCODE -ne 0) { throw "tar.exe failed with exit code $LASTEXITCODE" }
    $tree = Join-Path $staging 'niu-env'
    if (-not (Test-Path -LiteralPath (Join-Path $tree 'niu-env.exe') -PathType Leaf)) {
        throw "the archive did not contain niu-env/niu-env.exe"
    }

    Write-Step 'running niu-env doctor on the extracted tree'
    & (Join-Path $tree 'niu-env.exe') doctor | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "niu-env doctor failed on the extracted tree (exit $LASTEXITCODE)" }

    if (Test-Path -LiteralPath $InstallDir) {
        $backup = "$InstallDir.bak-$stamp"
        Move-Item -LiteralPath $InstallDir -Destination $backup
    }
    Move-Item -LiteralPath $tree -Destination $InstallDir
    $installed = $true
    if ($backup -and (Test-Path -LiteralPath $backup)) {
        Remove-Item -LiteralPath $backup -Recurse -Force
        $backup = $null
    }
    Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
    $staging = $null

    if ($AddToPath) {
        $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
        $entries = @()
        if ($userPath) { $entries = @($userPath -split ';' | Where-Object { $_ -ne '' }) }
        if (-not ($entries | Where-Object { $_.TrimEnd('\') -ieq $InstallDir.TrimEnd('\') })) {
            $entries = @($InstallDir) + $entries
            [Environment]::SetEnvironmentVariable('Path', ($entries -join ';'), 'User')
            Write-Step "prepended $InstallDir to the user PATH (open a new terminal to pick it up)"
        } else {
            Write-Step "$InstallDir is already on the user PATH"
        }
        $env:Path = "$InstallDir;$env:Path"
    }

    Write-Host ''
    Write-Host "niu-env installed to $InstallDir"
    Write-Host "  doctor : & '$InstallDir\niu-env.exe' doctor"
    Write-Host "  shell  : & '$InstallDir\niu.exe' -lc 'unzip --help; perl -v; shasum -a 256 README.md'"
    if (-not $AddToPath) {
        Write-Host '  Tip    : re-run with -AddToPath to put this tree''s niu.exe on your user PATH.'
    }
} catch {
    if ($installed) {
        if (Test-Path -LiteralPath $InstallDir) { Remove-Item -LiteralPath $InstallDir -Recurse -Force -ErrorAction SilentlyContinue }
    }
    if ($backup -and (Test-Path -LiteralPath $backup) -and -not (Test-Path -LiteralPath $InstallDir)) {
        try { Move-Item -LiteralPath $backup -Destination $InstallDir } catch { Write-Warning "could not restore backup: $_" }
    }
    Write-Error "niu-env install failed: $($_.Exception.Message)"
    exit 1
} finally {
    if ($staging -and (Test-Path -LiteralPath $staging)) {
        Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $work) {
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    }
}
