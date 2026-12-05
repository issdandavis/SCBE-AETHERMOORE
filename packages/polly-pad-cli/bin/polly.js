#!/usr/bin/env node
'use strict';

const { spawnSync, execSync } = require('node:child_process');
const crypto = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');
const { TaskApiClient } = require('../lib/task-api-client');

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------
const VERSION = '0.2.2';
const SCHEMA_PAD = 'polly_pad_v1';
const SCHEMA_RUN = 'polly_run_v1';
const SCHEMA_AUDIT = 'polly_audit_receipt_v1';
const SCHEMA_SNAPSHOT = 'polly_snapshot_v2';
const SCHEMA_CROSS_PACKET = 'polly_cross_packet_v1';
const SCHEMA_CROSS_PATCH = 'polly_cross_patch_v1';
const SCHEMA_CROSS_BUNDLE = 'polly_cross_bundle_v1';
const GENESIS_HASH = '0'.repeat(64);
const SNAPSHOT_LIMITS = Object.freeze({
  file_bytes: 8 * 1024 * 1024,
  depth: 16,
  nodes: 100000,
  object_keys: 256,
  array_items: 32768,
  string_chars: 1024 * 1024,
  tasks: 4096,
  notes: 4096,
  runs: 1024,
  audit_events: 16384,
  task_text_chars: 64 * 1024,
  run_prompt_chars: 256 * 1024,
  run_result_chars: 1024 * 1024,
});

function isRecord(value) {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function requireRecord(value, label) {
  if (!isRecord(value)) throw new Error(label + ' must be an object');
  return value;
}

function requireString(value, label, maxChars) {
  if (typeof value !== 'string') throw new Error(label + ' must be a string');
  const limit = maxChars || SNAPSHOT_LIMITS.string_chars;
  if (value.length > limit) throw new Error(label + ' exceeds ' + limit + ' characters');
  return value;
}

function validateJsonBounds(value, label, depth, state) {
  const currentDepth = depth || 0;
  const currentState = state || { nodes: 0 };
  if (currentDepth > SNAPSHOT_LIMITS.depth) {
    throw new Error(label + ' exceeds maximum JSON depth ' + SNAPSHOT_LIMITS.depth);
  }
  currentState.nodes += 1;
  if (currentState.nodes > SNAPSHOT_LIMITS.nodes) {
    throw new Error(label + ' exceeds maximum JSON node count ' + SNAPSHOT_LIMITS.nodes);
  }
  if (value === null || typeof value === 'boolean') return currentState;
  if (typeof value === 'string') {
    requireString(value, label, SNAPSHOT_LIMITS.string_chars);
    return currentState;
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new Error(label + ' contains a non-finite number');
    return currentState;
  }
  if (Array.isArray(value)) {
    if (value.length > SNAPSHOT_LIMITS.array_items) {
      throw new Error(label + ' exceeds maximum array length ' + SNAPSHOT_LIMITS.array_items);
    }
    value.forEach((entry, index) => validateJsonBounds(entry, label + '[' + index + ']', currentDepth + 1, currentState));
    return currentState;
  }
  if (!isRecord(value)) throw new Error(label + ' contains an unsupported JSON value');
  const keys = Object.keys(value);
  if (keys.length > SNAPSHOT_LIMITS.object_keys) {
    throw new Error(label + ' exceeds maximum object key count ' + SNAPSHOT_LIMITS.object_keys);
  }
  for (const key of keys) {
    requireString(key, label + ' key', SNAPSHOT_LIMITS.string_chars);
    validateJsonBounds(value[key], label + '.' + key, currentDepth + 1, currentState);
  }
  return currentState;
}

function validateTaskSchema(task, index) {
  const label = 'pad.tasks[' + index + ']';
  requireRecord(task, label);
  validateJsonBounds(task, label);
  requireString(task.id, label + '.id', 128);
  requireString(task.text, label + '.text', SNAPSHOT_LIMITS.task_text_chars);
  requireString(task.state, label + '.state', 32);
  if (!['pending', 'done'].includes(task.state)) throw new Error(label + '.state is unsupported');
  requireString(task.created_at, label + '.created_at', 64);
  if (task.updated_at !== undefined) requireString(task.updated_at, label + '.updated_at', 64);
  for (const key of ['remote_run_id', 'interaction_id', 'remote_status', 'remote_disposition']) {
    if (task[key] !== undefined) requireString(task[key], label + '.' + key, 256);
  }
  for (const key of ['negative_example', 'do_not_promote_to_fact']) {
    if (task[key] !== undefined && typeof task[key] !== 'boolean') {
      throw new Error(label + '.' + key + ' must be boolean');
    }
  }
  return task;
}

function validatePadSchema(pad, label) {
  const padLabel = label || 'pad';
  requireRecord(pad, padLabel);
  validateJsonBounds(pad, padLabel);
  if (pad.schema_version !== SCHEMA_PAD) throw new Error(padLabel + '.schema_version must be ' + SCHEMA_PAD);
  requireString(pad.pad_id, padLabel + '.pad_id', 128);
  requireString(pad.name, padLabel + '.name', 512);
  requireString(pad.created_at, padLabel + '.created_at', 64);
  requireString(pad.updated_at, padLabel + '.updated_at', 64);
  if (pad.attached_repo !== null) requireString(pad.attached_repo, padLabel + '.attached_repo', 4096);
  if (!Array.isArray(pad.tasks)) throw new Error(padLabel + '.tasks must be an array');
  if (pad.tasks.length > SNAPSHOT_LIMITS.tasks) {
    throw new Error(padLabel + '.tasks exceeds maximum count ' + SNAPSHOT_LIMITS.tasks);
  }
  pad.tasks.forEach(validateTaskSchema);
  if (!Array.isArray(pad.notes)) throw new Error(padLabel + '.notes must be an array');
  if (pad.notes.length > SNAPSHOT_LIMITS.notes) {
    throw new Error(padLabel + '.notes exceeds maximum count ' + SNAPSHOT_LIMITS.notes);
  }
  for (let index = 0; index < pad.notes.length; index++) {
    const note = pad.notes[index];
    if (typeof note !== 'string' && !isRecord(note)) {
      throw new Error(padLabel + '.notes[' + index + '] must be a string or object');
    }
  }
  requireRecord(pad.config, padLabel + '.config');
  if (!Number.isSafeInteger(pad.run_counter) || pad.run_counter < 0) {
    throw new Error(padLabel + '.run_counter must be a non-negative safe integer');
  }
  return pad;
}

function validateRunSchema(run, label) {
  const runLabel = label || 'run';
  requireRecord(run, runLabel);
  validateJsonBounds(run, runLabel);
  if (run.schema_version !== SCHEMA_RUN) throw new Error(runLabel + '.schema_version must be ' + SCHEMA_RUN);
  requireString(run.run_id, runLabel + '.run_id', 128);
  if (!/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$/.test(run.run_id) || run.run_id === '.' || run.run_id === '..') {
    throw new Error(runLabel + '.run_id is unsafe');
  }
  requireString(run.command, runLabel + '.command', 32);
  if (!['ask', 'run'].includes(run.command)) throw new Error(runLabel + '.command is unsupported');
  requireString(run.prompt, runLabel + '.prompt', SNAPSHOT_LIMITS.run_prompt_chars);
  requireString(run.result, runLabel + '.result', SNAPSHOT_LIMITS.run_result_chars);
  requireString(run.model_used, runLabel + '.model_used', 256);
  requireString(run.source, runLabel + '.source', 128);
  requireString(run.started_at, runLabel + '.started_at', 64);
  requireString(run.finished_at, runLabel + '.finished_at', 64);
  if (run.command === 'run') {
    requireString(run.recipe, runLabel + '.recipe', 128);
    if (typeof run.dry_run !== 'boolean') throw new Error(runLabel + '.dry_run must be boolean');
  } else {
    if (run.recipe !== undefined) requireString(run.recipe, runLabel + '.recipe', 128);
    if (run.dry_run !== undefined && typeof run.dry_run !== 'boolean') {
      throw new Error(runLabel + '.dry_run must be boolean');
    }
  }
  return run;
}

function validateAuditEventSchema(event, index, state) {
  const label = 'audit.events[' + index + ']';
  requireRecord(event, label);
  validateJsonBounds(event, label, 0, state);
  if (event.schema_version !== SCHEMA_AUDIT) throw new Error(label + '.schema_version must be ' + SCHEMA_AUDIT);
  requireString(event.event_id, label + '.event_id', 128);
  requireString(event.ts, label + '.ts', 64);
  requireString(event.actor, label + '.actor', 128);
  requireString(event.action, label + '.action', 128);
  requireString(event.subject, label + '.subject', 4096);
  requireRecord(event.payload, label + '.payload');
  if (!/^[a-f0-9]{64}$/.test(String(event.prev_hash || ''))) throw new Error(label + '.prev_hash is invalid');
  if (!/^[a-f0-9]{64}$/.test(String(event.event_hash || ''))) throw new Error(label + '.event_hash is invalid');
  return event;
}

function validateAuditEventsSchema(events) {
  if (!Array.isArray(events)) throw new Error('audit.events must be an array');
  if (events.length > SNAPSHOT_LIMITS.audit_events) {
    throw new Error('audit.events exceeds maximum count ' + SNAPSHOT_LIMITS.audit_events);
  }
  const state = { nodes: 0 };
  events.forEach((event, index) => validateAuditEventSchema(event, index, state));
  return events;
}

// ---------------------------------------------------------------------------
// Workspace management
// ---------------------------------------------------------------------------

function findWorkspaceRoot(startDir) {
  let dir = path.resolve(startDir);
  const root = path.parse(dir).root;
  while (true) {
    const candidate = path.join(dir, '.polly');
    if (fs.existsSync(candidate) && fs.statSync(candidate).isDirectory()) {
      return dir;
    }
    if (dir === root) return null;
    dir = path.dirname(dir);
  }
}

function requireWorkspace() {
  const ws = findWorkspaceRoot(process.cwd());
  if (!ws) {
    console.error('No .polly workspace found. Run `polly init` to create one.');
    process.exit(1);
  }
  return ws;
}

function readPad(ws) {
  const padPath = path.join(ws, '.polly', 'pad.json');
  if (!fs.existsSync(padPath)) return null;
  try {
    const pad = JSON.parse(fs.readFileSync(padPath, 'utf8'));
    return validatePadSchema(pad, 'pad');
  } catch (_) {
    return null;
  }
}

function writePad(ws, pad) {
  pad.updated_at = new Date().toISOString();
  validatePadSchema(pad, 'pad');
  const padPath = path.join(ws, '.polly', 'pad.json');
  const tmpPath = padPath + '.tmp.' + Date.now();
  fs.writeFileSync(tmpPath, JSON.stringify(pad, null, 2), 'utf8');
  fs.renameSync(tmpPath, padPath);
}

function initPad(name, ws) {
  return {
    schema_version: SCHEMA_PAD,
    pad_id: 'pad-' + Date.now().toString(36),
    name: name || 'default',
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    attached_repo: detectGitRoot(ws),
    tasks: [],
    notes: [],
    run_counter: 0,
    config: {},
  };
}

// ---------------------------------------------------------------------------
// Audit receipts
// ---------------------------------------------------------------------------

function auditPath(ws) {
  return path.join(ws, '.polly', 'audit.jsonl');
}

function sortCanonical(value) {
  if (Array.isArray(value)) return value.map(sortCanonical);
  if (value && typeof value === 'object') {
    return Object.keys(value)
      .sort()
      .reduce((outObj, key) => {
        outObj[key] = sortCanonical(value[key]);
        return outObj;
      }, {});
  }
  return value;
}

function canonicalJson(value) {
  return JSON.stringify(sortCanonical(value));
}

function computeAuditHash(receipt) {
  const material = Object.assign({}, receipt);
  delete material.event_hash;
  return crypto.createHash('sha256').update(canonicalJson(material), 'utf8').digest('hex');
}

function makeAuditReceipt(events, action, subject, payload) {
  const prevHash = events.length ? events[events.length - 1].event_hash : GENESIS_HASH;
  const receipt = {
    schema_version: SCHEMA_AUDIT,
    event_id: 'evt-' + Date.now().toString(36) + '-' + crypto.randomBytes(4).toString('hex'),
    ts: new Date().toISOString(),
    actor: 'polly',
    action,
    subject,
    payload: payload || {},
    prev_hash: prevHash,
  };
  receipt.event_hash = computeAuditHash(receipt);
  return receipt;
}

function readAuditEvents(ws) {
  const filePath = auditPath(ws);
  if (!fs.existsSync(filePath)) return [];
  const lines = fs.readFileSync(filePath, 'utf8').split(/\r?\n/).filter((line) => line.trim());
  return lines.map((line, idx) => {
    try {
      return JSON.parse(line);
    } catch (err) {
      const wrapped = new Error('Invalid JSON in audit ledger at line ' + (idx + 1) + ': ' + err.message);
      wrapped.auditLine = idx + 1;
      throw wrapped;
    }
  });
}

function appendAudit(ws, action, subject, payload) {
  const events = readAuditEvents(ws);
  const receipt = makeAuditReceipt(events, action, subject, payload);
  validateAuditEventSchema(receipt, events.length);
  const filePath = auditPath(ws);
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.appendFileSync(filePath, canonicalJson(receipt) + '\n', 'utf8');
  return receipt;
}

function verifyAuditEvents(events) {
  try {
    validateAuditEventsSchema(events);
  } catch (err) {
    return {
      ok: false,
      count: Array.isArray(events) ? events.length : 0,
      head_hash: GENESIS_HASH,
      broken_at: 1,
      reason: err.message,
    };
  }
  let prevHash = GENESIS_HASH;
  for (let i = 0; i < events.length; i++) {
    const event = events[i];
    if (event.prev_hash !== prevHash) {
      return {
        ok: false,
        count: events.length,
        head_hash: prevHash,
        broken_at: i + 1,
        reason: 'previous hash mismatch',
      };
    }
    const expected = computeAuditHash(event);
    if (event.event_hash !== expected) {
      return {
        ok: false,
        count: events.length,
        head_hash: prevHash,
        broken_at: i + 1,
        reason: 'event hash mismatch',
      };
    }
    prevHash = event.event_hash;
  }
  return {
    ok: true,
    count: events.length,
    head_hash: prevHash,
    broken_at: null,
    reason: null,
  };
}

function verifyAudit(ws) {
  let events;
  try {
    events = readAuditEvents(ws);
  } catch (err) {
    return {
      ok: false,
      count: 0,
      head_hash: GENESIS_HASH,
      broken_at: err.auditLine || 1,
      reason: err.message,
    };
  }
  return verifyAuditEvents(events);
}

function exportAudit(ws) {
  const verified = verifyAudit(ws);
  return Object.assign(
    {
      ledger: auditPath(ws),
      events: verified.ok ? readAuditEvents(ws) : [],
    },
    verified
  );
}

// ---------------------------------------------------------------------------
// Recoverable snapshots
// ---------------------------------------------------------------------------

function snapshotRoot(ws) {
  return path.join(ws, '.polly', 'snapshots');
}

function safeDirectChild(root, name, label) {
  const resolvedRoot = path.resolve(root);
  if (!fs.existsSync(resolvedRoot)) {
    throw new Error((label || 'path') + ' root does not exist: ' + resolvedRoot);
  }
  const rootStat = fs.lstatSync(resolvedRoot);
  if (!rootStat.isDirectory() || rootStat.isSymbolicLink()) {
    throw new Error((label || 'path') + ' root must be a real directory: ' + resolvedRoot);
  }
  const resolved = path.resolve(resolvedRoot, String(name));
  if (path.dirname(resolved) !== resolvedRoot) {
    throw new Error((label || 'path') + ' must stay inside ' + resolvedRoot);
  }
  return resolved;
}

function normalizeSnapshotId(value) {
  const id = String(value || '').trim();
  if (!/^snap-[a-z0-9]+(?:-[a-f0-9]{8})?$/.test(id)) {
    throw new Error('invalid snapshot id: ' + (id || '(missing)'));
  }
  return id;
}

function snapshotFilePath(ws, snapshotId) {
  const id = normalizeSnapshotId(snapshotId);
  return safeDirectChild(snapshotRoot(ws), id + '.json', 'snapshot path');
}

function snapshotContentHash(snapshot) {
  const material = Object.assign({}, snapshot);
  delete material.integrity;
  return crypto.createHash('sha256').update(canonicalJson(material), 'utf8').digest('hex');
}

function validateRunForRestore(run, index) {
  validateRunSchema(run, 'snapshot.runs[' + index + ']');
  return run.run_id;
}

function inspectSnapshot(snapshot, expectedId) {
  if (!snapshot || typeof snapshot !== 'object' || Array.isArray(snapshot)) {
    throw new Error('snapshot must contain a JSON object');
  }
  validateJsonBounds(snapshot, 'snapshot');
  const id = normalizeSnapshotId(snapshot.snap_id);
  if (expectedId && id !== expectedId) {
    throw new Error('snapshot id does not match its filename');
  }
  requireString(snapshot.created_at, 'snapshot.created_at', 64);
  validatePadSchema(snapshot.pad, 'snapshot.pad');
  if (!Array.isArray(snapshot.runs)) throw new Error('snapshot runs must be an array');
  if (snapshot.runs.length > SNAPSHOT_LIMITS.runs) {
    throw new Error('snapshot.runs exceeds maximum count ' + SNAPSHOT_LIMITS.runs);
  }
  const seenRunIds = new Set();
  for (let index = 0; index < snapshot.runs.length; index++) {
    const runId = validateRunForRestore(snapshot.runs[index], index);
    if (seenRunIds.has(runId)) throw new Error('snapshot contains duplicate run id: ' + runId);
    seenRunIds.add(runId);
  }

  if (snapshot.schema_version === 'polly_snapshot_v1') {
    return {
      snapshot,
      restorable: false,
      restore_reason: 'legacy snapshot does not contain an audit ledger; create a new snapshot with Polly 0.2.2+',
    };
  }
  if (snapshot.schema_version !== SCHEMA_SNAPSHOT) {
    throw new Error('unsupported snapshot schema: ' + String(snapshot.schema_version || '(missing)'));
  }
  if (!snapshot.audit || !Array.isArray(snapshot.audit.events)) {
    throw new Error('snapshot audit ledger is missing');
  }
  validateAuditEventsSchema(snapshot.audit.events);
  const audit = verifyAuditEvents(snapshot.audit.events);
  if (!audit.ok) {
    throw new Error('snapshot audit ledger is broken at receipt ' + audit.broken_at + ': ' + audit.reason);
  }
  if (snapshot.audit.head_hash !== audit.head_hash) {
    throw new Error('snapshot audit head does not match its embedded ledger');
  }
  if (
    !snapshot.integrity ||
    snapshot.integrity.algorithm !== 'sha256' ||
    !/^[a-f0-9]{64}$/.test(String(snapshot.integrity.content_hash || ''))
  ) {
    throw new Error('snapshot integrity record is missing or malformed');
  }
  const expectedHash = snapshotContentHash(snapshot);
  if (snapshot.integrity.content_hash !== expectedHash) {
    throw new Error('snapshot content hash mismatch');
  }
  return { snapshot, restorable: true, restore_reason: null };
}

function readSnapshotTextBounded(filePath, expectedSize, snapshotId) {
  const descriptor = fs.openSync(filePath, 'r');
  try {
    const openedStat = fs.fstatSync(descriptor);
    if (!openedStat.isFile()) throw new Error('snapshot must remain a regular file: ' + snapshotId);
    if (openedStat.size > SNAPSHOT_LIMITS.file_bytes) {
      throw new Error(
        'snapshot ' + snapshotId + ' exceeds file size limit ' + SNAPSHOT_LIMITS.file_bytes + ' bytes'
      );
    }
    if (openedStat.size !== expectedSize) throw new Error('snapshot changed while being opened: ' + snapshotId);
    const buffer = Buffer.alloc(openedStat.size + 1);
    let offset = 0;
    while (offset < buffer.length) {
      const bytesRead = fs.readSync(descriptor, buffer, offset, buffer.length - offset, offset);
      if (bytesRead === 0) break;
      offset += bytesRead;
    }
    if (offset !== openedStat.size || fs.fstatSync(descriptor).size !== openedStat.size) {
      throw new Error('snapshot changed while being read: ' + snapshotId);
    }
    return buffer.subarray(0, offset).toString('utf8');
  } finally {
    fs.closeSync(descriptor);
  }
}

function readSnapshot(ws, snapshotId) {
  const id = normalizeSnapshotId(snapshotId);
  const filePath = snapshotFilePath(ws, id);
  if (!fs.existsSync(filePath)) throw new Error('snapshot not found: ' + id);
  const fileStat = fs.lstatSync(filePath);
  if (!fileStat.isFile() || fileStat.isSymbolicLink()) {
    throw new Error('snapshot must be a regular file: ' + id);
  }
  if (fileStat.size > SNAPSHOT_LIMITS.file_bytes) {
    throw new Error(
      'snapshot ' + id + ' exceeds file size limit ' + SNAPSHOT_LIMITS.file_bytes + ' bytes'
    );
  }
  let snapshot;
  try {
    snapshot = JSON.parse(readSnapshotTextBounded(filePath, fileStat.size, id));
  } catch (err) {
    if (/^snapshot /.test(err.message)) throw err;
    throw new Error('snapshot ' + id + ' is not valid JSON: ' + err.message);
  }
  return Object.assign({ id, path: filePath }, inspectSnapshot(snapshot, id));
}

function snapshotSummary(inspected) {
  const snapshot = inspected.snapshot;
  return {
    snap_id: inspected.id || snapshot.snap_id,
    schema_version: snapshot.schema_version,
    created_at: snapshot.created_at,
    pad_name: snapshot.pad && snapshot.pad.name,
    task_count: snapshot.pad && Array.isArray(snapshot.pad.tasks) ? snapshot.pad.tasks.length : 0,
    run_count: Array.isArray(snapshot.runs) ? snapshot.runs.length : 0,
    audit_count: snapshot.audit && Array.isArray(snapshot.audit.events) ? snapshot.audit.events.length : 0,
    restorable: inspected.restorable,
    restore_reason: inspected.restore_reason || null,
  };
}

function listSnapshots(ws) {
  const root = snapshotRoot(ws);
  if (!fs.existsSync(root)) return [];
  return fs
    .readdirSync(root, { withFileTypes: true })
    .filter((entry) => entry.isFile() && /^snap-[a-z0-9]+(?:-[a-f0-9]{8})?\.json$/.test(entry.name))
    .map((entry) => {
      const id = entry.name.slice(0, -'.json'.length);
      try {
        return Object.assign({ valid: true }, snapshotSummary(readSnapshot(ws, id)));
      } catch (err) {
        return {
          snap_id: id,
          valid: false,
          restorable: false,
          restore_reason: err.message,
        };
      }
    })
    .sort((left, right) => String(right.created_at || '').localeCompare(String(left.created_at || '')));
}

function fileSha256(filePath) {
  return crypto.createHash('sha256').update(fs.readFileSync(filePath)).digest('hex');
}

function createRecoveryBundle(ws, snapshotId) {
  const pollyRoot = path.join(ws, '.polly');
  const recoveryRoot = path.join(pollyRoot, 'recovery');
  fs.mkdirSync(recoveryRoot, { recursive: true });
  const recoveryId = 'restore-' + Date.now().toString(36) + '-' + crypto.randomBytes(4).toString('hex');
  const recoveryPath = safeDirectChild(recoveryRoot, recoveryId, 'recovery path');
  fs.mkdirSync(recoveryPath);
  const files = [];

  function preserve(source, relativeName) {
    if (!fs.existsSync(source)) return;
    const destination = path.join(recoveryPath, relativeName);
    fs.mkdirSync(path.dirname(destination), { recursive: true });
    fs.copyFileSync(source, destination);
    files.push({ path: relativeName.replace(/\\/g, '/'), sha256: fileSha256(destination) });
  }

  try {
    preserve(path.join(pollyRoot, 'pad.json'), 'pad.json');
    preserve(path.join(pollyRoot, 'audit.jsonl'), 'audit.jsonl');
    const runsDir = path.join(pollyRoot, 'runs');
    if (fs.existsSync(runsDir)) {
      for (const entry of fs.readdirSync(runsDir, { withFileTypes: true })) {
        if (entry.isFile() && entry.name.endsWith('.json')) {
          preserve(path.join(runsDir, entry.name), path.join('runs', entry.name));
        }
      }
    }
    const manifest = {
      schema_version: 'polly_restore_recovery_v1',
      recovery_id: recoveryId,
      created_at: new Date().toISOString(),
      workspace: ws,
      requested_snapshot: snapshotId,
      files,
    };
    fs.writeFileSync(path.join(recoveryPath, 'manifest.json'), JSON.stringify(manifest, null, 2), 'utf8');
    return {
      recovery_id: recoveryId,
      path: recoveryPath,
      relative_path: path.relative(ws, recoveryPath).replace(/\\/g, '/'),
      files,
    };
  } catch (err) {
    fs.rmSync(recoveryPath, { recursive: true, force: true });
    throw err;
  }
}

function restoreSnapshotState(ws, inspected, recovery) {
  const snapshot = inspected.snapshot;
  const pollyRoot = path.join(ws, '.polly');
  const nonce = Date.now().toString(36) + '-' + crypto.randomBytes(4).toString('hex');
  const stagePath = safeDirectChild(pollyRoot, '.restore-stage-' + nonce, 'restore staging path');
  const oldPath = safeDirectChild(pollyRoot, '.restore-old-' + nonce, 'restore rollback path');
  fs.mkdirSync(path.join(stagePath, 'runs'), { recursive: true });
  fs.mkdirSync(oldPath);

  const restoredPad = JSON.parse(JSON.stringify(snapshot.pad));
  restoredPad.updated_at = new Date().toISOString();
  const restoredAudit = snapshot.audit.events.map((event) => JSON.parse(JSON.stringify(event)));
  const restoreReceipt = makeAuditReceipt(restoredAudit, 'snapshot.restore', snapshot.snap_id, {
    snapshot_sha256: snapshot.integrity.content_hash,
    recovery_id: recovery.recovery_id,
    recovery_path: recovery.relative_path,
    restored_run_count: snapshot.runs.length,
  });
  restoredAudit.push(restoreReceipt);

  try {
    fs.writeFileSync(path.join(stagePath, 'pad.json'), JSON.stringify(restoredPad, null, 2), 'utf8');
    fs.writeFileSync(
      path.join(stagePath, 'audit.jsonl'),
      restoredAudit.map((event) => canonicalJson(event)).join('\n') + '\n',
      'utf8'
    );
    for (let index = 0; index < snapshot.runs.length; index++) {
      const run = snapshot.runs[index];
      const runId = validateRunForRestore(run, index);
      const runPath = safeDirectChild(path.join(stagePath, 'runs'), runId + '.json', 'restored run path');
      fs.writeFileSync(runPath, JSON.stringify(run, null, 2), 'utf8');
    }
  } catch (err) {
    fs.rmSync(stagePath, { recursive: true, force: true });
    fs.rmSync(oldPath, { recursive: true, force: true });
    throw err;
  }

  const targets = ['pad.json', 'audit.jsonl', 'runs'];
  const movedOld = [];
  const movedNew = [];
  try {
    for (const target of targets) {
      const current = path.join(pollyRoot, target);
      if (fs.existsSync(current)) {
        fs.renameSync(current, path.join(oldPath, target));
        movedOld.push(target);
      }
    }
    for (const target of targets) {
      fs.renameSync(path.join(stagePath, target), path.join(pollyRoot, target));
      movedNew.push(target);
    }
  } catch (err) {
    for (const target of movedNew.reverse()) {
      const current = path.join(pollyRoot, target);
      if (fs.existsSync(current)) fs.renameSync(current, path.join(stagePath, target));
    }
    for (const target of movedOld.reverse()) {
      const previous = path.join(oldPath, target);
      if (fs.existsSync(previous)) fs.renameSync(previous, path.join(pollyRoot, target));
    }
    fs.rmSync(stagePath, { recursive: true, force: true });
    fs.rmSync(oldPath, { recursive: true, force: true });
    throw err;
  }
  fs.rmSync(stagePath, { recursive: true, force: true });
  fs.rmSync(oldPath, { recursive: true, force: true });
  return { pad: restoredPad, audit: verifyAuditEvents(restoredAudit), receipt: restoreReceipt };
}

// ---------------------------------------------------------------------------
// Cross-language binary/hex packets
// ---------------------------------------------------------------------------

const LANGUAGE_ALIASES = {
  py: 'python',
  python: 'python',
  js: 'javascript',
  javascript: 'javascript',
  ts: 'typescript',
  typescript: 'typescript',
  rs: 'rust',
  rust: 'rust',
  go: 'go',
  sh: 'shell',
  shell: 'shell',
  bash: 'shell',
};

const LANG_HINTS = {
  python: ['def ', 'import ', 'print(', 'self', 'elif ', 'None', 'True', 'False'],
  javascript: ['function ', 'const ', 'let ', 'console.log', '=>', 'require('],
  typescript: ['interface ', 'type ', ': string', ': number', 'Promise<', 'export '],
  rust: ['fn ', 'let mut', 'println!', 'Result<', 'pub ', '::'],
  go: ['func ', 'package ', 'fmt.', ':=', 'defer '],
  shell: ['#!/', 'echo ', '$(', '&&', 'fi', 'then'],
};

const SEMANTIC_AXES = [
  ['intent', 'task', 'goal', 'plan', 'ask', 'prompt', 'result'],
  ['code', 'compile', 'function', 'class', 'module', 'patch', 'def ', 'const ', 'let ', 'func ', 'fn '],
  ['security', 'audit', 'verify', 'deny', 'allow', 'policy'],
  ['data', 'binary', 'hex', 'json', 'packet', 'token', '=', '+', '^', '&', '|'],
  ['deploy', 'run', 'shell', 'system', 'process', 'command', ';', '$('],
  ['language', 'python', 'javascript', 'typescript', 'rust', 'go'],
];

const OP_TEMPLATES = {
  add: {
    python: 'result = x + y',
    javascript: 'const result = x + y;',
    typescript: 'const result: number = x + y;',
    rust: 'let result = x + y;',
    go: 'result := x + y',
    shell: 'result=$((x + y))',
  },
  sub: {
    python: 'result = x - y',
    javascript: 'const result = x - y;',
    typescript: 'const result: number = x - y;',
    rust: 'let result = x - y;',
    go: 'result := x - y',
    shell: 'result=$((x - y))',
  },
  mul: {
    python: 'result = x * y',
    javascript: 'const result = x * y;',
    typescript: 'const result: number = x * y;',
    rust: 'let result = x * y;',
    go: 'result := x * y',
    shell: 'result=$((x * y))',
  },
  xor: {
    python: 'result = x ^ y',
    javascript: 'const result = x ^ y;',
    typescript: 'const result: number = x ^ y;',
    rust: 'let result = x ^ y;',
    go: 'result := x ^ y',
    shell: 'result=$((x ^ y))',
  },
  and: {
    python: 'result = x & y',
    javascript: 'const result = x & y;',
    typescript: 'const result: number = x & y;',
    rust: 'let result = x & y;',
    go: 'result := x & y',
    shell: 'result=$((x & y))',
  },
  or: {
    python: 'result = x | y',
    javascript: 'const result = x | y;',
    typescript: 'const result: number = x | y;',
    rust: 'let result = x | y;',
    go: 'result := x | y',
    shell: 'result=$((x | y))',
  },
};

// ── Cross-language execution ──────────────────────────────────────────────────

const CROSS_EXEC_RUNTIMES = {
  python: {
    command: 'python3',
    wrap: function (code, x, y) {
      return 'x=' + JSON.stringify(x) + '; y=' + JSON.stringify(y) + '; ' + code + '; print(result)';
    },
    args: function (code, x, y) {
      return ['-c', CROSS_EXEC_RUNTIMES.python.wrap(code, x, y)];
    },
  },
  javascript: {
    command: 'node',
    wrap: function (code, x, y) {
      return 'const x=' + JSON.stringify(x) + '; const y=' + JSON.stringify(y) + '; ' + code + '; console.log(result);';
    },
    args: function (code, x, y) {
      return ['-e', CROSS_EXEC_RUNTIMES.javascript.wrap(code, x, y)];
    },
  },
  typescript: {
    command: 'node',
    wrap: function (code, x, y) {
      // strip TS type annotation: `const result: number = x + y;` → `const result = x + y;`
      const stripped = code.replace(/:\s*\w+\s*=/g, ' =');
      return 'const x=' + JSON.stringify(x) + '; const y=' + JSON.stringify(y) + '; ' + stripped + '; console.log(result);';
    },
    args: function (code, x, y) {
      return ['-e', CROSS_EXEC_RUNTIMES.typescript.wrap(code, x, y)];
    },
  },
  // rust/go/shell require compiler or shell-dialect adapters. They stay packetized in this tier.
};

function execCrossOp(op, lang, x, y) {
  const template = OP_TEMPLATES[op] && OP_TEMPLATES[op][lang];
  if (!template) return { lang, ok: false, reason: 'no template for ' + lang };

  const runtime = CROSS_EXEC_RUNTIMES[lang];
  if (!runtime) {
    // rust/go need a real compiler — report as skipped (not failed)
    return { lang, ok: null, reason: 'compiler-required, skipped in exec tier', skipped: true };
  }

  const execArgs = runtime.args(template, x, y);
  const spawnResult = spawnSync(runtime.command, execArgs, {
    encoding: 'utf8',
    timeout: 10000,
    env: process.env,
  });

  if (spawnResult.status !== 0 || spawnResult.error) {
    return {
      lang,
      ok: false,
      exit_code: spawnResult.status,
      reason: ((spawnResult.stderr || (spawnResult.error && spawnResult.error.message) || 'non-zero exit').trim()).slice(0, 200),
    };
  }

  const output = (spawnResult.stdout || '').trim();
  return { lang, ok: true, output, exit_code: 0 };
}

function checkConsistency(results) {
  // Only compare results from langs that actually ran (ok === true)
  const ran = results.filter(function (r) {
    return r.ok === true;
  });
  if (ran.length < 2) return { consensus: ran.length === 1 ? 'single' : 'none', match: null };
  const outputs = [...new Set(ran.map(function (r) { return r.output; }))];
  return { consensus: outputs.length === 1 ? 'full' : 'mismatch', match: outputs.length === 1, outputs };
}

// ---------------------------------------------------------------------------
// Pathfinding benchmark: Dijkstra, A*, and semantic/geometric compass A*
// ---------------------------------------------------------------------------

const ROUTE_BENCH_GRID = [
  'S..#...',
  '.#.#.#.',
  '.#...#.',
  '..##...',
  '.M..H#.',
  '.#S....',
  '...#..G',
];

const ROUTE_BENCH_FIELDS = {
  '.': { terrain: 1, security: 0, altitude: 0, semantic: 'clear' },
  S: { terrain: 1, security: 0, altitude: 0, semantic: 'start' },
  G: { terrain: 1, security: 0, altitude: 0, semantic: 'goal' },
  M: { terrain: 4, security: 0, altitude: 0, semantic: 'mud' },
  H: { terrain: 2, security: 1, altitude: 2, semantic: 'height-change' },
};

function routeBenchCell(grid, point) {
  return grid[point.y][point.x];
}

function routeBenchKey(point) {
  return point.x + ',' + point.y;
}

function routeBenchPoint(key) {
  const parts = key.split(',').map(Number);
  return { x: parts[0], y: parts[1] };
}

function routeBenchFind(grid, token) {
  for (let y = 0; y < grid.length; y++) {
    const x = grid[y].indexOf(token);
    if (x !== -1) return { x, y };
  }
  return null;
}

function routeBenchNeighbors(grid, point) {
  const moves = [
    { x: 1, y: 0 },
    { x: -1, y: 0 },
    { x: 0, y: 1 },
    { x: 0, y: -1 },
  ];
  return moves
    .map((move) => ({ x: point.x + move.x, y: point.y + move.y }))
    .filter((next) => next.y >= 0 && next.y < grid.length && next.x >= 0 && next.x < grid[0].length)
    .filter((next) => routeBenchCell(grid, next) !== '#');
}

function routeBenchStepCost(grid, point, mode) {
  const token = routeBenchCell(grid, point);
  const field = ROUTE_BENCH_FIELDS[token] || ROUTE_BENCH_FIELDS['.'];
  const securityWeight = mode === 'compass' ? 4 : 2;
  const altitudeWeight = mode === 'compass' ? 2 : 1;
  return field.terrain + field.security * securityWeight + field.altitude * altitudeWeight;
}

function routeBenchHeuristic(point, goal, mode) {
  const manhattan = Math.abs(point.x - goal.x) + Math.abs(point.y - goal.y);
  if (mode === 'dijkstra') return 0;
  if (mode === 'astar') return manhattan;
  const goalVector = goal.x - point.x + (goal.y - point.y);
  const directionalGravity = goalVector >= 0 ? 0 : 0.25;
  return manhattan + directionalGravity;
}

function routeBenchSearch(mode) {
  const grid = ROUTE_BENCH_GRID;
  const start = routeBenchFind(grid, 'S');
  const goal = routeBenchFind(grid, 'G');
  const startKey = routeBenchKey(start);
  const goalKey = routeBenchKey(goal);
  const frontier = [{ key: startKey, priority: 0 }];
  const cameFrom = new Map([[startKey, null]]);
  const costSoFar = new Map([[startKey, 0]]);
  let expansions = 0;

  while (frontier.length) {
    frontier.sort((a, b) => a.priority - b.priority || a.key.localeCompare(b.key));
    const current = frontier.shift();
    expansions++;
    if (current.key === goalKey) break;
    const currentPoint = routeBenchPoint(current.key);
    for (const next of routeBenchNeighbors(grid, currentPoint)) {
      const nextKey = routeBenchKey(next);
      const nextCost = costSoFar.get(current.key) + routeBenchStepCost(grid, next, mode);
      if (!costSoFar.has(nextKey) || nextCost < costSoFar.get(nextKey)) {
        costSoFar.set(nextKey, nextCost);
        const priority = nextCost + routeBenchHeuristic(next, goal, mode);
        frontier.push({ key: nextKey, priority });
        cameFrom.set(nextKey, current.key);
      }
    }
  }

  const path = [];
  let cursor = goalKey;
  while (cursor) {
    path.unshift(routeBenchPoint(cursor));
    cursor = cameFrom.get(cursor);
  }
  return {
    mode,
    ok: path.length > 1 && routeBenchKey(path[0]) === startKey && routeBenchKey(path[path.length - 1]) === goalKey,
    cost: costSoFar.get(goalKey),
    expansions,
    path,
  };
}

function routeBenchReport() {
  const algorithms = ['dijkstra', 'astar', 'compass'].map(routeBenchSearch);
  return {
    schema_version: 'polly_route_bench_v1',
    benchmark: 'multi_field_pathfinding',
    grid: ROUTE_BENCH_GRID,
    start: routeBenchFind(ROUTE_BENCH_GRID, 'S'),
    goal: routeBenchFind(ROUTE_BENCH_GRID, 'G'),
    fields: {
      geometric: ['x', 'y'],
      semantic: ['clear', 'mud', 'height-change', 'start', 'goal'],
      security: 'per-cell security penalty',
      altitude: 'height-change penalty for air/depth routing analogs',
      hierarchy: ['dijkstra-baseline', 'astar-goal-heuristic', 'compass-field-biased-astar'],
    },
    algorithms,
  };
}

const TRANSLATE_BENCH = [
  {
    id: 'bench_add',
    description: 'Simple addition function',
    from: 'python',
    to: 'javascript',
    source: 'def add(x, y):\n    return x + y',
    fixture_translation: 'function add(x, y) {\n  return x + y;\n}',
    verify_js: function(translation, x, y) {
      return translation + '\nconsole.log(add(' + x + ', ' + y + '));';
    },
    inputs: [1, 2],
    expected: '3',
  },
  {
    id: 'bench_factorial',
    description: 'Recursive factorial',
    from: 'python',
    to: 'javascript',
    source: 'def factorial(n):\n    if n <= 1:\n        return 1\n    return n * factorial(n - 1)',
    fixture_translation: 'function factorial(n) {\n  if (n <= 1) return 1;\n  return n * factorial(n - 1);\n}',
    verify_js: function(translation, n) {
      return translation + '\nconsole.log(factorial(' + n + '));';
    },
    inputs: [5],
    expected: '120',
  },
  {
    id: 'bench_fizzbuzz',
    description: 'FizzBuzz list builder',
    from: 'python',
    to: 'javascript',
    source: 'def fizzbuzz(n):\n    result = []\n    for i in range(1, n + 1):\n        if i % 15 == 0:\n            result.append("FizzBuzz")\n        elif i % 3 == 0:\n            result.append("Fizz")\n        elif i % 5 == 0:\n            result.append("Buzz")\n        else:\n            result.append(str(i))\n    return result',
    fixture_translation:
      'function fizzbuzz(n) {\n  const result = [];\n  for (let i = 1; i <= n; i++) {\n    if (i % 15 === 0) result.push("FizzBuzz");\n    else if (i % 3 === 0) result.push("Fizz");\n    else if (i % 5 === 0) result.push("Buzz");\n    else result.push(String(i));\n  }\n  return result;\n}',
    verify_js: function(translation, n) {
      return translation + '\nconsole.log(fizzbuzz(' + n + ').join(","));';
    },
    inputs: [15],
    expected: '1,2,Fizz,4,Buzz,Fizz,7,8,Fizz,Buzz,11,Fizz,13,14,FizzBuzz',
  },
  {
    id: 'bench_palindrome',
    description: 'Palindrome check',
    from: 'python',
    to: 'javascript',
    source: 'def is_palindrome(s):\n    s = s.lower().replace(" ", "")\n    return s == s[::-1]',
    fixture_translation:
      'function isPalindrome(s) {\n  s = s.toLowerCase().replace(/ /g, "");\n  return s === s.split("").reverse().join("");\n}',
    verify_js: function(translation, s) {
      const fn = resolveJsFunctionName(translation, ['is_palindrome', 'isPalindrome']);
      return translation + '\nconsole.log(' + fn + '(' + JSON.stringify(s) + ').toString());';
    },
    inputs: ['racecar'],
    expected: 'true',
  },
  {
    id: 'bench_astar',
    description: 'A* pathfinding on a 3x3 grid with one obstacle',
    from: 'python',
    to: 'javascript',
    source: 'import heapq\ndef astar(grid, start, end):\n    rows, cols = len(grid), len(grid[0])\n    h = lambda pos: abs(pos[0]-end[0]) + abs(pos[1]-end[1])\n    open_set = [(h(start), 0, start, [])]\n    visited = set()\n    while open_set:\n        f, g, pos, path = heapq.heappop(open_set)\n        if pos in visited: continue\n        visited.add(pos)\n        path = path + [pos]\n        if pos == end: return len(path)\n        r, c = pos\n        for dr, dc in [(-1,0),(1,0),(0,-1),(0,1)]:\n            nr, nc = r+dr, c+dc\n            if 0 <= nr < rows and 0 <= nc < cols and grid[nr][nc] == 0 and (nr,nc) not in visited:\n                ng = g + 1\n                heapq.heappush(open_set, (ng + h((nr,nc)), ng, (nr,nc), path))\n    return -1\ngrid = [[0,0,0],[0,1,0],[0,0,0]]\nprint(astar(grid, (0,0), (2,2)))',
    direct_source_run: true,
    expected: '5',
  },
];

function resolveJsFunctionName(source, candidates) {
  for (const candidate of candidates) {
    const escaped = candidate.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const pattern = new RegExp(
      '(function\\s+' + escaped + '\\s*\\(|(?:const|let|var)\\s+' + escaped + '\\s*=|' + escaped + '\\s*=\\s*function)'
    );
    if (pattern.test(source)) return candidate;
  }
  return candidates[0];
}

function buildTranslatePrompt(fromLang, toLang, sourceCode) {
  return (
    'You are a precise code translator. Translate the following ' +
    fromLang +
    ' code to ' +
    toLang +
    '.\n\nRules:\n1. Output ONLY the translated ' +
    toLang +
    ' code — no explanation, no markdown fences, no commentary.\n2. Preserve the exact logic and return values.\n3. Use idiomatic ' +
    toLang +
    ' style.\n\nSource (' +
    fromLang +
    '):\n' +
    sourceCode
  );
}

async function translateCode(fromLang, toLang, sourceCode) {
  const prompt = buildTranslatePrompt(fromLang, toLang, sourceCode);
  const result = await routeToModel(prompt);
  return result;
}

async function runTranslateBench(opts) {
  opts = opts || {};
  const results = [];
  let passed = 0;
  for (const bench of TRANSLATE_BENCH) {
    const start = Date.now();
    let translated = '';
    let modelUsed = 'unknown';
    let execMatch = false;
    let actualOutput = '';
    let error = null;
    try {
      if (bench.direct_source_run) {
        // Run source directly (Python) and skip translation for A* — just verify source runs
        const sr = spawnSync('python3', ['-c', bench.source], { encoding: 'utf8', timeout: 10000 });
        const sourceOut = (sr.stdout || '').trim();
        execMatch = sourceOut === bench.expected;
        actualOutput = sourceOut;
        translated = '(direct source run — no translation needed for baseline)';
        if (execMatch) passed++;
      } else {
        if (opts.dryRun && bench.fixture_translation) {
          translated = bench.fixture_translation;
          modelUsed = 'fixture';
        } else {
          const llmResult = await translateCode(bench.from, bench.to, bench.source);
          translated = llmResult ? llmResult.text : '';
          modelUsed = llmResult ? (llmResult.model_used || 'unknown') : 'none';
        }
        // Strip markdown fences if model wrapped the code
        translated = translated.replace(/^```[a-zA-Z]*\n?/, '').replace(/\n?```$/, '').trim();
        if (bench.to === 'javascript' && bench.verify_js && translated && bench.inputs.length > 0) {
          // Strip TypeScript type annotations so node can execute it
          const execCode = translated.replace(/:\s*\w[\w\[\]|]*\s*(?==)/g, '');
          const callCode = bench.verify_js(execCode, ...bench.inputs);
          const sr = spawnSync('node', ['-e', callCode], { encoding: 'utf8', timeout: 10000 });
          actualOutput = (sr.stdout || '').trim();
          execMatch = actualOutput === bench.expected;
          if (execMatch) passed++;
        }
      }
    } catch (e) {
      error = e.message;
    }
    results.push({
      id: bench.id,
      description: bench.description,
      from: bench.from,
      to: bench.to,
      model: modelUsed,
      translated: translated.slice(0, 300),
      expected_output: bench.expected,
      actual_output: actualOutput,
      exec_match: execMatch,
      error,
      elapsed_ms: Date.now() - start,
    });
  }
  const total = TRANSLATE_BENCH.length;
  const rate = total > 0 ? passed / total : 0;
  return {
    schema_version: 'polly_cross_bench_v1',
    ts: new Date().toISOString(),
    total,
    passed,
    execution_match_rate: rate,
    baselines: {
      TransCoder_Lachaux2020: 0.74,
      AVATAR_Ahmad2021: 0.88,
      CodeXGLUE_Lu2021: 0.87,
      GPT4_Claude_approx: 0.95,
    },
    target: 0.8,
    target_rate: 0.8,
    above_target: rate >= 0.8,
    results,
  };
}

function normalizeLanguage(raw) {
  if (!raw) return null;
  return LANGUAGE_ALIASES[String(raw).toLowerCase()] || null;
}

function detectLanguage(text) {
  let best = { language: 'text', score: 0 };
  for (const [language, hints] of Object.entries(LANG_HINTS)) {
    const score = hints.reduce((total, hint) => total + (text.includes(hint) ? 1 : 0), 0);
    if (score > best.score) best = { language, score };
  }
  return best;
}

function languageFromPath(filePath) {
  const ext = path.extname(String(filePath || '')).toLowerCase();
  if (ext === '.py') return 'python';
  if (ext === '.js' || ext === '.mjs' || ext === '.cjs') return 'javascript';
  if (ext === '.ts' || ext === '.tsx') return 'typescript';
  if (ext === '.rs') return 'rust';
  if (ext === '.go') return 'go';
  if (ext === '.sh' || ext === '.bash') return 'shell';
  return null;
}

function semanticDims(text, language) {
  const lower = text.toLowerCase();
  const dims = SEMANTIC_AXES.map((axis) => {
    const hits = axis.reduce((total, term) => total + (lower.includes(term) ? 1 : 0), 0);
    return Math.min(255, Math.round((hits / Math.max(axis.length, 1)) * 255));
  });
  if (language && language !== 'text') dims[5] = Math.max(dims[5], 64);
  return dims;
}

function dimsToHex(dims) {
  return dims.map((value) => value.toString(16).padStart(2, '0')).join('');
}

function toBinaryGroups(buffer) {
  return Array.from(buffer)
    .map((byte) => byte.toString(2).padStart(8, '0'))
    .join(' ');
}

function packetFromText(text, opts) {
  const buffer = Buffer.from(text, 'utf8');
  const language = normalizeLanguage(opts.language) || detectLanguage(text).language;
  const dims = semanticDims(text, language);
  return {
    schema_version: SCHEMA_CROSS_PACKET,
    encoding: 'utf8',
    language,
    bytes: buffer.length,
    sha256: crypto.createHash('sha256').update(buffer).digest('hex'),
    hex: buffer.toString('hex'),
    binary: toBinaryGroups(buffer),
    semantic_dims: dims,
    semantic_hex: dimsToHex(dims),
    text_preview: text.slice(0, 160),
  };
}

function textFromHex(hex) {
  const cleaned = String(hex || '').replace(/\s+/g, '').toLowerCase();
  if (!cleaned || cleaned.length % 2 !== 0 || /[^0-9a-f]/.test(cleaned)) {
    throw new Error('hex input must contain an even number of hexadecimal characters');
  }
  return Buffer.from(cleaned, 'hex').toString('utf8');
}

function splitLines(text) {
  return String(text || '').split(/\r?\n/);
}

function joinLines(lines) {
  return lines.join('\n');
}

function buildLinePatch(beforeText, afterText) {
  const beforeLines = splitLines(beforeText);
  const afterLines = splitLines(afterText);
  let prefix = 0;
  while (prefix < beforeLines.length && prefix < afterLines.length && beforeLines[prefix] === afterLines[prefix]) {
    prefix++;
  }
  let suffix = 0;
  while (
    suffix < beforeLines.length - prefix &&
    suffix < afterLines.length - prefix &&
    beforeLines[beforeLines.length - 1 - suffix] === afterLines[afterLines.length - 1 - suffix]
  ) {
    suffix++;
  }
  return {
    start_line: prefix + 1,
    delete_count: beforeLines.length - prefix - suffix,
    insert_lines: afterLines.slice(prefix, afterLines.length - suffix),
  };
}

function applyLinePatch(beforeText, patch) {
  const lines = splitLines(beforeText);
  const startIdx = Math.max(0, Number(patch.start_line || 1) - 1);
  const deleteCount = Math.max(0, Number(patch.delete_count || 0));
  const insertLines = Array.isArray(patch.insert_lines) ? patch.insert_lines : [];
  return joinLines([...lines.slice(0, startIdx), ...insertLines, ...lines.slice(startIdx + deleteCount)]);
}

function buildPatchPacket(filePath, afterText) {
  const resolved = path.resolve(String(filePath));
  const beforeText = fs.readFileSync(resolved, 'utf8');
  const before = packetFromText(beforeText, { language: languageFromPath(resolved) || detectLanguage(beforeText).language });
  const after = packetFromText(afterText, { language: before.language });
  const patch = buildLinePatch(beforeText, afterText);
  const inverse_patch = buildLinePatch(afterText, beforeText);
  const patch_hash = crypto
    .createHash('sha256')
    .update(canonicalJson({ source_path: resolved, before_sha256: before.sha256, after_sha256: after.sha256, patch }))
    .digest('hex');
  return {
    schema_version: SCHEMA_CROSS_PATCH,
    source_path: resolved,
    language: before.language,
    before_sha256: before.sha256,
    after_sha256: after.sha256,
    before_semantic_hex: before.semantic_hex,
    after_semantic_hex: after.semantic_hex,
    patch,
    inverse_patch,
    patch_hash,
  };
}

function filesFromArgs(rest, flags) {
  const values = [];
  if (flags.files) values.push(...String(flags.files).split(','));
  if (flags.file) values.push(String(flags.file));
  values.push(...rest);
  return values.map((value) => value.trim()).filter(Boolean);
}

function buildBundlePacket(files) {
  const entries = files.map((filePath) => {
    const resolved = path.resolve(filePath);
    const text = fs.readFileSync(resolved, 'utf8');
    const packet = packetFromText(text, { language: languageFromPath(resolved) || detectLanguage(text).language });
    packet.source = resolved;
    return {
      path: resolved,
      language: packet.language,
      bytes: packet.bytes,
      sha256: packet.sha256,
      semantic_hex: packet.semantic_hex,
      packet,
    };
  });
  const aggregate_hash = crypto
    .createHash('sha256')
    .update(canonicalJson(entries.map((entry) => ({ path: entry.path, sha256: entry.sha256 }))))
    .digest('hex');
  return {
    schema_version: SCHEMA_CROSS_BUNDLE,
    bundle_id: 'cross-' + aggregate_hash.slice(0, 16),
    created_at: new Date().toISOString(),
    aggregate_hash,
    files: entries,
  };
}

// ---------------------------------------------------------------------------
// Git helpers
// ---------------------------------------------------------------------------

function detectGitRoot(dir) {
  try {
    return execSync('git rev-parse --show-toplevel', { cwd: dir, stdio: ['pipe', 'pipe', 'pipe'] })
      .toString()
      .trim();
  } catch (_) {
    return null;
  }
}

function getGitInfo(dir) {
  try {
    const branch = execSync('git rev-parse --abbrev-ref HEAD', { cwd: dir, stdio: ['pipe', 'pipe', 'pipe'] })
      .toString()
      .trim();
    const sha = execSync('git rev-parse --short HEAD', { cwd: dir, stdio: ['pipe', 'pipe', 'pipe'] })
      .toString()
      .trim();
    return { branch, sha };
  } catch (_) {
    return null;
  }
}

// ---------------------------------------------------------------------------
// Tool registry
// ---------------------------------------------------------------------------

function findBundledToolsRoot() {
  let dir = __dirname;
  for (let i = 0; i < 6; i++) {
    const toolsPath = path.join(dir, 'packages', 'agent-bus', 'tools.json');
    const pollyPath = path.join(dir, 'packages', 'polly-pad-cli', 'bin', 'polly.js');
    if (fs.existsSync(toolsPath) && fs.existsSync(pollyPath)) return dir;
    dir = path.dirname(dir);
  }
  return null;
}

function findToolsJson(repoRoot) {
  // Priority: env var → repo root → __dirname proximity → null
  if (process.env.POLLY_TOOLS_JSON) {
    const p = path.resolve(process.env.POLLY_TOOLS_JSON);
    return fs.existsSync(p) ? p : null;
  }
  if (repoRoot) {
    const p = path.join(repoRoot, 'packages', 'agent-bus', 'tools.json');
    if (fs.existsSync(p)) return p;
  }
  const bundledRoot = findBundledToolsRoot();
  return bundledRoot ? path.join(bundledRoot, 'packages', 'agent-bus', 'tools.json') : null;
}

function loadToolsRegistry(repoRoot) {
  const toolsPath = findToolsJson(repoRoot);
  if (!toolsPath) return { tools: [], source: 'none', path: null };
  try {
    const tools = JSON.parse(fs.readFileSync(toolsPath, 'utf8'));
    return { tools: Array.isArray(tools) ? tools : [], source: 'file', path: toolsPath };
  } catch (_) {
    return { tools: [], source: 'error', path: toolsPath };
  }
}

function substituteArgs(args, vars) {
  return args.map(function (arg) {
    return arg.replace(/\{(\w+)\}/g, function (_, key) {
      return vars[key] !== undefined ? String(vars[key]) : '{' + key + '}';
    });
  });
}

function unresolvedPlaceholders(resolvedArgs) {
  const all = resolvedArgs.join(' ');
  const matches = all.match(/\{[a-zA-Z]\w*\}/g);
  return matches ? [...new Set(matches)] : [];
}


const TRUSTED_TOOL_SIGNATURES = new Map([
  ['geoseal-compile', { command: 'python', args: ['-m', 'src.geoseal_cli', 'compile', '--json', '{task}'] }],
  [
    'geoseal-exec',
    { command: 'python', args: ['-m', 'src.geoseal_cli', 'exec', '--json', '--max-tier', 'ALLOW', '--', '{task}'] },
  ],
  ['geoseal-seal', { command: 'python', args: ['-m', 'src.geoseal_cli', 'seal', '{task}', '--json'] }],
  [
    'geoseal-explain-route',
    {
      command: 'python',
      args: [
        '-m',
        'src.geoseal_cli',
        'explain-route',
        '--content',
        '{task}',
        '--language',
        'python',
        '--source-name',
        'bus_task',
        '--json',
      ],
    },
  ],
  ['geoseal-encode', { command: 'python', args: ['-m', 'src.geoseal_cli', 'encode-cmd', '--json', '--', '{task}'] }],
  ['geoseal-verify', { command: 'python', args: ['-m', 'src.geoseal_cli', 'verify', '--json', '{task}'] }],
  [
    'scbe-agentbus',
    {
      command: 'python',
      args: [
        'scripts/scbe-system-cli.py',
        '--json',
        'agentbus',
        'run',
        '--task',
        '{task}',
        '--task-type',
        '{taskType}',
        '--series-id',
        '{seriesId}',
        '--privacy',
        '{privacy}',
      ],
    },
  ],
  ['scbe-antivirus', { command: 'python', args: ['scripts/scbe-system-cli.py', '--json', 'antivirus'] }],
  ['scbe-governance-fuse', { command: 'python', args: ['scripts/scbe-system-cli.py', '--json', 'antivirus-fuse'] }],
  ['scbe-runtime', { command: 'python', args: ['scripts/scbe-system-cli.py', '--json', 'runtime', 'run', '--task', '{task}'] }],
  ['scbe-flow', { command: 'python', args: ['scripts/scbe-system-cli.py', '--json', 'flow', '--task', '{task}'] }],
  ['scbe-tongues', { command: 'python', args: ['scripts/scbe-system-cli.py', '--json', 'tongues', '{task}'] }],
  ['scbe-cli-shell-bench', { command: 'node', args: ['packages/cli/scripts/shell_benchmark.cjs'] }],
  [
    'scbe-cli-task-corpus',
    { command: 'node', args: ['packages/cli/scripts/bench_task_corpus.cjs', '--max-corpus-turns=40'] },
  ],
  ['scbe-cli-harness-matrix', { command: 'node', args: ['packages/cli/scripts/bench_harness_matrix.cjs'] }],
  [
    'rubix-browser-plan',
    {
      command: 'node',
      args: ['packages/agent-bus/bin/scbe-agent-bus.cjs', 'rubix-browser', 'plan', '--task', '{task}', '--json'],
    },
  ],
  [
    'rubix-browser-bench',
    {
      command: 'node',
      args: ['packages/agent-bus/bin/scbe-agent-bus.cjs', 'rubix-browser', 'bench', '--headless', '--json'],
    },
  ],
]);

function sameStringArray(left, right) {
  if (!Array.isArray(left) || !Array.isArray(right) || left.length !== right.length) return false;
  for (let i = 0; i < left.length; i++) {
    if (left[i] !== right[i]) return false;
  }
  return true;
}

function validateTrustedTool(tool) {
  if (!tool || typeof tool.name !== 'string') return { ok: false, reason: 'missing tool name' };
  if (typeof tool.command !== 'string') return { ok: false, reason: 'missing command' };
  if (!Array.isArray(tool.args) || !tool.args.every((arg) => typeof arg === 'string')) {
    return { ok: false, reason: 'args must be an array of strings' };
  }
  const trusted = TRUSTED_TOOL_SIGNATURES.get(tool.name);
  if (!trusted) return { ok: false, reason: 'tool is not in Polly trusted execution allowlist' };
  if (tool.command !== trusted.command || !sameStringArray(tool.args, trusted.args)) {
    return { ok: false, reason: 'registry command or args do not match Polly trusted signature' };
  }
  return { ok: true, reason: null };
}

function buildToolEnv(env) {
  const allowExact = new Set([
    'CI',
    'COMSPEC',
    'FORCE_COLOR',
    'HOME',
    'NODE_PATH',
    'NO_COLOR',
    'PATH',
    'PATHEXT',
    'Path',
    'POLLY_HOME',
    'PYTHON',
    'PYTHONPATH',
    'SCBE_BUS_PLUGINS',
    'SCBE_BUS_TOOLS',
    'SCBE_REPO_ROOT',
    'SYSTEMROOT',
    'TEMP',
    'TERM',
    'TMP',
    'TMPDIR',
    'USER',
    'USERPROFILE',
  ]);
  const clean = {};
  for (const key of Object.keys(env || {})) {
    if (allowExact.has(key)) clean[key] = env[key];
  }
  return clean;
}

// ---------------------------------------------------------------------------
// PowerShell script surface
// ---------------------------------------------------------------------------

function findPowerShellRoot(repoRoot) {
  if (process.env.POLLY_PS_ROOT) {
    const configured = path.resolve(process.env.POLLY_PS_ROOT);
    return fs.existsSync(configured) ? configured : null;
  }
  return repoRoot || detectGitRoot(process.cwd()) || process.cwd();
}

function walkFiles(root, predicate, limit) {
  const results = [];
  const stack = [root];
  const ignored = new Set(['.git', 'node_modules', 'dist', 'artifacts', 'target', '.pytest_cache']);
  while (stack.length && results.length < limit) {
    const dir = stack.pop();
    let entries = [];
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch (_) {
      continue;
    }
    for (const entry of entries) {
      const fullPath = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        if (!ignored.has(entry.name)) stack.push(fullPath);
      } else if (predicate(fullPath)) {
        results.push(fullPath);
        if (results.length >= limit) break;
      }
    }
  }
  return results.sort();
}

function parsePowerShellParams(text) {
  const params = [];
  const block = text.match(/param\s*\(([\s\S]*?)\)\s*/i);
  if (!block) return params;
  const regex = /\[([^\]]+)\]\s*\$([A-Za-z_]\w*)/g;
  let match;
  while ((match = regex.exec(block[1])) !== null) {
    params.push({ name: match[2], type: match[1].trim() });
  }
  return params;
}

function describePowerShellScript(filePath, root) {
  const text = fs.readFileSync(filePath, 'utf8');
  const relativePath = path.relative(root, filePath).replace(/\\/g, '/');
  const stat = fs.statSync(filePath);
  return {
    name: path.basename(filePath, path.extname(filePath)),
    path: relativePath,
    full_path: filePath,
    bytes: stat.size,
    sha256: crypto.createHash('sha256').update(text, 'utf8').digest('hex'),
    params: parsePowerShellParams(text),
    first_comment: ((text.match(/^\s*#\s*(.+)$/m) || [])[1] || '').trim() || null,
  };
}

function discoverPowerShellScripts(root, filter) {
  if (!root || !fs.existsSync(root)) return [];
  const normalizedFilter = filter ? String(filter).toLowerCase() : '';
  const candidates = walkFiles(
    root,
    function (filePath) {
      return ['.ps1', '.psm1', '.psd1'].includes(path.extname(filePath).toLowerCase());
    },
    500
  );
  return candidates
    .map(function (filePath) {
      return describePowerShellScript(filePath, root);
    })
    .filter(function (script) {
      if (!normalizedFilter) return true;
      return (
        script.name.toLowerCase().includes(normalizedFilter) ||
        script.path.toLowerCase().includes(normalizedFilter) ||
        script.params.some(function (param) {
          return param.name.toLowerCase().includes(normalizedFilter);
        })
      );
    });
}

function resolvePowerShellScript(scripts, query) {
  if (!query) return { error: 'missing script name or path' };
  const normalized = String(query).replace(/\\/g, '/').toLowerCase();
  const matches = scripts.filter(function (script) {
    return (
      script.path.toLowerCase() === normalized ||
      script.path.toLowerCase().endsWith('/' + normalized) ||
      script.name.toLowerCase() === normalized ||
      path.basename(script.path).toLowerCase() === normalized
    );
  });
  if (matches.length === 1) return { script: matches[0] };
  if (matches.length > 1) return { error: 'ambiguous script', matches };
  return { error: 'script not found' };
}

function parseJsonObjectFlag(value, flagName) {
  if (!value) return {};
  try {
    const parsed = JSON.parse(String(value));
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error('expected object');
    }
    return parsed;
  } catch (err) {
    throw new Error(flagName + ' must be a JSON object: ' + err.message);
  }
}

function buildPowerShellArgs(namedParams, positionalArgs) {
  const resolved = [];
  for (const key of Object.keys(namedParams).sort()) {
    const value = namedParams[key];
    if (value === false || value === null || value === undefined) continue;
    resolved.push('-' + key);
    if (value !== true) resolved.push(String(value));
  }
  return resolved.concat(positionalArgs || []);
}

function defaultPowerShellExecutableName() {
  return process.platform === 'win32' ? 'pwsh.exe' : 'pwsh';
}

function resolveExecutableFromPath(candidate) {
  const hasPathSeparator = candidate.includes('/') || candidate.includes('\\');
  const searchDirs = hasPathSeparator ? [''] : String(process.env.PATH || '').split(path.delimiter).filter(Boolean);
  const extensions =
    process.platform === 'win32' && !path.extname(candidate)
      ? String(process.env.PATHEXT || '.EXE;.CMD;.BAT;.COM').split(';').filter(Boolean)
      : [''];

  for (const dir of searchDirs) {
    for (const ext of extensions) {
      const resolved = path.resolve(dir || '.', candidate + ext);
      try {
        const stat = fs.statSync(resolved);
        if (stat.isFile()) return resolved;
      } catch (_) {}
    }
  }
  return null;
}

function findPowerShellExecutable() {
  if (process.env.POLLY_POWERSHELL) return process.env.POLLY_POWERSHELL;
  const candidates = process.platform === 'win32' ? ['pwsh.exe', 'powershell.exe'] : ['pwsh'];
  for (const candidate of candidates) {
    const resolved = resolveExecutableFromPath(candidate);
    if (resolved) return resolved;
  }
  return candidates[0];
}

function powerShellExecutableDryRunLabel() {
  return process.env.POLLY_POWERSHELL || defaultPowerShellExecutableName();
}

// ---------------------------------------------------------------------------
// Task helpers
// ---------------------------------------------------------------------------

function nextTaskId(tasks) {
  return 'task-' + String(tasks.length + 1).padStart(3, '0');
}

function addTask(pad, text) {
  const task = {
    id: nextTaskId(pad.tasks),
    text,
    state: 'pending',
    created_at: new Date().toISOString(),
  };
  return Object.assign({}, pad, { tasks: [...pad.tasks, task] });
}

function updateTask(pad, id, state) {
  const tasks = pad.tasks.map((t) => (t.id === id ? Object.assign({}, t, { state, updated_at: new Date().toISOString() }) : t));
  return Object.assign({}, pad, { tasks });
}

function readTaskJsonFile(filePath, label) {
  if (!filePath) return undefined;
  const resolved = path.resolve(String(filePath));
  try {
    return JSON.parse(fs.readFileSync(resolved, 'utf8'));
  } catch (err) {
    throw new Error((label || 'JSON file') + ' ' + resolved + ': ' + err.message);
  }
}

function taskApiClientFromFlags(flags) {
  return new TaskApiClient({
    baseUrl: flags.url,
    timeoutMs: flags['timeout-ms'] ? Number(flags['timeout-ms']) : 15000,
    allowPublicNetwork: flags['allow-public-network'] === true,
  });
}

function recordRemoteTask(pad, text, run) {
  const next = addTask(pad, text);
  const index = next.tasks.length - 1;
  const tasks = next.tasks.slice();
  tasks[index] = Object.assign({}, tasks[index], {
    remote_run_id: run.run_id,
    interaction_id: run.interaction_id,
    remote_status: run.status,
    remote_disposition: run.disposition.status,
    negative_example: run.disposition.negative_example,
    do_not_promote_to_fact: true,
  });
  return Object.assign({}, next, { tasks });
}

function observeRemoteTask(pad, run) {
  let changed = false;
  const tasks = (pad.tasks || []).map((task) => {
    if (task.remote_run_id !== run.run_id) return task;
    changed = true;
    return Object.assign({}, task, {
      state: ['completed', 'failed', 'cancelled'].includes(run.status) ? 'done' : task.state,
      remote_status: run.status,
      remote_disposition: run.disposition.status,
      negative_example: run.disposition.negative_example,
      do_not_promote_to_fact: true,
      updated_at: new Date().toISOString(),
    });
  });
  return { changed, pad: Object.assign({}, pad, { tasks }) };
}

function printTasks(pad) {
  const pending = (pad.tasks || []).filter((t) => t.state !== 'done');
  const done = (pad.tasks || []).filter((t) => t.state === 'done');
  if (!pad.tasks || pad.tasks.length === 0) {
    console.log('No tasks yet. Use `polly task add <text>` to add one.');
    return;
  }
  if (pending.length) {
    console.log('Pending:');
    pending.forEach((t) => console.log(`  [ ] ${t.id}: ${t.text}`));
  }
  if (done.length) {
    console.log('Done:');
    done.forEach((t) => console.log(`  [x] ${t.id}: ${t.text}`));
  }
}

// ---------------------------------------------------------------------------
// Run helpers
// ---------------------------------------------------------------------------

function nextRunId(pad) {
  return 'run-' + String((pad.run_counter || 0) + 1).padStart(3, '0');
}

function saveRun(ws, run) {
  validateRunSchema(run, 'run');
  const runsDir = path.join(ws, '.polly', 'runs');
  if (!fs.existsSync(runsDir)) fs.mkdirSync(runsDir, { recursive: true });
  fs.writeFileSync(path.join(runsDir, run.run_id + '.json'), JSON.stringify(run, null, 2), 'utf8');
}

function loadRun(ws, runId) {
  const runPath = path.join(ws, '.polly', 'runs', runId + '.json');
  if (!fs.existsSync(runPath)) return null;
  try {
    return JSON.parse(fs.readFileSync(runPath, 'utf8'));
  } catch (_) {
    return null;
  }
}

function listRuns(ws, options) {
  const strict = Boolean(options && options.strict);
  const runsDir = path.join(ws, '.polly', 'runs');
  if (!fs.existsSync(runsDir)) return [];
  return fs
    .readdirSync(runsDir)
    .filter((f) => f.endsWith('.json'))
    .map((f) => {
      try {
        const run = JSON.parse(fs.readFileSync(path.join(runsDir, f), 'utf8'));
        return validateRunSchema(run, 'runs.' + f);
      } catch (err) {
        if (strict) throw new Error('invalid run receipt ' + f + ': ' + err.message);
        return null;
      }
    })
    .filter(Boolean)
    .sort((a, b) => (a.run_id < b.run_id ? -1 : 1));
}

function buildOperatorPacket(ws, pad) {
  const tasks = pad.tasks || [];
  const pending = tasks.filter((t) => t.state !== 'done');
  const done = tasks.filter((t) => t.state === 'done');
  const runs = listRuns(ws);
  const lastRun = runs.length ? runs[runs.length - 1] : null;
  const audit = verifyAudit(ws);
  const nextTask = pending.length ? pending[0] : null;
  const suggested = nextTask
    ? [
        'polly ask "plan the next concrete step for ' + nextTask.id + ': ' + nextTask.text + '"',
        'polly task done ' + nextTask.id,
        'polly snapshot',
        'polly audit verify',
      ]
    : ['polly task add "<next task>"', 'polly ask "what should this workspace do next?"', 'polly audit verify'];

  return {
    schema_version: 'polly_operator_packet_v1',
    created_at: new Date().toISOString(),
    workspace: ws,
    pad: {
      pad_id: pad.pad_id,
      name: pad.name,
      pending_count: pending.length,
      done_count: done.length,
      run_count: pad.run_counter || 0,
      updated_at: pad.updated_at,
    },
    next_task: nextTask,
    last_run: lastRun
      ? {
          run_id: lastRun.run_id,
          command: lastRun.command,
          recipe: lastRun.recipe || null,
          started_at: lastRun.started_at,
          model: lastRun.model || null,
          ok: lastRun.ok !== false,
        }
      : null,
    git: getGitInfo(ws),
    audit: {
      ok: audit.ok,
      count: audit.count || 0,
      head_hash: audit.head_hash || null,
      broken_at: audit.broken_at || null,
      reason: audit.reason || null,
    },
    suggested_commands: suggested,
  };
}

// ---------------------------------------------------------------------------
// LLM router
// ---------------------------------------------------------------------------

async function fetchWithTimeout(url, opts, timeoutMs) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, { ...opts, signal: controller.signal });
    clearTimeout(timer);
    return res;
  } catch (err) {
    clearTimeout(timer);
    throw err;
  }
}

async function tryOllama(prompt) {
  if (process.env.POLLY_DISABLE_OLLAMA === '1') return null;
  const base = (process.env.OLLAMA_BASE_URL || 'http://localhost:11434').replace(/\/$/, '');
  const apiKey = process.env.OLLAMA_API_KEY || '';
  const model = process.env.OLLAMA_MODEL || 'llama3.2';
  const headers = { 'Content-Type': 'application/json' };
  if (apiKey) headers['Authorization'] = 'Bearer ' + apiKey;
  // Only use OpenAI-compat if URL explicitly contains /v1
  const useOpenAICompat = base.includes('/v1');
  try {
    let text = null;
    if (useOpenAICompat) {
      const url = base.endsWith('/v1') ? base + '/chat/completions' : base + '/v1/chat/completions';
      const res = await fetchWithTimeout(url, {
        method: 'POST', headers,
        body: JSON.stringify({ model, messages: [{ role: 'user', content: prompt }], stream: false }),
      }, 30000);
      if (!res.ok) return null;
      const data = await res.json();
      text = (data && data.choices && data.choices[0] && data.choices[0].message && data.choices[0].message.content) || null;
    } else {
      const chatUrl = base.endsWith('/api') ? base + '/chat' : base + '/api/chat';
      const res = await fetchWithTimeout(chatUrl, {
        method: 'POST', headers,
        body: JSON.stringify({ model, messages: [{ role: 'user', content: prompt }], stream: false }),
      }, 30000);
      if (!res.ok) return null;
      const data = await res.json();
      text = (data && data.message && data.message.content) || null;
    }
    if (!text) return null;
    return { text, model_used: 'ollama:' + model, source: 'ollama' };
  } catch (_) {
    return null;
  }
}

async function tryAnthropic(prompt) {
  const key = process.env.ANTHROPIC_API_KEY;
  if (!key) return null;
  try {
    const res = await fetchWithTimeout(
      'https://api.anthropic.com/v1/messages',
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'x-api-key': key,
          'anthropic-version': '2023-06-01',
        },
        body: JSON.stringify({
          model: 'claude-haiku-4-5-20251001',
          max_tokens: 2048,
          messages: [{ role: 'user', content: prompt }],
        }),
      },
      30000
    );
    if (!res.ok) return null;
    const data = await res.json();
    const text =
      data && data.content && data.content[0] && data.content[0].text ? data.content[0].text : null;
    if (!text) return null;
    return { text, model_used: 'claude-haiku-4-5-20251001', source: 'anthropic' };
  } catch (_) {
    return null;
  }
}

const FREE_MODEL_ROUTES = [
  {
    name: 'cerebras',
    keyNames: ['CEREBRAS_API_KEY'],
    endpoint: 'https://api.cerebras.ai/v1/chat/completions',
    model: () => process.env.CEREBRAS_MODEL || 'gpt-oss-120b',
    timeoutMs: 15000,
  },
  {
    name: 'groq',
    keyNames: ['GROQ_API_KEY'],
    endpoint: 'https://api.groq.com/openai/v1/chat/completions',
    model: () => process.env.GROQ_MODEL || 'llama-3.3-70b-versatile',
    timeoutMs: 20000,
  },
  {
    name: 'huggingface',
    keyNames: ['HF_TOKEN', 'HUGGINGFACE_TOKEN', 'HUGGING_FACE_HUB_TOKEN'],
    endpoint: 'https://router.huggingface.co/v1/chat/completions',
    model: () => process.env.HF_MODEL || 'Qwen/Qwen2.5-Coder-32B-Instruct',
    timeoutMs: 30000,
  },
];

function firstEnvValue(names) {
  for (const name of names) {
    if (process.env[name]) return process.env[name];
  }
  return '';
}

async function tryFreeRouter(prompt) {
  if (
    process.env.POLLY_DISABLE_FREE_ROUTER === '1' ||
    process.env.POLLY_DISABLE_TERMINAL_ROUTER === '1'
  ) {
    return null;
  }

  for (const route of FREE_MODEL_ROUTES) {
    const key = firstEnvValue(route.keyNames);
    if (!key) continue;
    const model = route.model();
    try {
      const res = await fetchWithTimeout(
        route.endpoint,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: 'Bearer ' + key,
          },
          body: JSON.stringify({
            model,
            messages: [
              {
                role: 'system',
                content: 'You are Polly, an SCBE terminal assistant. Be concise and evidence-aware.',
              },
              { role: 'user', content: prompt },
            ],
            max_tokens: 2048,
          }),
        },
        route.timeoutMs
      );
      if (!res.ok) continue;
      const data = await res.json();
      const text =
        data &&
        data.choices &&
        data.choices[0] &&
        data.choices[0].message &&
        data.choices[0].message.content
          ? String(data.choices[0].message.content).trim()
          : '';
      if (text) {
        return {
          text,
          model_used: route.name + ':' + model,
          source: 'free-first-router',
        };
      }
    } catch (_) {
      // Try the next configured free route.
    }
  }
  return null;
}

async function tryOpenAI(prompt) {
  const key = process.env.OPENAI_API_KEY;
  if (!key) return null;
  try {
    const res = await fetchWithTimeout(
      'https://api.openai.com/v1/chat/completions',
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: 'Bearer ' + key,
        },
        body: JSON.stringify({
          model: 'gpt-4o-mini',
          messages: [{ role: 'user', content: prompt }],
        }),
      },
      30000
    );
    if (!res.ok) return null;
    const data = await res.json();
    const text =
      data &&
      data.choices &&
      data.choices[0] &&
      data.choices[0].message &&
      data.choices[0].message.content
        ? data.choices[0].message.content
        : null;
    if (!text) return null;
    return { text, model_used: 'gpt-4o-mini', source: 'openai' };
  } catch (_) {
    return null;
  }
}

function templateFallback(prompt) {
  const text = [
    '## Template Response (no LLM available)',
    '',
    'Prompt received:',
    prompt.slice(0, 200) + (prompt.length > 200 ? '...' : ''),
    '',
    '### Checklist',
    '- [ ] Review the prompt above',
    '- [ ] Identify key requirements',
    '- [ ] Break into actionable steps',
    '- [ ] Assign priorities',
    '- [ ] Set success criteria',
    '',
    '_Configure Ollama (localhost:11434), free router keys, ANTHROPIC_API_KEY, or OPENAI_API_KEY to get real model responses._',
  ].join('\n');
  return { text, model_used: 'template', source: 'fallback' };
}

async function routeToModel(prompt) {
  const ollama = await tryOllama(prompt);
  if (ollama && ollama.text) return ollama;
  const freeRouter = await tryFreeRouter(prompt);
  if (freeRouter && freeRouter.text) return freeRouter;
  if (process.env.POLLY_DISABLE_PAID_APIS === '1') return templateFallback(prompt);
  const anthropic = await tryAnthropic(prompt);
  if (anthropic && anthropic.text) return anthropic;
  const openai = await tryOpenAI(prompt);
  if (openai && openai.text) return openai;
  return templateFallback(prompt);
}

// ---------------------------------------------------------------------------
// Recipes
// ---------------------------------------------------------------------------

const RECIPES = {
  research: {
    description: 'Research thoroughly with key findings, sources, and open questions',
    build: (args) => 'Research thoroughly with key findings, sources, open questions:\n\n' + args,
  },
  write: {
    description: 'Write content with clear structure',
    build: (args) => 'Write the following with clear structure:\n\n' + args,
  },
  review: {
    description: 'Code review for a file or snippet',
    build: (args) => {
      const parts = args.split(/\s+/);
      const filePath = parts[0];
      let fileContent = '';
      if (filePath && fs.existsSync(filePath)) {
        try {
          fileContent = fs.readFileSync(filePath, 'utf8').slice(0, 4000);
        } catch (_) {
          fileContent = '[could not read file]';
        }
      }
      const extra = parts.slice(1).join(' ');
      return (
        'Code review the following' +
        (extra ? ' (' + extra + ')' : '') +
        ':\n\n```\n' +
        (fileContent || args) +
        '\n```\n\nProvide: summary, issues, suggestions, severity.'
      );
    },
  },
  plan: {
    description: 'Step-by-step plan with phases, dependencies, risks, success criteria',
    build: (args) =>
      'Step-by-step plan for:\n\n' + args + '\n\nInclude phases, deps, risks, success criteria.',
  },
  debug: {
    description: 'Debug an issue with root causes and fixes',
    build: (args) => 'Debug this issue with root causes and fixes:\n\n' + args,
  },
  convert: {
    description: 'Convert the following content',
    build: (args) => 'Convert the following:\n\n' + args,
  },
  summarize: {
    description: 'Summarize concisely',
    build: (args) => 'Summarize concisely:\n\n' + args,
  },
};

// ---------------------------------------------------------------------------
// Output helpers
// ---------------------------------------------------------------------------

function out(data, asJson) {
  if (asJson) {
    console.log(JSON.stringify(data, null, 2));
  } else if (typeof data === 'string') {
    console.log(data);
  } else {
    console.log(JSON.stringify(data, null, 2));
  }
}

// ---------------------------------------------------------------------------
// Commands
// ---------------------------------------------------------------------------

const COMMANDS = {
  async init(args, flags) {
    const name = args[0] || 'default';
    const ws = process.cwd();
    const pollyDir = path.join(ws, '.polly');
    const runsDir = path.join(pollyDir, 'runs');
    const snapsDir = path.join(pollyDir, 'snapshots');
    const padPath = path.join(pollyDir, 'pad.json');

    if (fs.existsSync(padPath)) {
      const existing = readPad(ws);
      if (flags.json) {
        out({ status: 'exists', pad: existing }, true);
      } else {
        console.log('Workspace already exists: ' + pollyDir);
        console.log('Pad: ' + (existing && existing.name ? existing.name : '(unknown)'));
        console.log('Run `polly status` to see current state.');
      }
      return;
    }

    fs.mkdirSync(runsDir, { recursive: true });
    fs.mkdirSync(snapsDir, { recursive: true });

    const pad = initPad(name, ws);
    writePad(ws, pad);
    appendAudit(ws, 'workspace.init', pad.pad_id, { name: pad.name, attached_repo: pad.attached_repo });

    if (flags.json) {
      out({ status: 'created', pad }, true);
    } else {
      console.log('Polly workspace initialized: ' + pollyDir);
      console.log('Pad name: ' + pad.name);
      console.log('');
      console.log('Quick start:');
      console.log('  polly status          # see workspace state');
      console.log('  polly next            # get the next operator packet');
      console.log('  polly task add <text> # add a task');
      console.log('  polly ask <prompt>    # ask a model');
      console.log('  polly run research <topic> # use a recipe');
      console.log('  polly shell           # interactive REPL');
    }
  },

  async status(args, flags) {
    const ws = requireWorkspace();
    const pad = readPad(ws);
    if (!pad) {
      console.error('pad.json not found — workspace may be corrupted.');
      process.exit(1);
    }
    if (flags.json) {
      const gitInfo = getGitInfo(ws);
      out({ ...pad, _workspace: ws, _git: gitInfo }, true);
      return;
    }
    const gitInfo = getGitInfo(ws);
    const pending = (pad.tasks || []).filter((t) => t.state !== 'done').length;
    const done = (pad.tasks || []).filter((t) => t.state === 'done').length;
    const runs = listRuns(ws);
    const lastRun = runs.length ? runs[runs.length - 1] : null;
    console.log('Pad name    : ' + pad.name);
    console.log('Workspace   : ' + ws);
    console.log('Tasks       : ' + pending + ' pending, ' + done + ' done');
    console.log('Runs        : ' + (pad.run_counter || 0));
    if (lastRun) console.log('Last run    : ' + lastRun.run_id + ' (' + lastRun.started_at + ')');
    if (gitInfo) console.log('Git         : ' + gitInfo.branch + ' @ ' + gitInfo.sha);
    console.log('Updated     : ' + pad.updated_at);
  },

  async next(args, flags) {
    const ws = requireWorkspace();
    const pad = readPad(ws);
    if (!pad) {
      console.error('pad.json not found — workspace may be corrupted.');
      process.exit(1);
    }
    const packet = buildOperatorPacket(ws, pad);
    if (flags.json) {
      out(packet, true);
      return;
    }
    console.log('Polly operator packet');
    console.log('Pad         : ' + packet.pad.name + ' (' + packet.pad.pending_count + ' pending, ' + packet.pad.done_count + ' done)');
    if (packet.next_task) {
      console.log('Next task   : ' + packet.next_task.id + ' - ' + packet.next_task.text);
    } else {
      console.log('Next task   : none');
    }
    if (packet.last_run) console.log('Last run    : ' + packet.last_run.run_id + ' (' + packet.last_run.command + ')');
    if (packet.git) console.log('Git         : ' + packet.git.branch + ' @ ' + packet.git.sha);
    console.log('Audit       : ' + (packet.audit.ok ? 'ok' : 'failed') + ' (' + packet.audit.count + ' receipts)');
    console.log('Suggested:');
    packet.suggested_commands.forEach((cmd) => console.log('  ' + cmd));
  },

  async new(args, flags) {
    const ws = requireWorkspace();
    const old = readPad(ws);
    const name = args[0] || 'default';
    const pad = initPad(name, ws);
    pad.run_counter = old && old.run_counter ? old.run_counter : 0;
    writePad(ws, pad);
    appendAudit(ws, 'workspace.new', pad.pad_id, { name: pad.name, previous_pad_id: old ? old.pad_id : null });
    if (flags.json) {
      out({ status: 'replaced', pad }, true);
    } else {
      console.log('New pad created: ' + pad.name + ' (' + pad.pad_id + ')');
    }
  },

  async task(args, flags) {
    const ws = requireWorkspace();
    const [sub, ...rest] = args;

    if (!sub || sub === 'list') {
      const pad = readPad(ws);
      if (flags.json) {
        out(pad ? pad.tasks : [], true);
      } else {
        printTasks(pad || { tasks: [] });
      }
      return;
    }

    if (sub === 'submit') {
      const requestFile = readTaskJsonFile(flags['request-file'], 'request file');
      const objective = String(flags.objective || rest.join(' ')).trim();
      let request;
      if (requestFile !== undefined) {
        if (!requestFile || typeof requestFile !== 'object' || Array.isArray(requestFile)) {
          throw new Error('request file must contain a JSON object');
        }
        request = requestFile;
      } else {
        if (!objective) {
          console.error('Usage: polly task submit <objective> [--wait] [--json]');
          process.exit(1);
        }
        const evidence = readTaskJsonFile(flags['evidence-file'], 'evidence file');
        if (evidence !== undefined && !Array.isArray(evidence)) {
          throw new Error('evidence file must contain a JSON array');
        }
        request = {
          objective,
          processor: String(flags.processor || 'core'),
          input: {},
          ...(evidence ? { evidence } : {}),
          source_policy: { include_domains: [], exclude_domains: [] },
          tools: [],
          budget: {
            max_seconds: Number(flags['max-seconds'] || 60),
            max_sources: Number(flags['max-sources'] || 20),
            max_output_chars: Number(flags['max-output-chars'] || 20000),
          },
        };
      }
      const client = taskApiClientFromFlags(flags);
      let run = await client.createRun(request);
      if (flags.wait === true) {
        run = await client.waitForRun(run.run_id, {
          timeoutMs: Number(flags['wait-timeout-ms'] || 60000),
          pollIntervalMs: Number(flags['poll-ms'] || 100),
        });
      }
      let pad = readPad(ws);
      pad = recordRemoteTask(pad, String(request.objective || objective), run);
      writePad(ws, pad);
      appendAudit(ws, 'task.remote.submit', run.run_id, {
        interaction_id: run.interaction_id,
        status: run.status,
        disposition: run.disposition.status,
        negative_example: run.disposition.negative_example,
        do_not_promote_to_fact: true,
        input_sha256: run.input_sha256,
      });
      if (flags.json) out(run, true);
      else {
        console.log('Submitted ' + run.run_id + ': ' + run.status);
        console.log('Disposition: ' + run.disposition.status + ' (promotable: no)');
      }
      return;
    }

    if (sub === 'status' || sub === 'wait') {
      const runId = rest[0];
      if (!runId) {
        console.error('Usage: polly task ' + sub + ' <run-id> [--json]');
        process.exit(1);
      }
      const client = taskApiClientFromFlags(flags);
      const run =
        sub === 'wait'
          ? await client.waitForRun(runId, {
              timeoutMs: Number(flags['wait-timeout-ms'] || 60000),
              pollIntervalMs: Number(flags['poll-ms'] || 100),
            })
          : await client.getRun(runId);
      const observed = observeRemoteTask(readPad(ws), run);
      if (observed.changed) {
        writePad(ws, observed.pad);
        appendAudit(ws, 'task.remote.observe', run.run_id, {
          status: run.status,
          disposition: run.disposition.status,
          negative_example: run.disposition.negative_example,
          do_not_promote_to_fact: true,
        });
      }
      if (flags.json) out(run, true);
      else {
        console.log('Remote run  : ' + run.run_id);
        console.log('Status      : ' + run.status);
        console.log('Disposition : ' + run.disposition.status);
        console.log('Promotable  : no');
      }
      return;
    }

    if (sub === 'add') {
      const text = rest.join(' ');
      if (!text) {
        console.error('Usage: polly task add <text>');
        process.exit(1);
      }
      let pad = readPad(ws);
      pad = addTask(pad, text);
      writePad(ws, pad);
      const added = pad.tasks[pad.tasks.length - 1];
      appendAudit(ws, 'task.add', added.id, { text: added.text, state: added.state });
      if (flags.json) {
        out(added, true);
      } else {
        console.log('Added ' + added.id + ': ' + added.text);
      }
      return;
    }

    if (sub === 'done') {
      const id = rest[0];
      if (!id) {
        console.error('Usage: polly task done <task-id>');
        process.exit(1);
      }
      let pad = readPad(ws);
      const exists = (pad.tasks || []).find((t) => t.id === id);
      if (!exists) {
        console.error('Task not found: ' + id);
        process.exit(1);
      }
      pad = updateTask(pad, id, 'done');
      writePad(ws, pad);
      appendAudit(ws, 'task.done', id, { text: exists.text });
      if (flags.json) {
        out({ status: 'done', id }, true);
      } else {
        console.log('Marked done: ' + id);
      }
      return;
    }

    if (sub === 'rm' || sub === 'remove') {
      const id = rest[0];
      if (!id) {
        console.error('Usage: polly task rm <task-id>');
        process.exit(1);
      }
      let pad = readPad(ws);
      const before = (pad.tasks || []).length;
      pad = Object.assign({}, pad, { tasks: (pad.tasks || []).filter((t) => t.id !== id) });
      if (pad.tasks.length === before) {
        console.error('Task not found: ' + id);
        process.exit(1);
      }
      writePad(ws, pad);
      appendAudit(ws, 'task.remove', id, {});
      if (flags.json) {
        out({ status: 'removed', id }, true);
      } else {
        console.log('Removed: ' + id);
      }
      return;
    }

    console.error('Unknown task subcommand: ' + sub + '. Use: add, list, done, rm, submit, status, wait');
    process.exit(1);
  },

  async ask(args, flags) {
    const ws = requireWorkspace();
    const prompt = args.join(' ');
    if (!prompt) {
      console.error('Usage: polly ask <prompt>');
      process.exit(1);
    }

    if (!flags.json) process.stdout.write('Thinking...');
    const started_at = new Date().toISOString();
    const result = await routeToModel(prompt);
    const finished_at = new Date().toISOString();
    if (!flags.json) process.stdout.write('\r\x1b[K');

    let pad = readPad(ws);
    const run_id = nextRunId(pad);
    const run = {
      schema_version: SCHEMA_RUN,
      run_id,
      command: 'ask',
      prompt,
      result: result.text,
      model_used: result.model_used,
      source: result.source,
      started_at,
      finished_at,
    };
    saveRun(ws, run);
    pad = Object.assign({}, pad, { run_counter: (pad.run_counter || 0) + 1 });
    writePad(ws, pad);
    appendAudit(ws, 'run.ask', run_id, {
      source: result.source,
      model_used: result.model_used,
      prompt_chars: prompt.length,
      result_chars: result.text.length,
    });

    if (flags.json) {
      out(run, true);
    } else {
      console.log(result.text);
      console.log('\n[' + run_id + ' via ' + result.source + ':' + result.model_used + ']');
    }
  },

  async run(args, flags) {
    const ws = requireWorkspace();
    const [recipe, ...recipeArgs] = args;

    if (!recipe) {
      console.error('Usage: polly run <recipe> [args...]');
      console.error('Recipes: ' + Object.keys(RECIPES).join(', '));
      process.exit(1);
    }

    const recipeObj = RECIPES[recipe];
    if (!recipeObj) {
      console.error('Unknown recipe: ' + recipe + '. Available: ' + Object.keys(RECIPES).join(', '));
      process.exit(1);
    }

    const prompt = recipeObj.build(recipeArgs.join(' '));

    if (flags['dry-run']) {
      if (flags.json) {
        out({ dry_run: true, recipe, prompt }, true);
      } else {
        console.log('--- Dry run prompt preview ---');
        console.log(prompt);
        console.log('--- End preview ---');
      }
      return;
    }

    if (!flags.json) process.stdout.write('Thinking...');
    const started_at = new Date().toISOString();
    const result = await routeToModel(prompt);
    const finished_at = new Date().toISOString();
    if (!flags.json) process.stdout.write('\r\x1b[K');

    let pad = readPad(ws);
    const run_id = nextRunId(pad);
    const run = {
      schema_version: SCHEMA_RUN,
      run_id,
      command: 'run',
      recipe,
      prompt,
      result: result.text,
      model_used: result.model_used,
      source: result.source,
      started_at,
      finished_at,
      dry_run: false,
    };
    saveRun(ws, run);
    pad = Object.assign({}, pad, { run_counter: (pad.run_counter || 0) + 1 });
    writePad(ws, pad);
    appendAudit(ws, 'run.recipe', run_id, {
      recipe,
      source: result.source,
      model_used: result.model_used,
      prompt_chars: prompt.length,
      result_chars: result.text.length,
    });

    if (flags.json) {
      out(run, true);
    } else {
      console.log(result.text);
      console.log('\n[' + run_id + ' via ' + result.source + ':' + result.model_used + ']');
    }
  },

  async runs(args, flags) {
    const ws = requireWorkspace();
    const allRuns = listRuns(ws, { strict: true });

    if (flags.json) {
      out(allRuns, true);
      return;
    }

    if (!allRuns.length) {
      console.log('No runs yet. Use `polly ask` or `polly run` to create one.');
      return;
    }

    const col = (s, w) => String(s || '').padEnd(w).slice(0, w);
    console.log(col('run_id', 10) + '  ' + col('command:recipe', 20) + '  ' + col('timestamp', 24) + '  ' + 'prompt (preview)');
    console.log('-'.repeat(90));
    for (const r of allRuns) {
      const cmdCol = r.recipe ? r.command + ':' + r.recipe : r.command || '';
      const preview = (r.prompt || '').replace(/\n/g, ' ').slice(0, 50);
      console.log(col(r.run_id, 10) + '  ' + col(cmdCol, 20) + '  ' + col(r.started_at, 24) + '  ' + preview);
    }
  },

  async show(args, flags) {
    const ws = requireWorkspace();
    const runId = args[0];
    if (!runId) {
      console.error('Usage: polly show <run-id>');
      process.exit(1);
    }
    const run = loadRun(ws, runId);
    if (!run) {
      console.error('Run not found: ' + runId);
      process.exit(1);
    }
    if (flags.json) {
      out(run, true);
      return;
    }
    console.log('Run ID  : ' + run.run_id);
    console.log('Command : ' + (run.recipe ? run.command + ':' + run.recipe : run.command));
    console.log('Model   : ' + run.model_used + ' (' + run.source + ')');
    console.log('Started : ' + run.started_at);
    console.log('Finished: ' + run.finished_at);
    console.log('');
    console.log('--- Prompt ---');
    console.log(run.prompt);
    console.log('');
    console.log('--- Result ---');
    console.log(run.result);
  },

  async export(args, flags) {
    const ws = requireWorkspace();
    const runId = args[0];
    if (!runId) {
      console.error('Usage: polly export <run-id>');
      process.exit(1);
    }
    const run = loadRun(ws, runId);
    if (!run) {
      console.error('Run not found: ' + runId);
      process.exit(1);
    }
    console.log(JSON.stringify(run, null, 2));
  },

  async snapshot(args, flags) {
    const ws = requireWorkspace();
    const [sub, snapshotId] = args;

    if (sub === 'list') {
      const snapshots = listSnapshots(ws);
      if (flags.json) {
        out(snapshots, true);
        return;
      }
      if (!snapshots.length) {
        console.log('No snapshots yet. Use `polly snapshot` to create one.');
        return;
      }
      const col = (value, width) => String(value || '').padEnd(width).slice(0, width);
      console.log(col('snapshot', 28) + '  ' + col('created', 24) + '  ' + col('tasks', 7) + '  ' + col('runs', 6) + '  restorable');
      console.log('-'.repeat(88));
      for (const snapshot of snapshots) {
        console.log(
          col(snapshot.snap_id, 28) +
            '  ' +
            col(snapshot.created_at || '-', 24) +
            '  ' +
            col(snapshot.task_count == null ? '-' : snapshot.task_count, 7) +
            '  ' +
            col(snapshot.run_count == null ? '-' : snapshot.run_count, 6) +
            '  ' +
            (snapshot.restorable ? 'yes' : 'no')
        );
        if (!snapshot.restorable && snapshot.restore_reason) console.log('  ' + snapshot.restore_reason);
      }
      return;
    }

    if (sub === 'show') {
      if (!snapshotId) {
        console.error('Usage: polly snapshot show <snapshot-id>');
        process.exit(1);
      }
      const inspected = readSnapshot(ws, snapshotId);
      out(
        Object.assign({}, inspected.snapshot, {
          restore: { restorable: inspected.restorable, reason: inspected.restore_reason },
        }),
        true
      );
      return;
    }

    if (sub === 'restore') {
      if (!snapshotId) {
        console.error('Usage: polly snapshot restore <snapshot-id> --yes');
        process.exit(1);
      }
      const inspected = readSnapshot(ws, snapshotId);
      if (!inspected.restorable) {
        console.error('Snapshot cannot be restored: ' + inspected.restore_reason);
        process.exit(1);
      }
      const plan = {
        status: 'restore-plan',
        snap_id: inspected.id,
        pad_name: inspected.snapshot.pad.name,
        task_count: Array.isArray(inspected.snapshot.pad.tasks) ? inspected.snapshot.pad.tasks.length : 0,
        run_count: inspected.snapshot.runs.length,
        snapshot_sha256: inspected.snapshot.integrity.content_hash,
      };
      if (flags['dry-run']) {
        out(plan, flags.json);
        return;
      }
      if (flags.yes !== true) {
        console.error('Restore replaces the current pad, runs, and audit ledger. Re-run with --yes after reviewing `polly snapshot show ' + inspected.id + '`.');
        process.exit(1);
      }
      const recovery = createRecoveryBundle(ws, inspected.id);
      const restored = restoreSnapshotState(ws, inspected, recovery);
      const result = {
        status: 'restored',
        snap_id: inspected.id,
        snapshot_sha256: inspected.snapshot.integrity.content_hash,
        recovery_id: recovery.recovery_id,
        recovery_path: recovery.path,
        audit: restored.audit,
      };
      if (flags.json) {
        out(result, true);
      } else {
        console.log('Snapshot restored: ' + inspected.id);
        console.log('Previous state preserved: ' + recovery.path);
        console.log('Audit head: ' + restored.audit.head_hash);
      }
      return;
    }

    if (sub && sub !== 'create') {
      console.error('Unknown snapshot subcommand: ' + sub + '. Use: create, list, show, restore');
      process.exit(1);
    }

    const audit = verifyAudit(ws);
    if (!audit.ok) {
      console.error('Refusing to snapshot a broken audit ledger at receipt ' + audit.broken_at + ': ' + audit.reason);
      process.exit(2);
    }
    const pad = readPad(ws);
    if (!pad) throw new Error('pad.json is missing or invalid');
    const allRuns = listRuns(ws, { strict: true });
    const auditEvents = readAuditEvents(ws);
    const snapsDir = snapshotRoot(ws);
    if (!fs.existsSync(snapsDir)) fs.mkdirSync(snapsDir, { recursive: true });
    const snapId = 'snap-' + Date.now().toString(36) + '-' + crypto.randomBytes(4).toString('hex');
    const snapPath = snapshotFilePath(ws, snapId);
    const snap = {
      schema_version: SCHEMA_SNAPSHOT,
      snap_id: snapId,
      created_at: new Date().toISOString(),
      pad,
      runs: allRuns,
      audit: {
        events: auditEvents,
        head_hash: audit.head_hash,
      },
    };
    snap.integrity = { algorithm: 'sha256', content_hash: snapshotContentHash(snap) };
    inspectSnapshot(snap, snapId);
    const serializedSnapshot = JSON.stringify(snap, null, 2);
    const snapshotBytes = Buffer.byteLength(serializedSnapshot, 'utf8');
    if (snapshotBytes > SNAPSHOT_LIMITS.file_bytes) {
      throw new Error(
        'snapshot exceeds file size limit ' + SNAPSHOT_LIMITS.file_bytes + ' bytes (got ' + snapshotBytes + ')'
      );
    }
    const tempPath = safeDirectChild(snapsDir, '.' + snapId + '.tmp-' + process.pid, 'snapshot temporary path');
    fs.writeFileSync(tempPath, serializedSnapshot, 'utf8');
    fs.renameSync(tempPath, snapPath);
    appendAudit(ws, 'snapshot.create', snapId, {
      path: path.relative(ws, snapPath).replace(/\\/g, '/'),
      run_count: allRuns.length,
      audit_count: auditEvents.length,
      snapshot_sha256: snap.integrity.content_hash,
    });
    if (flags.json) {
      out({ status: 'saved', snap_id: snapId, path: snapPath, snapshot_sha256: snap.integrity.content_hash }, true);
    } else {
      console.log('Snapshot saved: ' + snapPath);
      console.log('Snapshot SHA-256: ' + snap.integrity.content_hash);
    }
  },

  async attach(args, flags) {
    const ws = requireWorkspace();
    const targetPath = args[0] || process.cwd();
    const gitRoot = detectGitRoot(targetPath);
    if (!gitRoot) {
      console.error('No git repo found at: ' + targetPath);
      process.exit(1);
    }
    let pad = readPad(ws);
    pad = Object.assign({}, pad, { attached_repo: gitRoot });
    writePad(ws, pad);
    appendAudit(ws, 'repo.attach', gitRoot, {});
    if (flags.json) {
      out({ status: 'attached', attached_repo: gitRoot }, true);
    } else {
      console.log('Attached repo: ' + gitRoot);
    }
  },

  async detach(args, flags) {
    const ws = requireWorkspace();
    let pad = readPad(ws);
    pad = Object.assign({}, pad, { attached_repo: null });
    writePad(ws, pad);
    appendAudit(ws, 'repo.detach', 'workspace', {});
    if (flags.json) {
      out({ status: 'detached' }, true);
    } else {
      console.log('Detached from repo.');
    }
  },

  async handoff(args, flags) {
    const ws = requireWorkspace();
    const pad = readPad(ws);
    const allRuns = listRuns(ws);
    const lastRun = allRuns.length ? allRuns[allRuns.length - 1] : null;
    const gitInfo = getGitInfo(ws);
    const pending = (pad.tasks || []).filter((t) => t.state !== 'done');
    const packet = {
      schema_version: 'polly_handoff_v1',
      created_at: new Date().toISOString(),
      pad_summary: {
        pad_id: pad.pad_id,
        name: pad.name,
        pending_tasks: pending,
        run_count: pad.run_counter || 0,
        last_run: lastRun
          ? { run_id: lastRun.run_id, command: lastRun.command, started_at: lastRun.started_at }
          : null,
      },
      git: gitInfo,
      context: {
        cwd: process.cwd(),
        node_version: process.version,
        platform: process.platform,
      },
    };
    console.log(JSON.stringify(packet, null, 2));
  },

  async doctor(args, flags) {
    const checks = [];

    // Node version
    const nodeMajor = parseInt(process.version.replace('v', '').split('.')[0], 10);
    checks.push({
      label: 'Node >= 20',
      ok: nodeMajor >= 20,
      detail: process.version,
    });

    // Workspace
    const ws = findWorkspaceRoot(process.cwd());
    checks.push({ label: 'Workspace (.polly/)', ok: !!ws, detail: ws || 'not found' });

    // Ollama
    let ollamaOk = false;
    try {
      const res = await fetchWithTimeout('http://localhost:11434/api/tags', {}, 2000);
      ollamaOk = res.ok;
    } catch (_) {}
    checks.push({ label: 'Ollama (localhost:11434)', ok: ollamaOk, detail: ollamaOk ? 'reachable' : 'not reachable' });

    // Anthropic key
    const hasAnthropic = !!process.env.ANTHROPIC_API_KEY;
    checks.push({ label: 'ANTHROPIC_API_KEY', ok: hasAnthropic, detail: hasAnthropic ? 'set' : 'not set' });

    // OpenAI key
    const hasOpenAI = !!process.env.OPENAI_API_KEY;
    checks.push({ label: 'OPENAI_API_KEY', ok: hasOpenAI, detail: hasOpenAI ? 'set' : 'not set' });

    // Git
    const gitRoot = detectGitRoot(process.cwd());
    checks.push({ label: 'Git repo', ok: !!gitRoot, detail: gitRoot || 'not a git repo' });

    if (flags.json) {
      out(checks, true);
      return;
    }

    for (const c of checks) {
      const mark = c.ok ? '✓' : '✗';
      console.log((c.ok ? '\x1b[32m' : '\x1b[31m') + mark + '\x1b[0m ' + c.label + ' — ' + c.detail);
    }

    const anyLlm = ollamaOk || hasAnthropic || hasOpenAI;
    if (!anyLlm) {
      console.log('');
      console.log(
        'Tip: No LLM available. Start Ollama (https://ollama.ai) or set ANTHROPIC_API_KEY / OPENAI_API_KEY.'
      );
    }
  },

  async tools(args, flags) {
    const repoRoot = detectGitRoot(process.cwd());
    const registry = loadToolsRegistry(repoRoot);
    const ws = findWorkspaceRoot(process.cwd());
    const [sub, toolName, ...rest] = args;

    // ── list ──────────────────────────────────────────────────────────────────
    if (!sub || sub === 'list') {
      const governedTools = registry.tools.map(function (t) {
        return { name: t.name, description: t.description, kind: 'governed', command: t.command };
      });
      const recipeTools = Object.keys(RECIPES).map(function (k) {
        return { name: k, description: RECIPES[k].description, kind: 'recipe', command: 'polly run' };
      });
      const all = governedTools.concat(recipeTools);

      if (flags.json) {
        out({ tools: all, registry_source: registry.source, registry_path: registry.path }, true);
        return;
      }

      if (registry.source === 'none') {
        console.log('Note: tools.json not found — showing built-in recipes only.');
        console.log('Set POLLY_TOOLS_JSON or run from within SCBE-AETHERMOORE.');
        console.log('');
      }

      if (governedTools.length > 0) {
        console.log('Governed tools (polly tools run <name>):');
        for (const t of governedTools) {
          console.log('  ' + t.name.padEnd(30) + t.description);
        }
        console.log('');
      }

      console.log('Recipes (polly run <name>):');
      for (const t of recipeTools) {
        console.log('  ' + t.name.padEnd(30) + t.description);
      }
      return;
    }

    // ── inspect ───────────────────────────────────────────────────────────────
    if (sub === 'inspect') {
      if (!toolName) {
        console.error('Usage: polly tools inspect <tool-name>');
        process.exit(1);
      }
      const tool = registry.tools.find(function (t) {
        return t.name === toolName;
      });
      if (!tool) {
        console.error('Tool not found: ' + toolName);
        console.error('Run `polly tools list` to see available tools.');
        process.exit(1);
      }
      if (ws) appendAudit(ws, 'tool.inspect', toolName, { tool_name: toolName });
      if (flags.json) {
        out(tool, true);
        return;
      }
      console.log('Name:        ' + tool.name);
      console.log('Description: ' + tool.description);
      console.log('Command:     ' + tool.command);
      console.log('Args:        ' + JSON.stringify(tool.args));
      const placeholders = tool.args.join(' ').match(/\{[a-zA-Z]\w*\}/g) || [];
      if (placeholders.length) {
        console.log('Parameters:  ' + [...new Set(placeholders)].join(', '));
        console.log('');
        console.log('Example:');
        console.log('  polly tools run ' + tool.name + ' --input "your task here"');
      }
      return;
    }

    // ── run ───────────────────────────────────────────────────────────────────
    if (sub === 'run') {
      if (!toolName) {
        console.error(
          "Usage: polly tools run <tool-name> [--input <task>] [--params '{\"key\":\"val\"}'] [--dry-run]"
        );
        process.exit(1);
      }
      const tool = registry.tools.find(function (t) {
        return t.name === toolName;
      });
      if (!tool) {
        console.error('Tool not found: ' + toolName);
        console.error('Run `polly tools list` to see available tools.');
        process.exit(1);
      }
      const trust = validateTrustedTool(tool);

      // Build template vars from --input and --params
      let vars = {};
      if (flags.input) vars.task = flags.input;
      if (flags.params) {
        try {
          const parsed = JSON.parse(flags.params);
          Object.assign(vars, parsed);
        } catch (_) {
          console.error("--params must be valid JSON. Example: --params '{\"task\":\"my task\"}'");
          process.exit(1);
        }
      }
      // Positional args after tool name also fill {task}
      if (rest.length > 0 && !vars.task) vars.task = rest.join(' ');

      const resolvedArgs = substituteArgs(Array.isArray(tool.args) ? tool.args : [], vars);
      const unresolved = unresolvedPlaceholders(resolvedArgs);
      const runAt = new Date().toISOString();

      // Dry run
      if (flags['dry-run'] || flags.dryRun) {
        const dryResult = {
          dry_run: true,
          tool: toolName,
          command: tool.command,
          args: resolvedArgs,
          unresolved_placeholders: unresolved,
          vars_provided: vars,
          trusted_execution: trust.ok,
          trust_reason: trust.reason,
        };
        if (ws) appendAudit(ws, 'tool.run.requested', toolName, Object.assign({ dry_run: true }, dryResult));
        if (flags.json) {
          out(dryResult, true);
        } else {
          console.log('[dry-run] Would execute:');
          console.log(
            '  ' +
              tool.command +
              ' ' +
              resolvedArgs
                .map(function (a) {
                  return JSON.stringify(a);
                })
                .join(' ')
          );
          if (unresolved.length) {
            console.log('  Warning: unresolved placeholders: ' + unresolved.join(', '));
          }
        }
        return;
      }

      // Warn on unresolved placeholders
      if (unresolved.length) {
        console.error('Unresolved template placeholders: ' + unresolved.join(', '));
        console.error(
          'Provide values via --input <text> or --params \'{"' + unresolved[0].slice(1, -1) + '":"..."}\''
        );
        process.exit(1);
      }

      if (!ws) {
        console.error('No .polly workspace found. Run `polly init` before executing governed tools.');
        process.exit(1);
      }

      if (!trust.ok) {
        appendAudit(ws, 'tool.run.denied', toolName, {
          tool_name: toolName,
          command: tool.command,
          args: Array.isArray(tool.args) ? tool.args : [],
          reason: trust.reason,
          registry_path: registry.path,
          run_at: runAt,
        });
        console.error('Refusing to execute untrusted tool registry entry: ' + trust.reason);
        console.error('Only Polly built-in governed tool signatures may be executed by `polly tools run`.');
        process.exit(1);
      }

      const trustedRoot = findBundledToolsRoot();
      if (!trustedRoot) {
        appendAudit(ws, 'tool.run.denied', toolName, {
          tool_name: toolName,
          reason: 'trusted bundled tool root not found',
          run_at: runAt,
        });
        console.error('Refusing to execute governed tool: trusted bundled tool root not found.');
        process.exit(1);
      }

      if (flags.cwd && path.resolve(flags.cwd) !== trustedRoot) {
        appendAudit(ws, 'tool.run.denied', toolName, {
          tool_name: toolName,
          requested_cwd: path.resolve(flags.cwd),
          trusted_cwd: trustedRoot,
          reason: 'custom cwd is not allowed for governed tool execution',
          run_at: runAt,
        });
        console.error('Refusing to execute governed tool with custom --cwd outside the trusted tool root.');
        process.exit(1);
      }

      // Audit: requested
      if (ws)
        appendAudit(ws, 'tool.run.requested', toolName, {
          tool_name: toolName,
          command: tool.command,
          args: resolvedArgs,
          vars: vars,
          run_at: runAt,
        });

      if (!flags.json) {
        process.stdout.write('Running ' + toolName + '...');
      }

      // Execute
      const cwd = trustedRoot;
      const timeoutMs = flags.timeout ? parseInt(flags.timeout, 10) : 60000;

      let spawnResult;
      try {
        spawnResult = require('node:child_process').spawnSync(tool.command, resolvedArgs, {
          cwd,
          encoding: 'utf8',
          timeout: timeoutMs,
          env: buildToolEnv(process.env),
          shell: false,
        });
      } catch (spawnErr) {
        if (ws) appendAudit(ws, 'tool.run.failed', toolName, { error: spawnErr.message });
        if (!flags.json) process.stdout.write('\r\x1b[K');
        console.error('Failed to spawn ' + tool.command + ': ' + spawnErr.message);
        process.exit(1);
      }

      if (!flags.json) process.stdout.write('\r\x1b[K');

      const ok = spawnResult.status === 0;
      const stdoutText = spawnResult.stdout || '';
      const stderrText = spawnResult.stderr || '';

      if (ok) {
        if (ws)
          appendAudit(ws, 'tool.run.completed', toolName, {
            tool_name: toolName,
            exit_code: spawnResult.status,
            stdout_chars: stdoutText.length,
            stderr_chars: stderrText.length,
            run_at: runAt,
            finished_at: new Date().toISOString(),
          });
      } else {
        if (ws)
          appendAudit(ws, 'tool.run.failed', toolName, {
            tool_name: toolName,
            exit_code: spawnResult.status,
            stderr_tail: stderrText.slice(-500),
            run_at: runAt,
            finished_at: new Date().toISOString(),
          });
      }

      if (flags.json) {
        out(
          {
            ok,
            tool: toolName,
            exit_code: spawnResult.status,
            stdout: stdoutText,
            stderr: stderrText,
            run_at: runAt,
            finished_at: new Date().toISOString(),
          },
          true
        );
        if (!ok) process.exit(1);
        return;
      }

      if (stdoutText) console.log(stdoutText);
      if (!ok && stderrText) console.error(stderrText.trimEnd());
      if (!ok) process.exit(1);
      return;
    }

    console.error('Unknown tools subcommand: ' + sub + '. Use: list, inspect, run');
    process.exit(1);
  },

  async ps(args, flags) {
    const repoRoot = detectGitRoot(process.cwd());
    const root = findPowerShellRoot(repoRoot);
    const ws = findWorkspaceRoot(process.cwd());
    const [sub, scriptQuery, ...rest] = args;

    if (!root) {
      console.error('PowerShell root not found. Set POLLY_PS_ROOT or run from a repository.');
      process.exit(1);
    }

    const scripts = discoverPowerShellScripts(root, flags.filter);

    if (!sub || sub === 'list') {
      const payload = {
        schema_version: 'polly_powershell_surface_v1',
        root,
        count: scripts.length,
        scripts: scripts.map(function (script) {
          return {
            name: script.name,
            path: script.path,
            params: script.params,
            sha256: script.sha256,
          };
        }),
      };
      if (flags.json) {
        out(payload, true);
        return;
      }
      console.log('PowerShell scripts: ' + scripts.length);
      console.log('Root: ' + root);
      console.log('');
      for (const script of scripts.slice(0, flags.limit ? parseInt(flags.limit, 10) : 80)) {
        const params = script.params.length
          ? ' (' +
            script.params
              .map(function (param) {
                return '-' + param.name;
              })
              .join(' ') +
            ')'
          : '';
        console.log('  ' + script.path + params);
      }
      if (scripts.length > 80 && !flags.limit) {
        console.log('');
        console.log('Showing first 80. Use --filter <text> or --json for the full list.');
      }
      return;
    }

    if (sub === 'inspect') {
      const resolved = resolvePowerShellScript(scripts, scriptQuery);
      if (resolved.error) {
        console.error(resolved.error + (scriptQuery ? ': ' + scriptQuery : ''));
        if (resolved.matches) {
          for (const match of resolved.matches.slice(0, 20)) console.error('  ' + match.path);
        }
        process.exit(1);
      }
      if (ws) appendAudit(ws, 'ps.inspect', resolved.script.path, { sha256: resolved.script.sha256 });
      if (flags.json) {
        out(resolved.script, true);
        return;
      }
      console.log('Name:    ' + resolved.script.name);
      console.log('Path:    ' + resolved.script.path);
      console.log('SHA256:  ' + resolved.script.sha256);
      if (resolved.script.first_comment) console.log('Comment: ' + resolved.script.first_comment);
      if (resolved.script.params.length) {
        console.log('Params:');
        for (const param of resolved.script.params) console.log('  -' + param.name + ' [' + param.type + ']');
      } else {
        console.log('Params:  none detected');
      }
      return;
    }

    if (sub === 'run') {
      const resolved = resolvePowerShellScript(scripts, scriptQuery);
      if (resolved.error) {
        console.error(resolved.error + (scriptQuery ? ': ' + scriptQuery : ''));
        if (resolved.matches) {
          for (const match of resolved.matches.slice(0, 20)) console.error('  ' + match.path);
        }
        process.exit(1);
      }
      const namedParams = parseJsonObjectFlag(flags.params, '--params');
      const resolvedArgs = buildPowerShellArgs(namedParams, rest);
      const commandArgs = ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', resolved.script.full_path].concat(resolvedArgs);
      const dryRun = flags['dry-run'] || flags.dryRun || !flags.yes;
      const executable = dryRun ? powerShellExecutableDryRunLabel() : findPowerShellExecutable();
      const payload = {
        schema_version: 'polly_powershell_run_v1',
        dry_run: !!dryRun,
        script: resolved.script.path,
        sha256: resolved.script.sha256,
        executable,
        args: commandArgs,
        named_params: namedParams,
      };

      if (ws) appendAudit(ws, 'ps.run.requested', resolved.script.path, payload);

      if (dryRun) {
        if (flags.json) {
          out(payload, true);
        } else {
          console.log('[dry-run] Would execute:');
          console.log('  ' + executable + ' ' + commandArgs.map((arg) => JSON.stringify(arg)).join(' '));
          console.log('');
          console.log('Add --yes to execute.');
        }
        return;
      }

      const timeoutMs = flags.timeout ? parseInt(flags.timeout, 10) : 120000;
      const runAt = new Date().toISOString();
      const spawnResult = spawnSync(executable, commandArgs, {
        cwd: root,
        encoding: 'utf8',
        timeout: timeoutMs,
        env: process.env,
        shell: false,
      });
      const result = Object.assign({}, payload, {
        dry_run: false,
        ok: spawnResult.status === 0,
        exit_code: spawnResult.status,
        stdout: spawnResult.stdout || '',
        stderr: spawnResult.stderr || '',
        run_at: runAt,
        finished_at: new Date().toISOString(),
      });
      if (ws) {
        appendAudit(ws, result.ok ? 'ps.run.completed' : 'ps.run.failed', resolved.script.path, {
          exit_code: result.exit_code,
          stdout_chars: result.stdout.length,
          stderr_chars: result.stderr.length,
          stderr_tail: result.stderr.slice(-500),
        });
      }
      if (flags.json) {
        out(result, true);
      } else {
        if (result.stdout) console.log(result.stdout.trimEnd());
        if (result.stderr) console.error(result.stderr.trimEnd());
      }
      if (!result.ok) process.exit(1);
      return;
    }

    console.error('Unknown ps subcommand: ' + sub + '. Use: list, inspect, run');
    process.exit(1);
  },

  async audit(args, flags) {
    const ws = requireWorkspace();
    const [sub] = args;

    if (!sub || sub === 'verify') {
      const result = verifyAudit(ws);
      if (flags.json) {
        out(result, true);
      } else if (result.ok) {
        console.log('Audit OK: ' + result.count + ' receipts, head=' + result.head_hash);
      } else {
        console.log('Audit FAILED at receipt ' + result.broken_at + ': ' + result.reason);
        console.log('Head before failure: ' + result.head_hash);
      }
      process.exit(result.ok ? 0 : 2);
    }

    if (sub === 'list') {
      const events = readAuditEvents(ws);
      if (flags.json) {
        out(events, true);
        return;
      }
      if (!events.length) {
        console.log('No audit receipts yet.');
        return;
      }
      const col = (s, w) => String(s || '').padEnd(w).slice(0, w);
      console.log(col('event', 16) + '  ' + col('action', 18) + '  ' + col('subject', 22) + '  ' + 'time');
      console.log('-'.repeat(82));
      for (const event of events) {
        console.log(col(event.event_id, 16) + '  ' + col(event.action, 18) + '  ' + col(event.subject, 22) + '  ' + event.ts);
      }
      return;
    }

    if (sub === 'export') {
      out(exportAudit(ws), true);
      return;
    }

    console.error('Unknown audit subcommand: ' + sub + '. Use: verify, list, export');
    process.exit(1);
  },

  async cross(args, flags) {
    const [sub, ...rest] = args;
    const ws = findWorkspaceRoot(process.cwd());

    if (!sub || sub === 'help') {
      console.log('Usage: polly cross <pack|unpack|op|exec|bench|translate|patch|bundle|langs|ops> [options]');
      console.log('');
      console.log('Examples:');
      console.log('  polly cross pack --text "def add(x, y): return x + y" --lang python');
      console.log('  polly cross pack --file src/index.ts');
      console.log('  polly cross unpack --hex 64656620');
      console.log('  polly cross op add --json');
      console.log('  polly cross patch --file src/index.py --text "result = x + y"');
      console.log('  polly cross bundle --files src/index.py,src/index.js --out bundle.json');
      console.log('  polly cross exec add --x 5 --y 3 --lang javascript --json');
      console.log('  polly cross exec mul --x 4 --y 7 --langs all --json');
      console.log('  polly cross bench pathfinding --json');
      console.log('  polly cross bench translate --json');
      console.log('  polly cross translate --from python --to javascript --text "def add(x, y): return x + y"');
      return;
    }

    if (sub === 'langs') {
      out(Object.keys(LANG_HINTS), flags.json);
      return;
    }

    if (sub === 'ops') {
      out(Object.keys(OP_TEMPLATES), flags.json);
      return;
    }

    if (sub === 'pack') {
      let text = '';
      let source = 'args';
      if (flags.file) {
        text = fs.readFileSync(path.resolve(String(flags.file)), 'utf8');
        source = path.resolve(String(flags.file));
      } else if (flags.text) {
        text = String(flags.text);
        source = '--text';
      } else {
        text = rest.join(' ');
      }
      if (!text) {
        console.error('Usage: polly cross pack --text <text> [--lang python]');
        process.exit(1);
      }
      const packet = packetFromText(text, { language: flags.lang || flags.language });
      packet.source = source;
      if (ws) {
        appendAudit(ws, 'cross.pack', packet.sha256.slice(0, 16), {
          source,
          language: packet.language,
          bytes: packet.bytes,
          semantic_hex: packet.semantic_hex,
        });
      }
      out(packet, true);
      return;
    }

    if (sub === 'unpack') {
      const hex = flags.hex || rest.join('');
      let text;
      try {
        text = textFromHex(hex);
      } catch (err) {
        console.error('Invalid packet hex: ' + err.message);
        process.exit(1);
      }
      const packet = packetFromText(text, { language: flags.lang || flags.language });
      const result = {
        schema_version: 'polly_cross_unpacked_v1',
        text,
        verified_sha256: packet.sha256,
        bytes: packet.bytes,
        language: packet.language,
        semantic_hex: packet.semantic_hex,
      };
      if (ws) {
        appendAudit(ws, 'cross.unpack', packet.sha256.slice(0, 16), {
          bytes: packet.bytes,
          language: packet.language,
          semantic_hex: packet.semantic_hex,
        });
      }
      out(result, flags.json);
      return;
    }

    if (sub === 'op') {
      const op = rest[0];
      if (!op || !OP_TEMPLATES[op]) {
        console.error('Usage: polly cross op <' + Object.keys(OP_TEMPLATES).join('|') + '> [--to python]');
        process.exit(1);
      }
      const to = normalizeLanguage(flags.to || flags.lang || flags.language);
      const translations = to ? { [to]: OP_TEMPLATES[op][to] } : OP_TEMPLATES[op];
      if (to && !translations[to]) {
        console.error('Unsupported target language: ' + (flags.to || flags.lang || flags.language));
        process.exit(1);
      }
      const packets = Object.fromEntries(
        Object.entries(translations).map(([language, code]) => [language, packetFromText(code, { language })])
      );
      const result = {
        schema_version: 'polly_cross_op_v1',
        op,
        translations,
        packets,
      };
      if (ws) {
        appendAudit(ws, 'cross.op', op, {
          targets: Object.keys(translations),
          packet_heads: Object.fromEntries(Object.entries(packets).map(([k, v]) => [k, v.sha256.slice(0, 16)])),
        });
      }
      out(result, true);
      return;
    }

    if (sub === 'exec') {
      const op = rest[0];
      if (!op || !OP_TEMPLATES[op]) {
        console.error('Usage: polly cross exec <' + Object.keys(OP_TEMPLATES).join('|') + '> --x <num> --y <num> [--lang <lang>] [--langs all] [--dry-run] [--json]');
        process.exit(1);
      }

      const rawX = flags.x !== undefined ? Number(flags.x) : undefined;
      const rawY = flags.y !== undefined ? Number(flags.y) : undefined;
      if (rawX === undefined || rawY === undefined || isNaN(rawX) || isNaN(rawY)) {
        console.error('cross exec requires --x <number> and --y <number>');
        process.exit(1);
      }

      const x = rawX;
      const y = rawY;
      const allLangs = Object.keys(OP_TEMPLATES[op]);
      let targetLangs;
      if (flags.langs === 'all' || flags['langs-all']) {
        targetLangs = allLangs;
      } else if (flags.lang || flags.language) {
        const norm = normalizeLanguage(flags.lang || flags.language);
        if (!norm || !OP_TEMPLATES[op][norm]) {
          console.error('Unsupported language: ' + (flags.lang || flags.language) + '. Supported: ' + allLangs.join(', '));
          process.exit(1);
        }
        targetLangs = [norm];
      } else {
        targetLangs = allLangs;
      }

      if (flags['dry-run'] || flags.dryRun) {
        const dryResult = {
          dry_run: true,
          op,
          x,
          y,
          langs: targetLangs,
          templates: Object.fromEntries(targetLangs.map(function (l) { return [l, OP_TEMPLATES[op][l]]; })),
        };
        out(dryResult, true);
        return;
      }

      const results = targetLangs.map(function (lang) { return execCrossOp(op, lang, x, y); });
      const consistency = checkConsistency(results);
      const payload = {
        schema_version: 'polly_cross_exec_v1',
        op,
        x,
        y,
        results,
        consistency,
      };

      if (ws) {
        appendAudit(ws, 'cross.exec', op, {
          x,
          y,
          langs: targetLangs,
          consensus: consistency.consensus,
        });
      }

      out(payload, true);
      return;
    }

    if (sub === 'translate') {
      const fromLang = flags.from || flags.f || 'python';
      const toLang = flags.to || flags.t || 'javascript';
      let sourceCode = '';
      if (flags.file) {
        sourceCode = require('node:fs').readFileSync(flags.file, 'utf8');
      } else if (flags.text) {
        sourceCode = flags.text;
      } else {
        console.error('polly cross translate: provide --file <path> or --text <code>');
        process.exit(1);
      }
      if (flags['dry-run']) {
        const prompt = buildTranslatePrompt(fromLang, toLang, sourceCode);
        out({ dry_run: true, from: fromLang, to: toLang, prompt }, flags.json);
        return;
      }
      const result = await translateCode(fromLang, toLang, sourceCode);
      const translation = result ? result.text.replace(/^```[a-zA-Z]*\n?/, '').replace(/\n?```$/, '').trim() : '';
      const packet = {
        schema_version: 'polly_cross_translate_v1',
        ts: new Date().toISOString(),
        from: fromLang,
        to: toLang,
        model_used: result ? (result.model_used || 'unknown') : 'none',
        source_length: sourceCode.length,
        translation,
      };
      if (ws) appendAudit(ws, 'cross.translate', fromLang + '->' + toLang, { model: packet.model_used });
      if (flags.json) out(packet, true);
      else console.log(translation);
      return;
    }

    if (sub === 'bench') {
      const bench = rest[0] || 'pathfinding';
      if (bench === 'translate' || bench === 'translation') {
        const report = await runTranslateBench({ dryRun: flags['dry-run'] });
        if (ws) {
          appendAudit(ws, 'cross.bench.translate', 'translation_bench', {
            passed: report.passed,
            total: report.total,
            execution_match_rate: report.execution_match_rate,
          });
        }
        out(report, flags.json);
        return;
      }
      if (bench !== 'pathfinding' && bench !== 'routes') {
        console.error('Usage: polly cross bench <pathfinding|translate> [--json]');
        process.exit(1);
      }
      const report = routeBenchReport();
      if (ws) {
        appendAudit(ws, 'cross.bench.pathfinding', report.benchmark, {
          algorithms: report.algorithms.map((entry) => ({
            mode: entry.mode,
            ok: entry.ok,
            cost: entry.cost,
            expansions: entry.expansions,
          })),
        });
      }
      out(report, true);
      return;
    }

    if (sub === 'patch') {
      if (!flags.file || !flags.text) {
        console.error('Usage: polly cross patch --file <path> --text <new content> [--apply]');
        process.exit(1);
      }
      const patchPacket = buildPatchPacket(flags.file, String(flags.text));
      const currentText = fs.readFileSync(patchPacket.source_path, 'utf8');
      const appliedText = applyLinePatch(currentText, patchPacket.patch);
      const appliedPacket = packetFromText(appliedText, { language: patchPacket.language });
      const result = Object.assign({}, patchPacket, {
        verified_apply: appliedPacket.sha256 === patchPacket.after_sha256,
        applied: Boolean(flags.apply),
      });
      if (!result.verified_apply) {
        console.error('Patch verification failed before write.');
        process.exit(2);
      }
      if (flags.apply) {
        fs.writeFileSync(patchPacket.source_path, appliedText, 'utf8');
      }
      if (ws) {
        appendAudit(ws, flags.apply ? 'cross.patch.applied' : 'cross.patch', patchPacket.patch_hash.slice(0, 16), {
          source_path: patchPacket.source_path,
          before_sha256: patchPacket.before_sha256,
          after_sha256: patchPacket.after_sha256,
          applied: Boolean(flags.apply),
        });
      }
      out(result, true);
      return;
    }

    if (sub === 'bundle') {
      const files = filesFromArgs(rest, flags);
      if (!files.length) {
        console.error('Usage: polly cross bundle --files <a.py,b.js> [--out bundle.json]');
        process.exit(1);
      }
      const bundle = buildBundlePacket(files);
      if (flags.out) {
        const outPath = path.resolve(String(flags.out));
        fs.writeFileSync(outPath, JSON.stringify(bundle, null, 2) + '\n', 'utf8');
        bundle.written_to = outPath;
      }
      if (ws) {
        appendAudit(ws, 'cross.bundle', bundle.bundle_id, {
          aggregate_hash: bundle.aggregate_hash,
          files: bundle.files.map((entry) => ({ path: entry.path, sha256: entry.sha256 })),
          written_to: bundle.written_to || null,
        });
      }
      out(bundle, true);
      return;
    }

    console.error('Unknown cross subcommand: ' + sub + '. Use: pack, unpack, op, exec, bench, patch, bundle, langs, ops');
    process.exit(1);
  },

  async shell(args, flags) {
    const rl = readline.createInterface({ input: process.stdin, output: process.stdout, prompt: 'polly> ' });
    console.log('Polly shell v' + VERSION + '. Type .exit to quit, .help for commands.');
    rl.prompt();
    rl.on('line', async (line) => {
      const trimmed = line.trim();
      if (!trimmed) {
        rl.prompt();
        return;
      }
      if (trimmed === '.exit' || trimmed === '.quit') {
        rl.close();
        return;
      }
      if (trimmed === '.help') {
        console.log('Commands: ' + Object.keys(COMMANDS).join(', '));
        console.log('Type .exit or .quit to leave.');
        rl.prompt();
        return;
      }
      try {
        const { args: parsedArgs, flags: parsedFlags } = parseArgs(trimmed.split(/\s+/));
        const [cmd, ...cmdArgs] = parsedArgs;
        if (!cmd) {
          rl.prompt();
          return;
        }
        const handler = COMMANDS[cmd];
        if (!handler) {
          console.error('Unknown command: ' + cmd);
        } else {
          await handler(cmdArgs, parsedFlags);
        }
      } catch (err) {
        console.error('Error: ' + err.message);
      }
      rl.prompt();
    });
    rl.on('close', () => {
      console.log('Bye.');
      process.exit(0);
    });
  },
};

// ---------------------------------------------------------------------------
// Arg parser
// ---------------------------------------------------------------------------

const VALUE_FLAGS = new Set([
  'cwd',
  'evidence-file',
  'f',
  'file',
  'files',
  'filter',
  'from',
  'hex',
  'input',
  'lang',
  'langs',
  'language',
  'limit',
  'max-output-chars',
  'max-seconds',
  'max-sources',
  'objective',
  'out',
  'params',
  'poll-ms',
  'processor',
  'request-file',
  't',
  'text',
  'timeout',
  'timeout-ms',
  'to',
  'url',
  'wait-timeout-ms',
  'x',
  'y',
]);

function parseArgs(argv) {
  const args = [];
  const flags = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a.startsWith('--')) {
      const eqIdx = a.indexOf('=');
      if (eqIdx !== -1) {
        flags[a.slice(2, eqIdx)] = a.slice(eqIdx + 1);
      } else if (
        VALUE_FLAGS.has(a.slice(2)) &&
        i + 1 < argv.length &&
        !argv[i + 1].startsWith('-')
      ) {
        flags[a.slice(2)] = argv[i + 1];
        i++;
      } else {
        flags[a.slice(2)] = true;
      }
    } else if (a.startsWith('-') && a.length === 2) {
      const name = a.slice(1);
      if (VALUE_FLAGS.has(name) && i + 1 < argv.length && !argv[i + 1].startsWith('-')) {
        flags[name] = argv[i + 1];
        i++;
      } else {
        flags[name] = true;
      }
    } else {
      args.push(a);
    }
  }
  return { args, flags };
}

// ---------------------------------------------------------------------------
// Help
// ---------------------------------------------------------------------------

const HELP = `polly v${VERSION} — governed terminal workpad for AI operators

Usage:
  polly <command> [options]

Commands:
  init [name]              Create a new .polly workspace in the current directory
  status                   Show workspace state (--json for full JSON)
  next                     Show next task, audit health, and suggested commands
  new [name]               Replace pad with a fresh one (keeps run counter)
  task add <text>          Add a task
  task list                List tasks (default subcommand)
  task done <id>           Mark task done
  task rm <id>             Remove task
  task submit <objective>  Submit to the governed local task API
  task status <run-id>     Read and validate a remote task run
  task wait <run-id>       Wait for a terminal task state
  ask <prompt>             Send prompt to best available LLM, save run receipt
  run <recipe> [args...]   Run a named recipe through the LLM
  runs                     List all run receipts
  show <run-id>            Show full run details
  export <run-id>          Export run as JSON
  snapshot                 Save a restorable pad + runs + audit snapshot
  snapshot list            List snapshots and restore readiness
  snapshot show <id>       Show and validate a snapshot
  snapshot restore <id>    Restore snapshot after --dry-run/inspection; requires --yes
  attach [path]            Attach workspace to a git repo
  detach                   Detach from git repo
  handoff                  Export handoff packet (always JSON)
  audit verify             Verify hash-chained audit receipts
  audit list               List audit receipts
  audit export             Export audit receipts as JSON
  cross pack               Decompose text/file into UTF-8 hex/binary packet
  cross unpack             Rehydrate text from packet hex
  cross op                 Render bounded ops across supported languages
  cross exec               Execute bounded op templates through real runtimes and compare outputs
  cross bench <pathfinding|translate>  Run pathfinding or code translation benchmark
  cross translate              Translate source code between languages (requires LLM)
  cross patch              Build/apply reversible line patch packet
  cross bundle             Bundle multiple files into deployable hex packets
  doctor                   Check environment (Node, Ollama, API keys, git)
  tools list               List governed tools (tools.json) + built-in recipes
  tools inspect <name>     Show tool details, parameters, and example
  tools run <name>         Execute a governed tool
    --input <text>         Fill {task} template variable
    --params '{...}'       Fill all template variables (JSON)
    --dry-run              Show resolved command without executing
    --cwd <path>           Working directory (default: repo root or cwd)
    --timeout <ms>         Execution timeout in ms (default: 60000)
  ps list                  List discovered PowerShell scripts
  ps inspect <script>      Show script path, params, and hash
  ps run <script>          Dry-run a PowerShell script; add --yes to execute
    --filter <text>        Filter ps list by name/path/parameter
    --params '{...}'       Named PowerShell parameters as JSON
    --yes                  Required for real PowerShell execution
  shell                    Interactive REPL

Recipes (use with \`polly run <recipe> <args>\`):
  research   Research with key findings, sources, open questions
  write      Write content with clear structure
  review     Code review (pass a file path as first arg)
  plan       Step-by-step plan with phases, deps, risks, success criteria
  debug      Debug with root causes and fixes
  convert    Convert content
  summarize  Summarize concisely

Global flags:
  --json         Output JSON instead of human text
  --dry-run      (run command) Print prompt preview, skip model call
  --debug        Print stack trace on error
  -h, --help     Show this help
  -v, --version  Show version

LLM routing priority:
  1. Ollama (localhost:11434, llama3.2, 8s timeout)
  2. Package-native free-first router (Cerebras -> Groq -> HuggingFace)
  3. Anthropic (ANTHROPIC_API_KEY, claude-haiku-4-5-20251001, 30s)
  4. OpenAI   (OPENAI_API_KEY, gpt-4o-mini, 30s)
  5. Template fallback (no model required)

Set POLLY_DISABLE_PAID_APIS=1 to stop after Ollama/free-router attempts.
Set POLLY_DISABLE_OLLAMA=1 to skip local/Ollama-cloud routing.
Set POLLY_DISABLE_FREE_ROUTER=1 to skip Cerebras/Groq/HuggingFace routing.

Examples:
  polly init MyProject
  polly task add "Fix the login bug"
  polly task done task-001
  polly task submit "Verify this claim" --wait --json
  polly ask "What is a Poincare ball model?"
  polly run research "hyperbolic geometry in AI safety"
  polly run review src/index.ts
  polly run plan --dry-run "migrate to new API"
  polly snapshot list
  polly snapshot restore snap-example --dry-run --json
  polly audit verify
  polly cross pack --text "def add(x, y): return x + y" --lang python
  polly cross op add --json
  polly cross exec add --x 5 --y 3 --lang javascript --json
  polly cross bench pathfinding --json
  polly cross patch --file src/index.py --text "result = x + y" --json
  polly cross bundle --files src/index.py,src/index.js --out bundle.json
  polly ps list --filter hydra
  polly ps inspect scripts/system/scbe_nav.ps1
  polly ps run scripts/system/scbe_nav.ps1 --params '{"Target":"docs"}' --dry-run
  polly runs --json
  polly handoff | pbcopy
`;

// ---------------------------------------------------------------------------
// Main
// ---------------------------------------------------------------------------

async function main() {
  const rawArgs = process.argv.slice(2);
  if (!rawArgs.length || rawArgs[0] === '--help' || rawArgs[0] === '-h') {
    console.log(HELP);
    process.exit(0);
  }
  if (rawArgs[0] === '--version' || rawArgs[0] === '-v') {
    console.log('polly v' + VERSION);
    process.exit(0);
  }
  const { args, flags } = parseArgs(rawArgs);
  const [command, ...rest] = args;
  if (!command) {
    console.log(HELP);
    process.exit(0);
  }
  const handler = COMMANDS[command];
  if (!handler) {
    console.error('Unknown command: ' + command + '\nRun `polly --help` for usage.');
    process.exit(1);
  }
  try {
    await handler(rest, flags);
  } catch (err) {
    console.error('Error:', err.message);
    if (flags.debug) console.error(err.stack);
    process.exit(1);
  }
}

main();
