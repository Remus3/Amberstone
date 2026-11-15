#!/usr/bin/env node
/**
 * tools/usage-mcp-server.js - Anthropic usage MCP server
 *
 * Add to Claude Code:
 *   claude mcp add anthropic-usage -- node "<repo>\tools\usage-mcp-server.js"
 *
 * Key resolution order:
 *   1. ANTHROPIC_USAGE_KEY env var
 *   2. <project root>/.anthropic-usage.key file (gitignored); the env var
 *      USAGE_MCP_KEY_FILE names another file instead (tests point it at a
 *      path that does not exist).
 *
 * s144 true-audit (S144-T-1887..1893, tests/test_usage_mcp_server_true_audit_s144.py):
 * every request has a deadline and a body cap; the report sums EVERY daily
 * bucket and follows next_page (bounded, and a cut is said); a 200 that is
 * not the report shape reads "unreadable", never $0; junk rows never print
 * NaN / [object Object]; a failed call is summarized, scrubbed, capped and
 * key-free; the dates are validated before the key is read.
 */

const https = require('https');
const readline = require('readline');
const fs = require('fs');
const path = require('path');

const KEY_FILE = process.env.USAGE_MCP_KEY_FILE
  || path.join(__dirname, '..', '.anthropic-usage.key');

// S144-T-1887: one stalled connection used to hang the tool call forever
// (and keep the server alive after its client had gone). The deadline
// covers the whole exchange, body included, so a slow drip cannot dodge it.
const DEFAULT_TIMEOUT_MS = 30000;
// The reports are small JSON; anything near this is not one.
const MAX_BODY_BYTES = 8 * 1024 * 1024;
// S144-T-1888: 1d buckets are paged (at most 31 a page), so a long range
// spans pages. Bounded so a server that always says has_more cannot loop us.
const PAGE_LIMIT = 31;
const MAX_PAGES = 24;
const MAX_RANGE_DAYS = 366;
// S144-T-1891: an echoed error body is cut to this many characters.
const ERROR_TEXT_CAP = 300;
const DAY_MS = 24 * 60 * 60 * 1000;

const API = 'https://api.anthropic.com/v1/organizations';

function loadKey() {
  if (process.env.ANTHROPIC_USAGE_KEY) return process.env.ANTHROPIC_USAGE_KEY.trim();
  try { return fs.readFileSync(KEY_FILE, 'utf8').trim(); } catch { return null; }
}

// A bad tool input: answered as an isError tool result naming the field.
class ToolInputError extends Error {}

const isObject = v => v !== null && typeof v === 'object' && !Array.isArray(v);

// GET `url`; resolves { status, body } (body parsed as JSON when it is JSON,
// else the text). Rejects on a network error, the deadline or the body cap.
// `opts.transport` (default https) lets a test drive a loopback http server.
function httpsGet(url, headers, opts = {}) {
  const transport = opts.transport || https;
  const timeoutMs = opts.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const maxBytes = opts.maxBytes ?? MAX_BODY_BYTES;
  return new Promise((resolve, reject) => {
    let settled = false;
    let req = null;
    let timer = null;
    const finish = (fn, value) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      fn(value);
    };
    const fail = (err) => {
      if (req && typeof req.destroy === 'function') req.destroy();
      finish(reject, err);
    };
    timer = setTimeout(
      () => fail(new Error(`request timed out after ${timeoutMs} ms`)), timeoutMs);
    try {
      req = transport.get(url, { headers }, (res) => {
        const chunks = [];
        let size = 0;
        res.on('data', (chunk) => {
          if (settled) return;
          size += chunk.length;
          if (size > maxBytes) {
            res.destroy();
            fail(new Error(`response too large (over ${maxBytes} bytes)`));
            return;
          }
          chunks.push(chunk);
        });
        res.on('end', () => {
          // Decoded once, whole: a multi-byte character split across two
          // chunks used to decode as two replacement characters.
          const text = Buffer.concat(chunks).toString('utf8');
          let body = text;
          try { body = JSON.parse(text); } catch { /* not JSON: keep the text */ }
          finish(resolve, { status: res.statusCode, body });
        });
        res.on('error', fail);
      });
    } catch (e) {
      fail(e);
      return;
    }
    req.on('error', fail);
  });
}

// -- dates (S144-T-1892) ------------------------------------------------------

const DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

function isoDay(ms) { return new Date(ms).toISOString().slice(0, 10); }

function parseDay(value, field) {
  if (typeof value !== 'string') {
    throw new ToolInputError(`${field} must be a YYYY-MM-DD string`);
  }
  const m = DATE_RE.exec(value);
  if (!m) throw new ToolInputError(`${field} must be YYYY-MM-DD`);
  const y = Number(m[1]);
  const mo = Number(m[2]);
  const d = Number(m[3]);
  const ms = Date.UTC(y, mo - 1, d);
  const back = new Date(ms);
  // Date.UTC rolls 2026-02-30 over to March 2 and maps years 0-99 to 19xx.
  if (back.getUTCFullYear() !== y || back.getUTCMonth() !== mo - 1
      || back.getUTCDate() !== d) {
    throw new ToolInputError(`${field} is not a real calendar date`);
  }
  return ms;
}

// start_date / end_date -> { startDate, endDate } (both YYYY-MM-DD, end
// inclusive). An absent (undefined / null) date defaults to yesterday (UTC),
// which is what the tool description promises; anything else must be a real
// YYYY-MM-DD date, start not after end, at most MAX_RANGE_DAYS days.
function parseDates(start, end, now = new Date()) {
  const today = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  const yesterday = today - DAY_MS;
  const s = start === undefined || start === null ? yesterday : parseDay(start, 'start_date');
  const e = end === undefined || end === null ? yesterday : parseDay(end, 'end_date');
  if (s > e) {
    throw new ToolInputError(
      `start_date ${isoDay(s)} is after end_date ${isoDay(e)}`);
  }
  const days = Math.round((e - s) / DAY_MS) + 1;
  if (days > MAX_RANGE_DAYS) {
    throw new ToolInputError(
      `date range is ${days} days; the cap is ${MAX_RANGE_DAYS}`);
  }
  return { startDate: isoDay(s), endDate: isoDay(e) };
}

// -- text hygiene ---------------------------------------------------------------

// RM-811: control characters escaped before any client-derived text reaches
// stderr (the RM-321 log-injection class), the core/log_scrub.py mapping.
// RM-825: that mapping now also escapes U+2028 / U+2029, the bidi marks
// (U+061C, U+200E, U+200F) and the bidi controls (U+202A..U+202E,
// U+2066..U+2069) as \uHHHH;
// tests/test_rm825_jsonrpc_scrub_host_residuals.py pins the two equal.
const hex = (cp, width) => cp.toString(16).padStart(width, '0');
const scrubLog = text => String(text).replace(
  /[\x00-\x1f\x7f-\x9f\\\u061c\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069]/g,
  ch => {
    if (ch === '\\') return '\\\\';
    const cp = ch.charCodeAt(0);
    return cp <= 0xff ? '\\x' + hex(cp, 2) : '\\u' + hex(cp, 4);
  });

const capText = (text, cap) => (text.length > cap ? `${text.slice(0, cap)}...` : text);

// S144-T-1891: a failed call's body used to be JSON.stringify'd whole into
// the tool result - unbounded, unscrubbed. Now: the API's own error type and
// message when it sent them, else the text; the key (when given) redacted
// FIRST, so a cut can never leave half of it; then scrubbed; then capped.
function summarizeError(body, key) {
  let text;
  if (isObject(body) && isObject(body.error)
      && (typeof body.error.type === 'string' || typeof body.error.message === 'string')) {
    const type = typeof body.error.type === 'string' ? body.error.type : 'error';
    const message = typeof body.error.message === 'string' ? body.error.message : '';
    text = message ? `${type}: ${message}` : type;
  } else if (typeof body === 'string') {
    text = body;
  } else {
    let json;
    try { json = JSON.stringify(body); } catch { json = undefined; }
    text = json === undefined ? String(body) : json;
  }
  if (typeof key === 'string' && key.length >= 8) text = text.split(key).join('[redacted]');
  return capText(scrubLog(text), ERROR_TEXT_CAP);
}

// -- the report ---------------------------------------------------------------

// Fetch every page of one report. Resolves { results: [row...], incomplete }
// or { error: '<label>: ...' }; rejects only on a transport failure.
async function fetchReport(get, endpoint, groupBy, startTs, endTs, headers, label, key) {
  const results = [];
  let page = null;
  for (let pages = 1; ; pages += 1) {
    const q = new URLSearchParams({
      starting_at: startTs, ending_at: endTs, bucket_width: '1d', limit: String(PAGE_LIMIT),
    });
    q.append('group_by[]', groupBy);
    if (page !== null) q.set('page', page);
    const res = await get(`${API}/${endpoint}?${q}`, headers);
    const status = isObject(res) && Number.isInteger(res.status) ? res.status : '?';
    if (status !== 200) {
      return { error: `${label}: HTTP ${status} - ${summarizeError(isObject(res) ? res.body : res, key)}` };
    }
    const body = res.body;
    const unreadable = { error: `${label}: unreadable response (HTTP 200, not a usage report)` };
    if (!isObject(body) || !Array.isArray(body.data)) return unreadable;
    for (const bucket of body.data) {
      if (!isObject(bucket) || !Array.isArray(bucket.results)) return unreadable;
      for (const row of bucket.results) if (isObject(row)) results.push(row);
    }
    const more = body.has_more === true;
    const next = typeof body.next_page === 'string' && body.next_page ? body.next_page : null;
    if (!more) return { results, incomplete: false };
    if (next === null || pages >= MAX_PAGES) return { results, incomplete: true, pages };
    page = next;
  }
}

const modelOf = row => (typeof row.model === 'string' && row.model ? row.model : 'other');
const tokens = v => (typeof v === 'number' && Number.isFinite(v) && v >= 0 ? v : 0);
const fmt = n => n.toLocaleString('en-US');

function amountOf(v) {
  let n = NaN;
  if (typeof v === 'number') n = v;
  else if (typeof v === 'string' && v.trim() !== '') n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function incompleteLine(rep) {
  return `  (incomplete: the API had more than the ${rep.pages || 'available'} page(s) read)`;
}

// Usage + cost for startDate..endDate (YYYY-MM-DD, inclusive). `deps.get`
// and `deps.loadKey` replace the transport and the key source in tests.
async function queryUsage(startDate, endDate, deps = {}) {
  const get = deps.get || httpsGet;
  const { startDate: s, endDate: e } = parseDates(startDate, endDate);
  const apiKey = (deps.loadKey || loadKey)();
  if (!apiKey) {
    throw new Error('no API key found (set ANTHROPIC_USAGE_KEY or write to .anthropic-usage.key)');
  }
  // ending_at is exclusive: the start of the day after endDate.
  const startTs = `${s}T00:00:00Z`;
  const endTs = `${isoDay(Date.parse(`${e}T00:00:00Z`) + DAY_MS)}T00:00:00Z`;
  const headers = { 'x-api-key': apiKey, 'anthropic-version': '2023-06-01' };

  const [cost, usage] = await Promise.all([
    fetchReport(get, 'cost_report', 'description', startTs, endTs, headers, 'Cost API', apiKey),
    fetchReport(get, 'usage_report/messages', 'model', startTs, endTs, headers, 'Usage API', apiKey),
  ]);

  const lines = [`Anthropic spend  ${s} to ${e}\n`];

  // -- Cost section (amounts are in cents -> / 100 for USD) ---------------------
  if (cost.error) {
    lines.push(`${cost.error}\n`);
  } else {
    const byCost = new Map();
    let total = 0;
    let skipped = 0;
    for (const row of cost.results) {
      const amt = amountOf(row.amount);
      if (amt === null) { skipped += 1; continue; }
      const m = modelOf(row);
      byCost.set(m, (byCost.get(m) || 0) + amt);
      total += amt;
    }
    lines.push('-- Cost (USD) --');
    for (const m of [...byCost.keys()].sort()) {
      lines.push(`  ${m}: $${(byCost.get(m) / 100).toFixed(4)}`);
    }
    if (skipped) lines.push(`  (${skipped} row(s) with an unreadable amount skipped)`);
    if (cost.incomplete) lines.push(incompleteLine(cost));
    lines.push(`  TOTAL: $${(total / 100).toFixed(2)}\n`);
  }

  // -- Token section, per model, summed over every bucket ----------------------
  if (usage.error) {
    lines.push(usage.error);
  } else {
    const byModel = new Map();
    for (const row of usage.results) {
      const m = modelOf(row);
      const acc = byModel.get(m) || { in: 0, out: 0, cw: 0, cr: 0 };
      const cc = isObject(row.cache_creation) ? row.cache_creation : {};
      acc.in += tokens(row.uncached_input_tokens);
      acc.out += tokens(row.output_tokens);
      acc.cw += tokens(cc.ephemeral_5m_input_tokens) + tokens(cc.ephemeral_1h_input_tokens);
      acc.cr += tokens(row.cache_read_input_tokens);
      byModel.set(m, acc);
    }
    lines.push('-- Tokens --');
    for (const m of [...byModel.keys()].sort()) {
      const a = byModel.get(m);
      lines.push(`  ${m}`);
      lines.push(`    in:${fmt(a.in)}  out:${fmt(a.out)}  cache_w:${fmt(a.cw)}  cache_r:${fmt(a.cr)}`);
    }
    if (usage.incomplete) lines.push(incompleteLine(usage));
  }

  return lines.join('\n');
}

// -- MCP stdio transport ------------------------------------------------------

const TOOLS = [{
  name: 'query_usage',
  description: 'Fetch Anthropic API usage broken down by model for a date range. Defaults to yesterday.',
  inputSchema: {
    type: 'object',
    properties: {
      start_date: { type: 'string', description: 'YYYY-MM-DD, UTC (default: yesterday)' },
      end_date:   { type: 'string', description: 'YYYY-MM-DD, UTC, inclusive (default: yesterday)' },
    },
  },
}];

const send = obj => process.stdout.write(JSON.stringify(obj) + '\n');
const rpcError = (id, code, message) =>
  send({ jsonrpc: '2.0', id, error: { code, message } });
const toolError = (id, message) => send({ jsonrpc: '2.0', id, result: {
  content: [{ type: 'text', text: `Error: ${capText(scrubLog(message), 1000)}` }], isError: true,
}});

// RM-811 residuals: JSON-RPC 2.0 section 4 - an id is a string, a number or
// null. The number must be finite: JSON.parse reads 1e400 / -1e400 (valid
// JSON) as +/-Infinity, which JSON.stringify writes back as null.
// RM-825 (b): and an integer id must be a SAFE integer. JSON.parse rounds an
// integer beyond 2^53 (9007199254740993 reads as ...992), so the reply would
// echo a different id; such an id is refused (-32600, id null) instead. 2^53
// itself is refused too: once parsed it cannot be told from 2^53 + 1.
const isValidId = v => v === null || typeof v === 'string'
  || (Number.isFinite(v) && (!Number.isInteger(v) || Number.isSafeInteger(v)));

async function handleLine(raw, noteId) {
  const line = raw.trim();
  if (!line) return;
  let msg;
  // RM-811: JSON-RPC 2.0 answers a parse error and an invalid request (any
  // JSON that is not an object; batches are not supported) with id null,
  // rather than dropping the line with no reply.
  try { msg = JSON.parse(line); } catch {
    rpcError(null, -32700, 'Parse error');
    return;
  }
  if (!isObject(msg)) {
    rpcError(null, -32600, 'Invalid Request');
    return;
  }

  const { id, method, params } = msg;

  // RM-811 residuals: an object / array / boolean id was echoed in an
  // ordinary reply. A present id of the wrong type makes the request
  // invalid (it is not a notification either): -32600 with id null, before
  // the id is noted for the internal-error reply.
  if (id !== undefined && !isValidId(id)) {
    rpcError(null, -32600, 'Invalid Request');
    return;
  }
  noteId(id);

  // RM-811 (the RM-769 shape): the method must be a string.
  if (typeof method !== 'string') {
    rpcError(id === undefined ? null : id, -32600, 'Invalid Request');
    return;
  }

  // RM-825 (a): a notification (no id member) gets no reply - JSON-RPC 2.0
  // section 4.1 - and does no work. initialize / ping / tools/list /
  // tools/call each used to answer one with the id absent. The invalid
  // shapes above are still answered with id null even without an id: such
  // an object is not a valid Request, so it is not a notification either
  // (the spec's section 7 example answers `"method": 1` exactly so).
  if (id === undefined) return;

  if (method === 'initialize') {
    send({ jsonrpc: '2.0', id, result: {
      protocolVersion: '2024-11-05',
      capabilities: { tools: {} },
      serverInfo: { name: 'anthropic-usage', version: '1.0.0' },
    }});
  } else if (method === 'notifications/initialized' || method === 'initialized') {
    // no response
  } else if (method === 'ping') {
    send({ jsonrpc: '2.0', id, result: {} });
  } else if (method === 'tools/list') {
    send({ jsonrpc: '2.0', id, result: { tools: TOOLS } });
  } else if (method === 'tools/call') {
    // RM-811: params, when present, is an object (JSON-RPC 2.0 4.2; named
    // params): anything else is -32602, not a "Unknown tool" result.
    if (params !== undefined && params !== null && !isObject(params)) {
      rpcError(id, -32602, 'Invalid params');
      return;
    }
    const name = params?.name;
    const rawArgs = params?.arguments;
    try {
      // S144-T-1892: a bad input is an isError result naming the field
      // (the model can correct it), checked before the key is read.
      if (rawArgs !== undefined && rawArgs !== null && !isObject(rawArgs)) {
        throw new ToolInputError('arguments must be an object');
      }
      const args = rawArgs || {};
      let text;
      if (name === 'query_usage') {
        const { startDate, endDate } = parseDates(args.start_date, args.end_date);
        text = await queryUsage(startDate, endDate);
      } else {
        text = `Unknown tool: ${name}`;
      }
      send({ jsonrpc: '2.0', id, result: { content: [{ type: 'text', text }] } });
    } catch (e) {
      toolError(id, e && typeof e.message === 'string' ? e.message : String(e));
    }
  } else {
    send({ jsonrpc: '2.0', id, error: { code: -32601, message: `Method not found: ${method}` } });
  }
}

// RM-825: the stdio loop runs only when this file is the program, so a test
// can require() it without starting a server.
if (require.main === module) {
  const rl = readline.createInterface({ input: process.stdin, terminal: false });
  rl.on('line', async (raw) => {
    // RM-811: one bad line must never end the server. A JSON `null` line
    // threw on the destructure below inside this async handler - an
    // unhandled rejection, so Node exited 1 and the MCP client lost the
    // server.
    let id = null;
    try {
      await handleLine(raw, rid => { id = rid; });
    } catch (e) {
      process.stderr.write(`usage-mcp: internal error: ${scrubLog(e && e.message)}\n`);
      if (id !== null && id !== undefined) rpcError(id, -32603, 'Internal error');
    }
  });
} else {
  module.exports = {
    scrubLog, isValidId, httpsGet, parseDates, queryUsage, summarizeError,
    DEFAULT_TIMEOUT_MS, MAX_BODY_BYTES, MAX_PAGES, MAX_RANGE_DAYS, TOOLS,
  };
}
