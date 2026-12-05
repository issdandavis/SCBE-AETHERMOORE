'use strict';

const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const PACKAGE_ROOT = path.resolve(__dirname, '..');
const PACKAGE = require(path.join(PACKAGE_ROOT, 'package.json'));
const TEMP_ROOT = fs.mkdtempSync(path.join(os.tmpdir(), 'scbe-polly-pad-release-'));
const PACK_ROOT = path.join(TEMP_ROOT, 'pack');
const CONSUMER_ROOT = path.join(TEMP_ROOT, 'consumer');
const IS_WINDOWS = process.platform === 'win32';

function formatFailure(label, result) {
  return [
    `${label} failed (status=${result.status}, signal=${result.signal || 'none'})`,
    result.error ? `error: ${result.error.message}` : '',
    result.stdout ? `stdout:\n${result.stdout}` : '',
    result.stderr ? `stderr:\n${result.stderr}` : '',
  ]
    .filter(Boolean)
    .join('\n');
}

function run(command, args, options = {}) {
  const result = spawnSync(command, args, {
    cwd: options.cwd,
    env: options.env || process.env,
    encoding: 'utf8',
    timeout: options.timeout || 120_000,
    maxBuffer: 32 * 1024 * 1024,
    shell: options.shell === true,
    windowsHide: true,
  });
  if (result.error || result.status !== 0) {
    throw new Error(formatFailure(options.label || command, result));
  }
  return result;
}

function runNpm(args, options = {}) {
  const npmEnv = { ...process.env };
  delete npmEnv.npm_config_dry_run;
  delete npmEnv.NPM_CONFIG_DRY_RUN;
  const runOptions = { ...options, env: options.env || npmEnv };
  const npmExecPath = process.env.npm_execpath;
  if (npmExecPath && fs.existsSync(npmExecPath)) {
    return run(process.execPath, [npmExecPath, ...args], { ...runOptions, shell: false });
  }
  return run(IS_WINDOWS ? 'npm.cmd' : 'npm', args, {
    ...runOptions,
    shell: IS_WINDOWS,
  });
}

function verifyTempTarget(target) {
  const resolved = path.resolve(target);
  const tempPrefix = `${path.resolve(os.tmpdir())}${path.sep}`;
  assert.ok(resolved.startsWith(tempPrefix), `refusing to remove non-temp path: ${resolved}`);
  assert.match(path.basename(resolved), /^scbe-polly-pad-release-/);
}

function runInstalled(bin, args, label) {
  return run(process.execPath, [bin, ...args], {
    cwd: CONSUMER_ROOT,
    timeout: 30_000,
    label,
    env: {
      ...process.env,
      POLLY_DISABLE_TERMINAL_ROUTER: '1',
      POLLY_DISABLE_OLLAMA: '1',
      POLLY_DISABLE_PAID_APIS: '1',
    },
  });
}

async function main() {
  fs.mkdirSync(PACK_ROOT, { recursive: true });
  fs.mkdirSync(CONSUMER_ROOT, { recursive: true });
  fs.writeFileSync(
    path.join(CONSUMER_ROOT, 'package.json'),
    `${JSON.stringify(
      { name: 'scbe-polly-pad-release-consumer', private: true, version: '1.0.0' },
      null,
      2
    )}\n`,
    'utf8'
  );

  const packed = runNpm(
    ['pack', '--json', '--ignore-scripts', '--pack-destination', PACK_ROOT],
    { cwd: PACKAGE_ROOT, timeout: 120_000, label: 'npm pack' }
  );
  let packMetadata;
  try {
    packMetadata = JSON.parse(packed.stdout.trim());
  } catch (error) {
    throw new Error(`npm pack did not return JSON: ${error.message}\n${packed.stdout}`);
  }
  assert.ok(Array.isArray(packMetadata) && packMetadata.length === 1, 'expected one tarball');
  assert.equal(packMetadata[0].name, PACKAGE.name);
  assert.equal(packMetadata[0].version, PACKAGE.version);

  const tarball = path.join(PACK_ROOT, packMetadata[0].filename);
  assert.ok(fs.existsSync(tarball), `tarball was not created: ${tarball}`);

  runNpm(
    ['install', '--ignore-scripts', '--no-audit', '--no-fund', '--package-lock=false', tarball],
    { cwd: CONSUMER_ROOT, timeout: 300_000, label: 'clean consumer npm install' }
  );

  const installedBin = path.join(
    CONSUMER_ROOT,
    'node_modules',
    PACKAGE.name,
    'bin',
    'polly.js'
  );
  assert.ok(fs.existsSync(installedBin), `installed binary is missing: ${installedBin}`);

  const version = runInstalled(installedBin, ['--version'], 'installed polly --version');
  assert.equal(version.stdout.trim(), `polly v${PACKAGE.version}`);

  const help = runInstalled(installedBin, ['--help'], 'installed polly --help');
  assert.match(help.stdout, new RegExp(`polly v${PACKAGE.version.replaceAll('.', '\\.')}`));
  assert.match(help.stdout, /governed terminal workpad/i);

  const doctor = runInstalled(installedBin, ['doctor'], 'installed polly doctor');
  assert.match(doctor.stdout, /Node >= 20/);

  runInstalled(installedBin, ['init', 'release-gate', '--json'], 'installed polly init');
  runInstalled(installedBin, ['task', 'add', 'checkpoint task', '--json'], 'installed polly task add');
  const snapshotResult = runInstalled(installedBin, ['snapshot', '--json'], 'installed polly snapshot');
  const snapshot = JSON.parse(snapshotResult.stdout);
  assert.match(snapshot.snap_id, /^snap-[a-z0-9]+-[a-f0-9]{8}$/);
  const listed = JSON.parse(
    runInstalled(installedBin, ['snapshot', 'list', '--json'], 'installed polly snapshot list').stdout
  );
  assert.equal(listed.length, 1);
  assert.equal(listed[0].restorable, true);
  const shown = JSON.parse(
    runInstalled(installedBin, ['snapshot', 'show', snapshot.snap_id], 'installed polly snapshot show').stdout
  );
  assert.equal(shown.restore.restorable, true);
  runInstalled(installedBin, ['task', 'add', 'later task', '--json'], 'installed polly later task');
  runInstalled(
    installedBin,
    ['snapshot', 'restore', snapshot.snap_id, '--yes', '--json'],
    'installed polly snapshot restore'
  );
  const restoredStatus = JSON.parse(
    runInstalled(installedBin, ['status', '--json'], 'installed polly restored status').stdout
  );
  assert.deepEqual(restoredStatus.tasks.map((task) => task.text), ['checkpoint task']);
  const restoredAudit = JSON.parse(
    runInstalled(installedBin, ['audit', 'verify', '--json'], 'installed polly restored audit').stdout
  );
  assert.equal(restoredAudit.ok, true);

  process.stdout.write(
    `${JSON.stringify(
      {
        ok: true,
        package: packMetadata[0].name,
        version: packMetadata[0].version,
        packed_files: packMetadata[0].entryCount,
        checks: [
          'clean consumer install',
          'installed --version',
          'installed --help',
          'installed doctor',
          'installed snapshot create/list/show/restore',
          'restored audit verification',
        ],
      },
      null,
      2
    )}\n`
  );
}

main()
  .catch((error) => {
    process.stderr.write(`Polly release gate failed: ${error.stack || error.message}\n`);
    process.exitCode = 1;
  })
  .finally(() => {
    if (process.env.SCBE_KEEP_RELEASE_GATE === '1') {
      process.stderr.write(`Polly release artifacts kept at ${TEMP_ROOT}\n`);
      return;
    }
    verifyTempTarget(TEMP_ROOT);
    fs.rmSync(TEMP_ROOT, { recursive: true, force: true });
  });
