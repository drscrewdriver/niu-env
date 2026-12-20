#!/usr/bin/env node
/**
 * extract.mjs - pull every niu-backed `shell` tool call out of local DSH session logs.
 *
 * Input : `~/.dsh/sessions/**\/session.v4.jsonl.zstd` (read-only, never written)
 * Output: `<out-dir>/raw.jsonl` - one JSON object per niu shell call, plus
 *         `<out-dir>/stats.json` - counters that make the extraction auditable.
 *
 * The raw file contains the literal commands, so it is written outside the
 * repository (default `%TEMP%/niu-env-rank/`) and `.gitignore` keeps
 * `reports/raw/` out of the repo as a second line of defence.
 *
 * Session log shape (schema v4, as of DSH 0.3.x):
 *   every line is `{type, seq, time, data}`
 *   - `request/header` carries `data.header.tools[]`; the `shell` tool's
 *     description names the backend ("Execute a bash command (Niubash niu -lc
 *     <command>)"), which is how a niu session is distinguished from a
 *     PowerShell one.
 *   - `tool/call` carries `data.name` and `data.arguments` (a JSON string).
 *   - `tool/result` carries `data.toolCallId` and `data.content[].text`.
 *
 * The log is a sequence of independent zstd frames appended as the session
 * grows, so the file is split on the frame magic and each frame is decoded on
 * its own; Node's streaming decompressor stops after the first frame.
 */

import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import zlib from 'node:zlib';

const ZSTD_MAGIC = Buffer.from([0x28, 0xb5, 0x2f, 0xfd]);
const NIU_BACKEND_MARKERS = ['niu -lc', 'Niubash', 'Niubash niu'];

// Every session's `shell` tool description starts with
//   "The user's chosen default terminal (… Default terminal) is <backend>;"
// so the backend can be read without guessing from the commands themselves.
const BACKEND_DECLARATIONS = [
  ['niu', ['is niu;', 'Niubash niu']],
  ['gitbash', ['is gitbash;']],
  ['msys2', ['is msys2;']],
  ['wsl', ['is wsl;']],
  ['powershell', ['is powershell;']],
  ['cmd', ['is cmd;']],
];

function parseArgs(argv) {
  const args = {
    sessions: path.join(os.homedir(), '.dsh', 'sessions'),
    out: path.join(os.tmpdir(), 'niu-env-rank'),
    since: null,
    limit: null,
    quiet: false,
    allBackends: false,
  };
  for (let i = 0; i < argv.length; i += 1) {
    const flag = argv[i];
    const value = () => {
      const next = argv[i + 1];
      if (next === undefined) throw new Error(`${flag} needs a value`);
      i += 1;
      return next;
    };
    switch (flag) {
      case '--sessions': args.sessions = value(); break;
      case '--out': args.out = value(); break;
      case '--since': args.since = value(); break;
      case '--limit': args.limit = Number(value()); break;
      case '--quiet': args.quiet = true; break;
      case '--all-backends': args.allBackends = true; break;
      case '-h':
      case '--help':
        console.log(
          'usage: node extract.mjs [--sessions DIR] [--out DIR] [--since YYYY-MM-DD] [--limit N] [--quiet] [--all-backends]',
        );
        process.exit(0);
        break;
      default:
        throw new Error(`unknown argument: ${flag}`);
    }
  }
  return args;
}

/** Split a multi-frame zstd file on the frame magic and decode each frame. */
function decodeSessionLog(buffer) {
  const offsets = [];
  for (let i = 0; i + 4 <= buffer.length; i += 1) {
    if (
      buffer[i] === ZSTD_MAGIC[0] &&
      buffer[i + 1] === ZSTD_MAGIC[1] &&
      buffer[i + 2] === ZSTD_MAGIC[2] &&
      buffer[i + 3] === ZSTD_MAGIC[3]
    ) {
      offsets.push(i);
    }
  }
  if (offsets.length === 0) throw new Error('no zstd frame found');
  const parts = [];
  let decoded = 0;
  for (let f = 0; f < offsets.length; f += 1) {
    const start = offsets[f];
    const end = f + 1 < offsets.length ? offsets[f + 1] : buffer.length;
    try {
      parts.push(zlib.zstdDecompressSync(buffer.subarray(start, end)).toString('utf8'));
      decoded += 1;
    } catch {
      // A truncated tail frame is normal for a session that is still open.
    }
  }
  return { text: parts.join(''), frames: offsets.length, decoded };
}

function findSessionLogs(root) {
  const found = [];
  const stack = [root];
  while (stack.length) {
    const dir = stack.pop();
    let entries;
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      continue;
    }
    for (const entry of entries) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) stack.push(full);
      else if (entry.name === 'session.v4.jsonl.zstd') found.push(full);
    }
  }
  found.sort();
  return found;
}

function shellBackendOf(headerRecord) {
  const tools = headerRecord?.data?.header?.tools;
  if (!Array.isArray(tools)) return null;
  const shell = tools.find((tool) => tool?.name === 'shell');
  if (!shell) return null;
  const description = String(shell.description ?? '');
  for (const [backend, markers] of BACKEND_DECLARATIONS) {
    if (markers.some((marker) => description.includes(marker))) return backend;
  }
  // Older sessions predate the "default terminal" sentence; fall back to the
  // niu-specific wording.
  if (NIU_BACKEND_MARKERS.some((marker) => description.includes(marker))) return 'niu';
  return 'other';
}

function resultText(record) {
  const message = record?.data?.message;
  const content = record?.data?.content ?? message?.content;
  if (Array.isArray(content)) {
    return content
      .map((part) => (typeof part === 'string' ? part : part?.text ?? ''))
      .join('');
  }
  if (typeof content === 'string') return content;
  return '';
}

/**
 * The call id of a `tool/result` moved between log revisions: older records put
 * it at `data.toolCallId`, newer ones nest it under `data.message.toolCallId`
 * (with `data.message.source.callId` as a second copy). Accept all three so the
 * join works for every session on disk.
 */
function resultCallId(record) {
  const data = record?.data;
  if (!data) return null;
  return (
    data.toolCallId ??
    data.message?.toolCallId ??
    data.message?.source?.callId ??
    null
  );
}

function extractSession(logPath, sessionId, options) {
  const buffer = fs.readFileSync(logPath);
  const { text, frames, decoded } = decodeSessionLog(buffer);
  const lines = text.split('\n').filter((line) => line.trim());
  const records = [];
  for (const line of lines) {
    try {
      records.push(JSON.parse(line));
    } catch {
      // Ignore a partially written trailing line.
    }
  }

  const header = records.find((record) => record?.type === 'request/header');
  const backend = shellBackendOf(header);
  const results = new Map();
  for (const record of records) {
    if (record?.type === 'tool/result') {
      const callId = resultCallId(record);
      if (callId) results.set(callId, record);
    }
  }

  const calls = [];
  for (const record of records) {
    if (record?.type !== 'tool/call') continue;
    if (record.data?.name !== 'shell') continue;
    let parsed;
    try {
      parsed = JSON.parse(record.data.arguments ?? '{}');
    } catch {
      parsed = null;
    }
    const command = parsed?.command ?? null;
    if (typeof command !== 'string' || !command.trim()) continue;
    const callId = record.data.callId ?? null;
    const result = callId ? results.get(callId) ?? null : null;
    const output = result ? resultText(result) : '';
    const exitCodeMatch = /\[exit code: (-?\d+)\]/.exec(output);
    calls.push({
      session: sessionId,
      backend,
      seq: record.seq ?? null,
      time: record.time ?? null,
      callId,
      turn: record.data?.turn ?? null,
      step: record.data?.step ?? null,
      description: parsed?.description ?? null,
      workdir: parsed?.workdir ?? null,
      background: Boolean(parsed?.run_in_background),
      command,
      exitCode: exitCodeMatch ? Number(exitCodeMatch[1]) : null,
      outputBytes: output.length,
      // Only the markers that matter for the ranking; the body stays local.
      failureMarkers: failureMarkers(output, exitCodeMatch ? Number(exitCodeMatch[1]) : null),
    });
  }

  return {
    sessionId,
    logPath,
    backend,
    frames,
    decoded,
    records: records.length,
    calls,
  };
}

function failureMarkers(output, exitCode) {
  const markers = [];
  if (exitCode === 127) markers.push('exit127');
  const lowered = output.toLowerCase();
  if (lowered.includes('command not found')) markers.push('command-not-found');
  if (lowered.includes('not recognized as the name of a cmdlet')) markers.push('not-recognized');
  if (lowered.includes('no such file or directory')) markers.push('enoent');
  if (lowered.includes('[exit code:')) {
    const all = [...output.matchAll(/\[exit code: (-?\d+)\]/g)].map((m) => Number(m[1]));
    if (all.some((code) => code !== 0)) markers.push('nonzero-exit');
  }
  return markers;
}

function main() {
  const args = parseArgs(process.argv.slice(2));
  if (!fs.existsSync(args.sessions)) {
    console.error(`extract: sessions directory not found: ${args.sessions}`);
    process.exit(2);
  }
  const sinceMs = args.since ? Date.parse(args.since) : null;
  if (args.since && Number.isNaN(sinceMs)) {
    console.error(`extract: --since is not a date: ${args.since}`);
    process.exit(2);
  }

  const logs = findSessionLogs(args.sessions);
  const limited = args.limit ? logs.slice(0, args.limit) : logs;
  fs.mkdirSync(args.out, { recursive: true });
  const rawPath = path.join(args.out, 'raw.jsonl');
  const raw = fs.createWriteStream(rawPath, { encoding: 'utf8' });

  const stats = {
    generated_at: new Date().toISOString(),
    sessions_root: args.sessions,
    sessions_scanned: 0,
    sessions_with_shell_tool: 0,
    niu_sessions: 0,
    other_backend_sessions: 0,
    unreadable_sessions: 0,
    total_shell_calls: 0,
    niu_shell_calls: 0,
    calls_with_result: 0,
    calls_with_failure: 0,
    frames_decoded: 0,
    skipped_before_since: 0,
    by_backend: {},
  };

  for (const logPath of limited) {
    const sessionId = path.basename(path.dirname(logPath));
    stats.sessions_scanned += 1;
    let extracted;
    try {
      extracted = extractSession(logPath, sessionId, args);
    } catch (error) {
      stats.unreadable_sessions += 1;
      if (!args.quiet) console.error(`extract: skipping ${logPath}: ${error.message}`);
      continue;
    }
    stats.frames_decoded += extracted.decoded;
    if (extracted.backend === null) continue;
    stats.sessions_with_shell_tool += 1;
    if (extracted.backend !== 'niu') {
      stats.other_backend_sessions += 1;
      if (!args.allBackends) continue;
    }
    stats.niu_sessions += 1;
    for (const call of extracted.calls) {
      stats.total_shell_calls += 1;
      stats.by_backend[call.backend] = (stats.by_backend[call.backend] ?? 0) + 1;
      if (call.backend === 'niu') stats.niu_shell_calls += 1;
      if (sinceMs !== null && call.time !== null && call.time < sinceMs) {
        stats.skipped_before_since += 1;
        continue;
      }

      if (call.exitCode !== null) stats.calls_with_result += 1;
      if (call.failureMarkers.length) stats.calls_with_failure += 1;
      raw.write(`${JSON.stringify(call)}\n`);
    }
  }

  raw.end();
  raw.on('finish', () => {
    fs.writeFileSync(
      path.join(args.out, 'stats.json'),
      `${JSON.stringify(stats, null, 2)}\n`,
      'utf8',
    );
    if (!args.quiet) {
      console.log(`extract: ${stats.niu_sessions} niu sessions, ${stats.niu_shell_calls} niu shell calls; by backend: ${JSON.stringify(stats.by_backend)}`);
      console.log(`extract: raw -> ${rawPath}`);
      console.log(`extract: stats -> ${path.join(args.out, 'stats.json')}`);
    }
  });
}

main();
