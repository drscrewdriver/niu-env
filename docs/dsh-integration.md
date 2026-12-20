# Next slice (not executed): point DSH's shell backend at `dist/niu-env/niu.exe`

This is a **proposal only**. Nothing in the DSH profile, the desktop settings,
or the host environment has been changed by the niu-env work. It is written
down so the change can be reviewed and rolled back without rediscovery.

## What changes

`dsh-bash-terminal-ts` (the DSH shell tool backend) resolves `niu.exe` from
its configured executable path. The slice would add an opt-in setting — e.g.
`niuExecutable` — whose value can point at
`E:/test/rewrite-agently/mine-dsh-plugins/niu-env/dist/niu-env/niu.exe`, and
select it for one session or profile.

## Why it is safe to try

- The tree is self-contained; `niu.exe` derives its WinuxCmd root from its own
  directory when `NIU_ROOT` is not inherited.
- The shell tool's parent environment must not export `NIU_ROOT` /
  `WINUXCMD_HOME` pointing at the installed Niubash, or the portable binary will
  use the installed WinuxCmd. The backend must clear them (or set them to the
  tree) when launching `niu.exe` — the same scrubbing `niu-env doctor` does.
- `niu-env doctor --json` (exit 0, 27/27 ok) is the acceptance gate before
  switching a session.

## Acceptance for the slice

1. In a fresh session using the tree, `command -v unzip perl shasum zstd`
   all resolve under `dist/niu-env/winuxcmd/usr/bin`.
2. `dsh-bash-terminal-ts`'s own smoke test passes against the tree.
3. A session can switch back to the installed Niubash without restarting the
   host (setting is read per launch), or by reverting the profile edit.

## Rollback point

- Before: the profile/settings value that named the installed `niu.exe`
  (record the exact path and any env override).
- After: restore that value; no file inside the niu-env tree is modified by
  DSH, and the tree can be deleted without affecting the installed Niubash.

## Out of scope for the slice

- Replacing the global `niu` on PATH.
- Changing the user's default terminal in DSH settings.
- Editing `~/.dsh` session logs or the desktop profile directly.
