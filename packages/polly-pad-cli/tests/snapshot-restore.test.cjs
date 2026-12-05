'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const BIN = path.resolve(__dirname, '..', 'bin', 'polly.js');
const LIMITS = Object.freeze({
  fileBytes: 8 * 1024 * 1024,
  depth: 16,
  tasks: 4096,
  runs: 1024,
  auditEvents: 16384,
  taskTextChars: 64 * 1024,
  runResultChars: 1024 * 1024,
  stringChars: 1024 * 1024,
});

function run(tempDir, args) {
  return spawnSync(process.execPath, [BIN, ...args], {
    cwd: tempDir,
    env: process.env,
    encoding: 'utf8',
    windowsHide: true,
  });
}

function mktemp() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'polly-snapshot-test-'));
}

function cleanup(dir) {
  fs.rmSync(dir, { recursive: true, force: true });
}

function canonicalJson(value) {
  if (Array.isArray(value)) return '[' + value.map(canonicalJson).join(',') + ']';
  if (value && typeof value === 'object') {
    return (
      '{' +
      Object.keys(value)
        .sort()
        .map((key) => JSON.stringify(key) + ':' + canonicalJson(value[key]))
        .join(',') +
      '}'
    );
  }
  return JSON.stringify(value);
}

function resignSnapshot(snapshot) {
  delete snapshot.integrity;
  snapshot.integrity = {
    algorithm: 'sha256',
    content_hash: crypto.createHash('sha256').update(canonicalJson(snapshot), 'utf8').digest('hex'),
  };
  return snapshot;
}

function resignAuditEvent(event) {
  const material = { ...event };
  delete material.event_hash;
  event.event_hash = crypto.createHash('sha256').update(canonicalJson(material), 'utf8').digest('hex');
  return event;
}

function rewriteSnapshot(snapPath, mutate) {
  const snapshot = JSON.parse(fs.readFileSync(snapPath, 'utf8'));
  mutate(snapshot);
  resignSnapshot(snapshot);
  fs.writeFileSync(snapPath, JSON.stringify(snapshot, null, 2), 'utf8');
  return snapshot;
}

function validRun(runId) {
  return {
    schema_version: 'polly_run_v1',
    run_id: runId,
    command: 'ask',
    prompt: 'prompt',
    result: 'result',
    model_used: 'template',
    source: 'fallback',
    started_at: new Date().toISOString(),
    finished_at: new Date().toISOString(),
  };
}

function createSnapshotFixture(dir, name) {
  assert.strictEqual(run(dir, ['init', name || 'ValidationTest']).status, 0);
  const created = JSON.parse(run(dir, ['snapshot', '--json']).stdout);
  return {
    ...created,
    path: path.join(dir, '.polly', 'snapshots', created.snap_id + '.json'),
  };
}

function assertNoRecoveryMutation(dir) {
  assert.strictEqual(fs.existsSync(path.join(dir, '.polly', 'recovery')), false);
}

test('snapshot create/list/show exposes a validated recoverable checkpoint', () => {
  const dir = mktemp();
  try {
    assert.strictEqual(run(dir, ['init', 'SnapTest']).status, 0);
    assert.strictEqual(run(dir, ['task', 'add', 'keep this task']).status, 0);
    const snapResult = run(dir, ['snapshot', '--json']);
    assert.strictEqual(snapResult.status, 0, snapResult.stderr);
    const created = JSON.parse(snapResult.stdout);
    assert.match(created.snap_id, /^snap-[a-z0-9]+-[a-f0-9]{8}$/);
    assert.match(created.snapshot_sha256, /^[a-f0-9]{64}$/);

    const snapPath = path.join(dir, '.polly', 'snapshots', created.snap_id + '.json');
    const snapshot = JSON.parse(fs.readFileSync(snapPath, 'utf8'));
    assert.strictEqual(snapshot.schema_version, 'polly_snapshot_v2');
    assert.strictEqual(snapshot.pad.tasks.length, 1);
    assert.strictEqual(snapshot.audit.events.length, 2);
    assert.strictEqual(snapshot.audit.head_hash, snapshot.audit.events[1].event_hash);

    const listResult = run(dir, ['snapshot', 'list', '--json']);
    assert.strictEqual(listResult.status, 0, listResult.stderr);
    const listed = JSON.parse(listResult.stdout);
    assert.strictEqual(listed.length, 1);
    assert.strictEqual(listed[0].snap_id, created.snap_id);
    assert.strictEqual(listed[0].restorable, true);
    assert.strictEqual(listed[0].task_count, 1);

    const showResult = run(dir, ['snapshot', 'show', created.snap_id]);
    assert.strictEqual(showResult.status, 0, showResult.stderr);
    const shown = JSON.parse(showResult.stdout);
    assert.strictEqual(shown.snap_id, created.snap_id);
    assert.strictEqual(shown.restore.restorable, true);
  } finally {
    cleanup(dir);
  }
});

test('snapshot restore preserves current state and repairs from its embedded audit', () => {
  const dir = mktemp();
  try {
    assert.strictEqual(run(dir, ['init', 'RestoreTest']).status, 0);
    assert.strictEqual(run(dir, ['task', 'add', 'task from snapshot']).status, 0);
    const snapshotResult = run(dir, ['snapshot', '--json']);
    assert.strictEqual(snapshotResult.status, 0, snapshotResult.stderr);
    const snapshotId = JSON.parse(snapshotResult.stdout).snap_id;

    assert.strictEqual(run(dir, ['task', 'add', 'task after snapshot']).status, 0);
    const auditPath = path.join(dir, '.polly', 'audit.jsonl');
    const events = fs
      .readFileSync(auditPath, 'utf8')
      .trim()
      .split(/\r?\n/)
      .map((line) => JSON.parse(line));
    events[events.length - 1].subject = 'tampered-after-snapshot';
    fs.writeFileSync(auditPath, events.map((event) => JSON.stringify(event)).join('\n') + '\n', 'utf8');
    assert.strictEqual(run(dir, ['audit', 'verify', '--json']).status, 2);
    assert.strictEqual(run(dir, ['snapshot', '--json']).status, 2, 'new snapshots must refuse a broken audit');

    const plan = run(dir, ['snapshot', 'restore', snapshotId, '--dry-run', '--json']);
    assert.strictEqual(plan.status, 0, plan.stderr);
    assert.strictEqual(JSON.parse(plan.stdout).status, 'restore-plan');
    assert.strictEqual(JSON.parse(run(dir, ['status', '--json']).stdout).tasks.length, 2);

    const withoutYes = run(dir, ['snapshot', 'restore', snapshotId, '--json']);
    assert.strictEqual(withoutYes.status, 1, 'restore must require --yes');
    assert.strictEqual(JSON.parse(run(dir, ['status', '--json']).stdout).tasks.length, 2);

    const restoredResult = run(dir, ['snapshot', 'restore', snapshotId, '--yes', '--json']);
    assert.strictEqual(restoredResult.status, 0, restoredResult.stderr);
    const restored = JSON.parse(restoredResult.stdout);
    assert.strictEqual(restored.status, 'restored');
    assert.strictEqual(restored.snap_id, snapshotId);
    const recoveryRoot = path.join(dir, '.polly', 'recovery');
    const recoveryRelative = path.relative(recoveryRoot, restored.recovery_path);
    assert.ok(recoveryRelative && !recoveryRelative.startsWith('..') && !path.isAbsolute(recoveryRelative));
    assert.ok(fs.existsSync(path.join(restored.recovery_path, 'manifest.json')));
    const preservedPad = JSON.parse(fs.readFileSync(path.join(restored.recovery_path, 'pad.json'), 'utf8'));
    assert.strictEqual(preservedPad.tasks.length, 2);

    const pad = JSON.parse(run(dir, ['status', '--json']).stdout);
    assert.deepStrictEqual(pad.tasks.map((task) => task.text), ['task from snapshot']);
    const verify = run(dir, ['audit', 'verify', '--json']);
    assert.strictEqual(verify.status, 0, verify.stderr);
    assert.strictEqual(JSON.parse(verify.stdout).count, 3);
    const restoredEvents = JSON.parse(run(dir, ['audit', 'list', '--json']).stdout);
    assert.deepStrictEqual(restoredEvents.map((event) => event.action), [
      'workspace.init',
      'task.add',
      'snapshot.restore',
    ]);
  } finally {
    cleanup(dir);
  }
});

test('snapshot ids cannot escape .polly/snapshots', () => {
  const dir = mktemp();
  try {
    assert.strictEqual(run(dir, ['init', 'SnapshotBoundsTest']).status, 0);
    const showResult = run(dir, ['snapshot', 'show', '../pad']);
    assert.strictEqual(showResult.status, 1);
    assert.match(showResult.stderr, /invalid snapshot id/i);
    const restoreResult = run(dir, ['snapshot', 'restore', '..\\pad', '--yes']);
    assert.strictEqual(restoreResult.status, 1);
    assert.match(restoreResult.stderr, /invalid snapshot id/i);
  } finally {
    cleanup(dir);
  }
});

test('snapshot show and restore reject modified snapshot content', () => {
  const dir = mktemp();
  try {
    assert.strictEqual(run(dir, ['init', 'SnapshotIntegrityTest']).status, 0);
    const created = JSON.parse(run(dir, ['snapshot', '--json']).stdout);
    const snapPath = path.join(dir, '.polly', 'snapshots', created.snap_id + '.json');
    const snapshot = JSON.parse(fs.readFileSync(snapPath, 'utf8'));
    snapshot.pad.name = 'modified';
    fs.writeFileSync(snapPath, JSON.stringify(snapshot, null, 2), 'utf8');

    const showResult = run(dir, ['snapshot', 'show', created.snap_id]);
    assert.strictEqual(showResult.status, 1);
    assert.match(showResult.stderr, /content hash mismatch/i);
    const restoreResult = run(dir, ['snapshot', 'restore', created.snap_id, '--yes']);
    assert.strictEqual(restoreResult.status, 1);
    assert.match(restoreResult.stderr, /content hash mismatch/i);
    assert.strictEqual(JSON.parse(run(dir, ['status', '--json']).stdout).name, 'SnapshotIntegrityTest');
  } finally {
    cleanup(dir);
  }
});

test('legacy v1 snapshots remain inspectable but fail closed on restore', () => {
  const dir = mktemp();
  try {
    assert.strictEqual(run(dir, ['init', 'LegacySnapshotTest']).status, 0);
    const legacyId = 'snap-legacy';
    const legacy = {
      schema_version: 'polly_snapshot_v1',
      snap_id: legacyId,
      created_at: new Date().toISOString(),
      pad: JSON.parse(run(dir, ['status', '--json']).stdout),
      runs: [],
    };
    fs.writeFileSync(
      path.join(dir, '.polly', 'snapshots', legacyId + '.json'),
      JSON.stringify(legacy, null, 2),
      'utf8'
    );

    const shown = JSON.parse(run(dir, ['snapshot', 'show', legacyId]).stdout);
    assert.strictEqual(shown.restore.restorable, false);
    assert.match(shown.restore.reason, /legacy snapshot/i);
    const listed = JSON.parse(run(dir, ['snapshot', 'list', '--json']).stdout);
    assert.strictEqual(listed[0].restorable, false);
    const restoreResult = run(dir, ['snapshot', 'restore', legacyId, '--yes']);
    assert.strictEqual(restoreResult.status, 1);
    assert.match(restoreResult.stderr, /cannot be restored/i);
  } finally {
    cleanup(dir);
  }
});

test('valid-hash malformed pad schemas fail before recovery or mutation', () => {
  const dir = mktemp();
  try {
    const fixture = createSnapshotFixture(dir, 'MalformedPadTest');
    const original = fs.readFileSync(fixture.path, 'utf8');
    const cases = [
      ['tasks', 'not-an-array', /snapshot\.pad\.tasks must be an array/i],
      ['notes', {}, /snapshot\.pad\.notes must be an array/i],
      ['config', [], /snapshot\.pad\.config must be an object/i],
      ['run_counter', '0', /run_counter must be a non-negative safe integer/i],
    ];
    for (const [field, value, expected] of cases) {
      fs.writeFileSync(fixture.path, original, 'utf8');
      rewriteSnapshot(fixture.path, (snapshot) => {
        snapshot.pad[field] = value;
      });
      const restoreResult = run(dir, ['snapshot', 'restore', fixture.snap_id, '--yes']);
      assert.strictEqual(restoreResult.status, 1, field + ' should be rejected');
      assert.match(restoreResult.stderr, expected);
      assertNoRecoveryMutation(dir);
      assert.strictEqual(JSON.parse(run(dir, ['status', '--json']).stdout).name, 'MalformedPadTest');
    }
  } finally {
    cleanup(dir);
  }
});

test('valid-hash malformed run schemas fail before recovery or mutation', () => {
  const dir = mktemp();
  try {
    const fixture = createSnapshotFixture(dir, 'MalformedRunTest');
    const original = fs.readFileSync(fixture.path, 'utf8');
    const cases = [
      [
        (runRecord) => {
          runRecord.schema_version = 'wrong_schema';
        },
        /schema_version must be polly_run_v1/i,
      ],
      [
        (runRecord) => {
          runRecord.result = 42;
        },
        /result must be a string/i,
      ],
    ];
    for (const [mutateRun, expected] of cases) {
      fs.writeFileSync(fixture.path, original, 'utf8');
      rewriteSnapshot(fixture.path, (snapshot) => {
        const runRecord = validRun('run-001');
        mutateRun(runRecord);
        snapshot.runs = [runRecord];
      });
      const restoreResult = run(dir, ['snapshot', 'restore', fixture.snap_id, '--yes']);
      assert.strictEqual(restoreResult.status, 1);
      assert.match(restoreResult.stderr, expected);
      assertNoRecoveryMutation(dir);
    }
  } finally {
    cleanup(dir);
  }
});

test('snapshot count caps fail fast for tasks, runs, and audit events', () => {
  const dir = mktemp();
  try {
    const fixture = createSnapshotFixture(dir, 'CountLimitTest');
    const original = fs.readFileSync(fixture.path, 'utf8');
    const cases = [
      [
        (snapshot) => {
          snapshot.pad.tasks = new Array(LIMITS.tasks + 1).fill(null);
        },
        /tasks exceeds maximum count 4096/i,
      ],
      [
        (snapshot) => {
          snapshot.runs = new Array(LIMITS.runs + 1).fill(null);
        },
        /runs exceeds maximum count 1024/i,
      ],
      [
        (snapshot) => {
          snapshot.audit.events = new Array(LIMITS.auditEvents + 1).fill(null);
        },
        /audit\.events exceeds maximum count 16384/i,
      ],
    ];
    for (const [mutate, expected] of cases) {
      fs.writeFileSync(fixture.path, original, 'utf8');
      rewriteSnapshot(fixture.path, mutate);
      const restoreResult = run(dir, ['snapshot', 'restore', fixture.snap_id, '--yes']);
      assert.strictEqual(restoreResult.status, 1);
      assert.match(restoreResult.stderr, expected);
      assertNoRecoveryMutation(dir);
    }
  } finally {
    cleanup(dir);
  }
});

test('snapshot depth and category string caps fail before recovery', () => {
  const dir = mktemp();
  try {
    const fixture = createSnapshotFixture(dir, 'ShapeLimitTest');
    const original = fs.readFileSync(fixture.path, 'utf8');
    const cases = [
      [
        (snapshot) => {
          let cursor = snapshot.pad.config;
          for (let index = 0; index < LIMITS.depth + 1; index++) {
            cursor.next = {};
            cursor = cursor.next;
          }
        },
        /maximum JSON depth 16/i,
      ],
      [
        (snapshot) => {
          snapshot.pad.tasks = [
            {
              id: 'task-001',
              text: 'x'.repeat(LIMITS.taskTextChars + 1),
              state: 'pending',
              created_at: new Date().toISOString(),
            },
          ];
        },
        /tasks\[0\]\.text exceeds 65536 characters/i,
      ],
      [
        (snapshot) => {
          const runRecord = validRun('run-001');
          runRecord.result = 'x'.repeat(LIMITS.runResultChars + 1);
          snapshot.runs = [runRecord];
        },
        /runs\[0\]\.result exceeds 1048576 characters/i,
      ],
      [
        (snapshot) => {
          const event = snapshot.audit.events[0];
          event.payload.oversized = 'x'.repeat(LIMITS.stringChars + 1);
          resignAuditEvent(event);
          snapshot.audit.head_hash = event.event_hash;
        },
        /audit\.events\[0\]\.payload\.oversized exceeds 1048576 characters/i,
      ],
    ];
    for (const [mutate, expected] of cases) {
      fs.writeFileSync(fixture.path, original, 'utf8');
      rewriteSnapshot(fixture.path, mutate);
      const restoreResult = run(dir, ['snapshot', 'restore', fixture.snap_id, '--yes']);
      assert.strictEqual(restoreResult.status, 1);
      assert.match(restoreResult.stderr, expected);
      assertNoRecoveryMutation(dir);
    }
  } finally {
    cleanup(dir);
  }
});

test('snapshot file-size cap is checked before JSON parsing or recovery', () => {
  const dir = mktemp();
  try {
    assert.strictEqual(run(dir, ['init', 'FileLimitTest']).status, 0);
    const snapshotId = 'snap-oversize';
    const snapPath = path.join(dir, '.polly', 'snapshots', snapshotId + '.json');
    fs.writeFileSync(snapPath, Buffer.alloc(LIMITS.fileBytes + 1, 0x20));
    const restoreResult = run(dir, ['snapshot', 'restore', snapshotId, '--yes']);
    assert.strictEqual(restoreResult.status, 1);
    assert.match(restoreResult.stderr, /exceeds file size limit 8388608 bytes/i);
    assert.doesNotMatch(restoreResult.stderr, /valid JSON/i);
    assertNoRecoveryMutation(dir);
  } finally {
    cleanup(dir);
  }
});
