# niu command ranking - 2026-12-20

- shell calls analysed: **75,089**
- sessions: **524**
- distinct commands: **338**
- parse failures: **0**

Score: `score = 0.45*session_pct + 0.30*call_pct + 0.25*gap`

Gap scale:
- `100` - missing from the tree, observed failures
- `60` - missing from the tree, no observed failure
- `20` - installable from the official WPM index
- `0` - already available in the baseline tree

> Pinned P0 regardless of rank: `unzip`, `perl`, `shasum`
> Sample bias: The corpus is this machine's DSH plugin-development sessions; it under-represents data science, packaging and build toolchains.

## By calls

| command | calls | sessions | failures | availability | cost | score | tier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| echo | 70058 | 516 | 117 | builtin-winuxcmd | C0 | 75.0 | baseline |
| cd | 63412 | 484 | 88 | shell-builtin | C0 | 69.363 | baseline |
| head | 57351 | 515 | 94 | builtin-winuxcmd | C0 | 69.471 | baseline |
| grep | 45219 | 493 | 38 | builtin-winuxcmd | C0 | 62.358 | baseline |
| git | 22612 | 423 | 12 | baseline-package | C0 | 46.572 | baseline |
| ls | 19323 | 504 | 23 | builtin-winuxcmd | C0 | 52.228 | baseline |
| sed | 15347 | 441 | 22 | builtin-winuxcmd | C0 | 45.031 | baseline |
| node | 14590 | 353 | 37 | wpm-official | C3 | 42.033 | non-goal |
| tail | 13394 | 402 | 24 | builtin-winuxcmd | C0 | 40.794 | baseline |
| python | 10224 | 344 | 27 | wpm-official | C3 | 39.378 | non-goal |
| cat | 7721 | 461 | 22 | builtin-winuxcmd | C0 | 43.51 | baseline |
| npm | 5434 | 251 | 6 | missing | C3 | 49.216 | non-goal |
| gh | 4827 | 189 | 3 | wpm-official | C1 | 23.55 | P1-review |
| wc | 4214 | 438 | 5 | builtin-winuxcmd | C0 | 40.002 | baseline |
| curl | 3840 | 282 | 1 | wpm-official | C1 | 31.237 | P1-review |
| find | 3092 | 403 | 1 | builtin-winuxcmd | C0 | 36.469 | baseline |
| npx | 2192 | 131 | 0 | missing | C3 | 27.363 | non-goal |
| sort | 1901 | 316 | 0 | builtin-winuxcmd | C0 | 28.372 | baseline |
| printf | 1528 | 199 | 5 | builtin-winuxcmd | C0 | 18.009 | baseline |
| rm | 1501 | 239 | 2 | builtin-winuxcmd | C0 | 21.486 | baseline |
| mkdir | 1468 | 343 | 2 | builtin-winuxcmd | C0 | 30.541 | baseline |
| cut | 1294 | 191 | 0 | builtin-winuxcmd | C0 | 17.211 | baseline |
| powershell | 1276 | 58 | 29 | missing | C2 | 30.605 | out-of-scope |
| sleep | 1215 | 170 | 5 | builtin-winuxcmd | C0 | 15.346 | baseline |
| cp | 1213 | 170 | 1 | builtin-winuxcmd | C0 | 15.345 | baseline |
| tr | 1198 | 197 | 1 | builtin-winuxcmd | C0 | 17.693 | baseline |
| date | 1155 | 232 | 0 | builtin-winuxcmd | C0 | 20.727 | baseline |
| tar | 1114 | 164 | 0 | wpm-official | C1 | 19.779 | P1-review |
| awk | 917 | 199 | 0 | baseline-package | C0 | 17.747 | baseline |
| pnpm | 898 | 95 | 0 | missing | C3 | 23.669 | non-goal |
| rg | 776 | 36 | 4 | baseline-package | C0 | 3.472 | baseline |
| export | 727 | 47 | 1 | shell-builtin | C0 | 4.41 | baseline |
| pwd | 530 | 320 | 0 | builtin-winuxcmd | C0 | 28.134 | baseline |
| uniq | 448 | 151 | 0 | builtin-winuxcmd | C0 | 13.36 | baseline |
| diff | 339 | 96 | 0 | builtin-winuxcmd | C0 | 8.517 | baseline |
| exit | 314 | 18 | 4 | shell-builtin | C0 | 1.704 | baseline |
| break | 269 | 97 | 0 | shell-builtin | C0 | 8.574 | baseline |
| set | 260 | 78 | 0 | shell-builtin | C0 | 6.914 | baseline |
| netstat | 229 | 51 | 4 | missing | C2 | 29.546 | out-of-scope |
| cygpath | 198 | 15 | 2 | builtin-winuxcmd | C0 | 1.393 | baseline |

## By sessions

| command | sessions | calls | failures | availability | cost | score | tier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| echo | 516 | 70058 | 117 | builtin-winuxcmd | C0 | 75.0 | baseline |
| head | 515 | 57351 | 94 | builtin-winuxcmd | C0 | 69.471 | baseline |
| ls | 504 | 19323 | 23 | builtin-winuxcmd | C0 | 52.228 | baseline |
| grep | 493 | 45219 | 38 | builtin-winuxcmd | C0 | 62.358 | baseline |
| cd | 484 | 63412 | 88 | shell-builtin | C0 | 69.363 | baseline |
| cat | 461 | 7721 | 22 | builtin-winuxcmd | C0 | 43.51 | baseline |
| sed | 441 | 15347 | 22 | builtin-winuxcmd | C0 | 45.031 | baseline |
| wc | 438 | 4214 | 5 | builtin-winuxcmd | C0 | 40.002 | baseline |
| git | 423 | 22612 | 12 | baseline-package | C0 | 46.572 | baseline |
| find | 403 | 3092 | 1 | builtin-winuxcmd | C0 | 36.469 | baseline |
| tail | 402 | 13394 | 24 | builtin-winuxcmd | C0 | 40.794 | baseline |
| node | 353 | 14590 | 37 | wpm-official | C3 | 42.033 | non-goal |
| python | 344 | 10224 | 27 | wpm-official | C3 | 39.378 | non-goal |
| mkdir | 343 | 1468 | 2 | builtin-winuxcmd | C0 | 30.541 | baseline |
| pwd | 320 | 530 | 0 | builtin-winuxcmd | C0 | 28.134 | baseline |
| sort | 316 | 1901 | 0 | builtin-winuxcmd | C0 | 28.372 | baseline |
| curl | 282 | 3840 | 1 | wpm-official | C1 | 31.237 | P1-review |
| npm | 251 | 5434 | 6 | missing | C3 | 49.216 | non-goal |
| rm | 239 | 1501 | 2 | builtin-winuxcmd | C0 | 21.486 | baseline |
| date | 232 | 1155 | 0 | builtin-winuxcmd | C0 | 20.727 | baseline |
| printf | 199 | 1528 | 5 | builtin-winuxcmd | C0 | 18.009 | baseline |
| awk | 199 | 917 | 0 | baseline-package | C0 | 17.747 | baseline |
| tr | 197 | 1198 | 1 | builtin-winuxcmd | C0 | 17.693 | baseline |
| cut | 191 | 1294 | 0 | builtin-winuxcmd | C0 | 17.211 | baseline |
| gh | 189 | 4827 | 3 | wpm-official | C1 | 23.55 | P1-review |
| sleep | 170 | 1215 | 5 | builtin-winuxcmd | C0 | 15.346 | baseline |
| cp | 170 | 1213 | 1 | builtin-winuxcmd | C0 | 15.345 | baseline |
| tar | 164 | 1114 | 0 | wpm-official | C1 | 19.779 | P1-review |
| uniq | 151 | 448 | 0 | builtin-winuxcmd | C0 | 13.36 | baseline |
| npx | 131 | 2192 | 0 | missing | C3 | 27.363 | non-goal |
| break | 97 | 269 | 0 | shell-builtin | C0 | 8.574 | baseline |
| diff | 96 | 339 | 0 | builtin-winuxcmd | C0 | 8.517 | baseline |
| pnpm | 95 | 898 | 0 | missing | C3 | 23.669 | non-goal |
| true | 87 | 198 | 0 | shell-builtin | C0 | 7.672 | baseline |
| file | 85 | 144 | 0 | builtin-winuxcmd | C0 | 7.474 | baseline |
| set | 78 | 260 | 0 | shell-builtin | C0 | 6.914 | baseline |
| du | 78 | 192 | 0 | builtin-winuxcmd | C0 | 6.885 | baseline |
| basename | 71 | 139 | 0 | builtin-winuxcmd | C0 | 6.251 | baseline |
| test | 69 | 144 | 0 | shell-builtin | C0 | 6.079 | baseline |
| od | 63 | 155 | 0 | builtin-winuxcmd | C0 | 5.561 | baseline |

## By gap (missing or not-yet-installed only)

| command | gap | failures | sessions | calls | availability | cost | score | tier |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| tsc | 100 | 1 | 8 | 17 | missing | C2 | 25.705 | P2 |
| agent-reach | 100 | 8 | 7 | 35 | missing | C2 | 25.625 | P2 |
| niu | 100 | 9 | 7 | 26 | missing | C2 | 25.622 | P2 |
| wsl | 100 | 2 | 5 | 198 | missing | C2 | 25.521 | P2 |
| start | 100 | 4 | 4 | 4 | missing | C2 | 25.351 | P2 |
| obscura | 100 | 1 | 2 | 29 | missing | C2 | 25.187 | P2 |
| ctags | 100 | 4 | 2 | 6 | missing | C2 | 25.177 | P2 |
| Get-ChildItem | 100 | 1 | 2 | 4 | missing | C2 | 25.176 | P2 |
| Select-Object | 100 | 1 | 2 | 4 | missing | C2 | 25.176 | P2 |
| codegraph | 100 | 4 | 2 | 4 | missing | C2 | 25.176 | P2 |
| flash-sh | 100 | 4 | 2 | 4 | missing | C2 | 25.176 | P2 |
| tree-sitter | 100 | 2 | 2 | 4 | missing | C2 | 25.176 | P2 |
| ego-browser | 100 | 2 | 2 | 2 | missing | C2 | 25.175 | P2 |
| fixbom.sh | 100 | 1 | 1 | 33 | missing | C2 | 25.101 | P2 |
| docker | 100 | 1 | 1 | 1 | missing | C2 | 25.088 | P2 |
| rp | 100 | 2 | 1 | 3 | missing | C2 | 25.088 | P2 |
| sessions | 100 | 1 | 1 | 1 | missing | C2 | 25.088 | P2 |
| wpm-desktop | 100 | 1 | 1 | 1 | missing | C2 | 25.088 | P2 |
| dsh | 60 | 0 | 47 | 190 | missing | C2 | 19.18 | P2 |
| chrome | 60 | 0 | 12 | 46 | missing | C2 | 16.066 | P2 |
| certutil | 60 | 0 | 11 | 12 | missing | C2 | 15.964 | P2 |
| close_one | 60 | 0 | 9 | 90 | missing | C2 | 15.823 | P2 |
| const | 60 | 0 | 8 | 74 | missing | C2 | 15.729 | P2 |
| mcporter | 60 | 0 | 6 | 40 | missing | C2 | 15.54 | P2 |
| run | 60 | 0 | 6 | 37 | missing | C2 | 15.539 | P2 |
| iconv | 60 | 0 | 6 | 6 | missing | C2 | 15.526 | P2 |
| probe | 60 | 0 | 5 | 44 | missing | C2 | 15.455 | P2 |
| nvm | 60 | 0 | 5 | 9 | missing | C2 | 15.44 | P2 |
| import | 60 | 0 | 5 | 6 | missing | C2 | 15.439 | P2 |
| dl | 60 | 0 | 4 | 20 | missing | C2 | 15.357 | P2 |
| vitest | 60 | 0 | 4 | 20 | missing | C2 | 15.357 | P2 |
| esbuild | 60 | 0 | 4 | 14 | missing | C2 | 15.355 | P2 |
| genver | 60 | 0 | 4 | 4 | missing | C2 | 15.351 | P2 |
| run-dsh.sh | 60 | 0 | 3 | 57 | missing | C2 | 15.286 | P2 |
| chk | 60 | 0 | 3 | 24 | missing | C2 | 15.272 | P2 |
| asar | 60 | 0 | 3 | 21 | missing | C2 | 15.271 | P2 |
| node_modules | 60 | 0 | 3 | 18 | missing | C2 | 15.269 | P2 |
| q | 60 | 0 | 3 | 17 | missing | C2 | 15.269 | P2 |
| tmp | 60 | 0 | 3 | 17 | missing | C2 | 15.269 | P2 |
| msedge | 60 | 0 | 3 | 7 | missing | C2 | 15.265 | P2 |

## Pinned P0 (required by R2, not by rank)

| command | calls | sessions | failures | availability | cost | score | tier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| shasum | 7 | 7 | 2 | self-provided | C2 | 0.613 | P0 |
| unzip | 4 | 3 | 3 | self-provided | C2 | 0.263 | P0 |
| perl | 3 | 3 | 3 | self-provided | C2 | 0.263 | P0 |

These stay P0 regardless of how rarely they appear: every observed call failed, and a missing command suppresses its own demand.

## Cost tiers

- `C0` - already configured (baseline tree)
- `C1` - official WPM package, version-pinned only
- `C2` - small native tool shipped by this repo
- `C3` - large third-party runtime
- `C4` - would need a fork or a rewrite
