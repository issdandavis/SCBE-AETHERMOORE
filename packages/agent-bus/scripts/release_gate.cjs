'use strict';

const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const PACKAGE_ROOT = path.resolve(__dirname, '..');
const TEMP_ROOT = fs.mkdtempSync(path.join(os.tmpdir(), 'scbe-agent-bus-release-'));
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
  const npmExecPath = process.env.npm_execpath;
  if (npmExecPath && fs.existsSync(npmExecPath)) {
    return run(process.execPath, [npmExecPath, ...args], { ...options, shell: false });
  }
  return run(IS_WINDOWS ? 'npm.cmd' : 'npm', args, {
    ...options,
    shell: IS_WINDOWS,
  });
}

function verifyTempTarget(target) {
  const resolved = path.resolve(target);
  const tempPrefix = `${path.resolve(os.tmpdir())}${path.sep}`;
  assert.ok(resolved.startsWith(tempPrefix), `refusing to remove non-temp path: ${resolved}`);
  assert.match(path.basename(resolved), /^scbe-agent-bus-release-/);
}

async function main() {
  fs.mkdirSync(PACK_ROOT, { recursive: true });
  fs.mkdirSync(CONSUMER_ROOT, { recursive: true });
  fs.writeFileSync(
    path.join(CONSUMER_ROOT, 'package.json'),
    `${JSON.stringify(
      { name: 'scbe-agent-bus-release-consumer', private: true, version: '1.0.0' },
      null,
      2
    )}\n`,
    'utf8'
  );

  runNpm(['run', 'build'], {
    cwd: PACKAGE_ROOT,
    timeout: 120_000,
    label: 'npm run build',
  });

  const packed = runNpm(['pack', '--json', '--ignore-scripts', '--pack-destination', PACK_ROOT], {
    cwd: PACKAGE_ROOT,
    timeout: 120_000,
    label: 'npm pack',
  });
  let packMetadata;
  try {
    packMetadata = JSON.parse(packed.stdout.trim());
  } catch (error) {
    throw new Error(`npm pack did not return JSON: ${error.message}\n${packed.stdout}`);
  }
  assert.ok(Array.isArray(packMetadata) && packMetadata.length === 1, 'expected one tarball');
  const tarball = path.join(PACK_ROOT, packMetadata[0].filename);
  assert.ok(fs.existsSync(tarball), `tarball was not created: ${tarball}`);

  runNpm(
    ['install', '--ignore-scripts', '--no-audit', '--no-fund', '--package-lock=false', tarball],
    { cwd: CONSUMER_ROOT, timeout: 300_000, label: 'clean consumer npm install' }
  );

  const installedRoot = path.join(CONSUMER_ROOT, 'node_modules', 'scbe-agent-bus');
  const installedBin = path.join(installedRoot, 'bin', 'scbe-agent-bus.cjs');
  const installedHostPolicy = path.join(installedRoot, 'bin', 'cli-host-policy.cjs');
  const installedTools = path.join(installedRoot, 'tools.json');
  assert.ok(fs.existsSync(installedBin), `installed CLI is missing: ${installedBin}`);
  assert.ok(
    fs.existsSync(installedHostPolicy),
    `installed CLI host policy is missing: ${installedHostPolicy}`
  );
  assert.ok(fs.existsSync(installedTools), `installed built-in tools are missing: ${installedTools}`);

  const installedPackage = JSON.parse(
    fs.readFileSync(path.join(installedRoot, 'package.json'), 'utf8')
  );
  assert.match(installedPackage.description, /ephemeral receipt IDs/i);
  assert.match(installedPackage.description, /integration-descriptor catalog/i);
  assert.doesNotMatch(installedPackage.description, /\b\d+\s+built-in\b/i);

  const installedReadme = fs.readFileSync(path.join(installedRoot, 'README.md'), 'utf8');
  assert.match(installedReadme, /do not persist, sign, or chain it/i);
  assert.doesNotMatch(
    installedReadme,
    /signed receipt for every one|every decision appends|append-only and hash-chained/i
  );
  assert.match(installedReadme, /CLI serving is loopback-locked/i);
  assert.match(installedReadme, /not a promise that each target is\s+executable/i);

  const installedHelp = run(process.execPath, [installedBin, '--help'], {
    cwd: CONSUMER_ROOT,
    timeout: 30_000,
    label: 'installed CLI help claims boundary',
  }).stdout;
  assert.doesNotMatch(installedHelp, /send .*--tool lint/i);
  assert.match(installedHelp, /Local send does not enable registered-tool execution/i);
  assert.match(installedHelp, /CLI serve is loopback-locked/i);

  const { normalizeCliLoopbackHost } = require(installedHostPolicy);
  assert.equal(normalizeCliLoopbackHost('localhost'), '127.0.0.1');
  assert.equal(normalizeCliLoopbackHost('::1'), '::1');
  assert.throws(() => normalizeCliLoopbackHost('0.0.0.0'), /only accepts loopback/);

  const unsafeServe = spawnSync(
    process.execPath,
    [installedBin, 'serve', '--host', '0.0.0.0', '--port', '0'],
    {
      cwd: CONSUMER_ROOT,
      encoding: 'utf8',
      timeout: 30_000,
      maxBuffer: 4 * 1024 * 1024,
      windowsHide: true,
    }
  );
  assert.equal(unsafeServe.status, 1, 'non-loopback CLI serve did not fail closed');
  assert.equal(unsafeServe.stdout, '');
  assert.match(unsafeServe.stderr, /only accepts loopback --host values/);

  const ipv6Probe = [
    "const assert = require('node:assert/strict');",
    "const { startAgentBusServer } = require('scbe-agent-bus');",
    `const { normalizeCliLoopbackHost } = require(${JSON.stringify(installedHostPolicy)});`,
    '(async () => {',
    "  const host = normalizeCliLoopbackHost('::1');",
    '  const handle = await startAgentBusServer({ host, port: 0 });',
    '  try {',
    "    assert.match(handle.url, /^http:\\/\\/\\[::1\\]:\\d+$/);",
    "    const response = await fetch(handle.url + '/health');",
    '    assert.equal(response.status, 200);',
    '    const payload = await response.json();',
    '    assert.equal(payload.ok, true);',
    "    assert.equal(payload.service, 'scbe-agent-bus');",
    '    process.stdout.write(JSON.stringify({ url: handle.url, health: payload.ok }));',
    '  } finally {',
    '    await handle.close();',
    '  }',
    '})().catch((error) => { console.error(error); process.exit(1); });',
  ].join('\n');
  const ipv6Result = run(process.execPath, ['-e', ipv6Probe], {
    cwd: CONSUMER_ROOT,
    timeout: 30_000,
    label: 'installed IPv6 loopback URL',
  });
  const ipv6 = JSON.parse(ipv6Result.stdout);
  assert.match(ipv6.url, /^http:\/\/\[::1\]:\d+$/);
  assert.equal(ipv6.health, true);

  const sendResult = run(
    process.execPath,
    [installedBin, 'send', 'clean tarball local send', '--json'],
    {
      cwd: CONSUMER_ROOT,
      timeout: 30_000,
      label: 'installed one-shot local send',
    }
  );
  const sent = JSON.parse(sendResult.stdout);
  assert.equal(sent.ok, true);
  assert.equal(sent.reason, 'accepted_local_receipt');
  assert.equal(sent.result.dispatch.performed, false);

  const remoteResult = spawnSync(
    process.execPath,
    [
      installedBin,
      'send',
      '--task',
      'clean tarball remote send',
      '--remote',
      '--base-url',
      'not-a-valid-url',
      '--json',
    ],
    {
      cwd: CONSUMER_ROOT,
      encoding: 'utf8',
      timeout: 30_000,
      maxBuffer: 4 * 1024 * 1024,
      windowsHide: true,
    }
  );
  assert.notEqual(remoteResult.status, 0, 'explicit remote send unexpectedly ran locally');
  assert.match(remoteResult.stderr, /fetch failed|invalid url|failed to parse url/i);

  const toolsResult = run(process.execPath, [installedBin, 'tools', 'list', '--json'], {
    cwd: CONSUMER_ROOT,
    timeout: 30_000,
    label: 'installed built-in tools list',
  });
  const tools = JSON.parse(toolsResult.stdout);
  assert.ok(Array.isArray(tools) && tools.length > 0, 'expected installed built-in tools');
  assert.ok(tools.some((tool) => tool.name === 'research-arxiv'));
  assert.ok(!tools.some((tool) => tool.name === 'geoseal-exec'));

  const probe = [
    "const assert = require('node:assert/strict');",
    "const { runEvent } = require('scbe-agent-bus');",
    '(async () => {',
    "  const result = await runEvent({ task: 'clean tarball quick start', taskType: 'review', privacy: 'local_only' });",
    '  assert.equal(result.ok, true);',
    '  assert.match(result.receipt_id, /^evt_[a-f0-9]{24}$/);',
    "  assert.equal(result.result.status, 'accepted');",
    '  process.stdout.write(JSON.stringify(result));',
    '})().catch((error) => { console.error(error); process.exit(1); });',
  ].join('\n');
  const quickStart = run(process.execPath, ['-e', probe], {
    cwd: CONSUMER_ROOT,
    timeout: 30_000,
    label: 'installed runEvent quick start',
  });
  const result = JSON.parse(quickStart.stdout);

  process.stdout.write(
    `${JSON.stringify(
      {
        ok: true,
        package: packMetadata[0].name,
        version: packMetadata[0].version,
        packed_files: packMetadata[0].entryCount,
        receipt_id: result.receipt_id,
        checks: [
          'clean consumer install',
          'installed runEvent quick start',
          'installed one-shot local send',
          'explicit remote selection',
          'installed built-in tools list',
          'installed receipt and tool-dispatch claims boundary',
          'non-loopback CLI serve rejection',
          'accepted IPv6 loopback URL and health',
          'tool integration-descriptor disclosure',
        ],
      },
      null,
      2
    )}\n`
  );
}

main()
  .catch((error) => {
    process.stderr.write(`Agent Bus release gate failed: ${error.stack || error.message}\n`);
    process.exitCode = 1;
  })
  .finally(() => {
    if (process.env.SCBE_KEEP_RELEASE_GATE === '1') {
      process.stderr.write(`Agent Bus release artifacts kept at ${TEMP_ROOT}\n`);
      return;
    }
    verifyTempTarget(TEMP_ROOT);
    fs.rmSync(TEMP_ROOT, { recursive: true, force: true });
  });
