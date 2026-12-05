'use strict';

const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const PACKAGE_ROOT = path.resolve(__dirname, '..');
const PACKAGE = JSON.parse(fs.readFileSync(path.join(PACKAGE_ROOT, 'package.json'), 'utf8'));
const TEMP_ROOT = fs.mkdtempSync(path.join(os.tmpdir(), 'scbe-cli-release-gate-'));
const PACK_ROOT = path.join(TEMP_ROOT, 'pack');
const CONSUMER_ROOT = path.join(TEMP_ROOT, 'consumer');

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
    input: options.input || '',
    maxBuffer: 32 * 1024 * 1024,
    timeout: options.timeout || 120_000,
    windowsHide: true,
  });
  if (result.error || result.status !== 0) {
    throw new Error(formatFailure(options.label || command, result));
  }
  return result;
}

function runNpm(args, options = {}) {
  const npmExecPath = process.env.npm_execpath;
  if (npmExecPath && fs.existsSync(npmExecPath)) {
    return run(process.execPath, [npmExecPath, ...args], options);
  }
  if (process.platform === 'win32') {
    const npmCli = path.join(path.dirname(process.execPath), 'node_modules', 'npm', 'bin', 'npm-cli.js');
    if (fs.existsSync(npmCli)) return run(process.execPath, [npmCli, ...args], options);
  }
  return run('npm', args, options);
}

function parseSinglePack(stdout) {
  let metadata;
  try {
    metadata = JSON.parse(String(stdout || '').trim());
  } catch (error) {
    throw new Error(`npm pack did not return JSON: ${error.message}\n${stdout}`);
  }
  assert.ok(Array.isArray(metadata) && metadata.length === 1, 'expected one packed tarball');
  return metadata[0];
}

function runInstalled(args) {
  const installedRoot = path.join(CONSUMER_ROOT, 'node_modules', PACKAGE.name);
  const entrypoint = path.join(installedRoot, PACKAGE.bin.scbe);
  assert.ok(fs.existsSync(entrypoint), `missing installed CLI entrypoint: ${entrypoint}`);
  const isolatedHome = path.join(TEMP_ROOT, 'home');
  return run(process.execPath, [entrypoint, ...args], {
    cwd: CONSUMER_ROOT,
    env: {
      ...process.env,
      HOME: isolatedHome,
      USERPROFILE: isolatedHome,
      SCBE_HOME: path.join(isolatedHome, '.scbe'),
      SCBE_PROVIDER: 'offline',
      NO_COLOR: '1',
    },
    timeout: 45_000,
    label: `installed scbe ${args.join(' ')}`.trim(),
  });
}

function verifyTempTarget(target) {
  const resolved = path.resolve(target);
  const prefix = `${path.resolve(os.tmpdir())}${path.sep}`;
  assert.ok(resolved.startsWith(prefix), `refusing to remove non-temp path: ${resolved}`);
}

async function main() {
  fs.mkdirSync(PACK_ROOT, { recursive: true });
  fs.mkdirSync(CONSUMER_ROOT, { recursive: true });
  fs.writeFileSync(
    path.join(CONSUMER_ROOT, 'package.json'),
    `${JSON.stringify({ name: 'scbe-cli-release-consumer', private: true, version: '1.0.0' }, null, 2)}\n`,
    'utf8'
  );

  const packed = runNpm(
    ['pack', '--json', '--ignore-scripts', '--pack-destination', PACK_ROOT],
    { cwd: PACKAGE_ROOT, label: 'npm pack', timeout: 120_000 }
  );
  const metadata = parseSinglePack(packed.stdout);
  const tarball = path.join(PACK_ROOT, metadata.filename);
  assert.ok(fs.existsSync(tarball), `tarball was not created: ${tarball}`);

  runNpm(
    [
      'install',
      '--ignore-scripts',
      '--no-audit',
      '--no-fund',
      '--package-lock=false',
      tarball,
    ],
    { cwd: CONSUMER_ROOT, label: 'clean consumer install', timeout: 300_000 }
  );

  const installedRoot = path.join(CONSUMER_ROOT, 'node_modules', PACKAGE.name);
  const installed = JSON.parse(fs.readFileSync(path.join(installedRoot, 'package.json'), 'utf8'));
  assert.equal(installed.name, PACKAGE.name);
  assert.equal(installed.version, PACKAGE.version);

  const version = runInstalled(['--version']);
  assert.equal(version.stdout.trim(), PACKAGE.version);

  const selftest = runInstalled(['selftest']);
  const selftestPayload = JSON.parse(selftest.stdout);
  assert.equal(selftestPayload.schema_version, 'scbe_aethermoore_cli_selftest_v1');
  assert.equal(selftestPayload.ok, true);

  const actions = JSON.parse(runInstalled(['actions', '--json']).stdout);
  assert.equal(actions.schema_version, 'scbe_action_catalog_v1');
  assert.ok(actions.count > 0 && actions.actions.some((row) => row.id === 'desktop.status'));

  const desktop = JSON.parse(runInstalled(['desktop', 'status', '--json']).stdout);
  assert.equal(desktop.schema_version, 'scbe_portable_desktop_status_v1');
  assert.equal(typeof desktop.package_exists, 'boolean');

  process.stdout.write(
    `${JSON.stringify(
      {
        ok: true,
        package: `${installed.name}@${installed.version}`,
        tarball: path.basename(tarball),
        packed_files: metadata.entryCount,
        checks: ['version', 'selftest', 'actions --json', 'desktop status --json'],
      },
      null,
      2
    )}\n`
  );
}

main()
  .catch((error) => {
    process.stderr.write(`SCBE CLI release gate failed: ${error.stack || error.message}\n`);
    process.exitCode = 1;
  })
  .finally(() => {
    if (process.env.SCBE_KEEP_RELEASE_GATE === '1') {
      process.stderr.write(`SCBE CLI release gate artifacts kept at ${TEMP_ROOT}\n`);
      return;
    }
    verifyTempTarget(TEMP_ROOT);
    fs.rmSync(TEMP_ROOT, { recursive: true, force: true });
  });
