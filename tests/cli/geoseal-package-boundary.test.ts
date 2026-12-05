import { spawnSync } from 'node:child_process';
import { cpSync, mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';

function packageOnlyFixture(): string {
  const root = mkdtempSync(join(tmpdir(), 'geoseal-package-only-'));
  mkdirSync(join(root, 'bin'));
  cpSync(resolve('bin/geoseal.cjs'), join(root, 'bin', 'geoseal.cjs'));
  writeFileSync(
    join(root, 'package.json'),
    `${JSON.stringify({ name: 'scbe-aethermoore', version: '0.0.0-test', bin: {} }, null, 2)}\n`,
    'utf8'
  );
  return root;
}

function pathlessEnvironment(): NodeJS.ProcessEnv {
  const env = Object.fromEntries(
    Object.entries(process.env).filter(([key]) => key.toLowerCase() !== 'path')
  );
  return {
    ...env,
    PATH: '',
    SCBE_GEOSEAL_AUTODETECT: '0',
    SCBE_GEOSEAL_PYTHON: join(tmpdir(), 'missing-geoseal-python'),
  };
}

describe('GeoSeal package-only capability boundary', () => {
  const fixtures: string[] = [];

  afterEach(() => {
    for (const fixture of fixtures.splice(0)) rmSync(fixture, { recursive: true, force: true });
  });

  it('runs byte-exact spine views without Python or source files', () => {
    const root = packageOnlyFixture();
    fixtures.push(root);

    const result = spawnSync(
      process.execPath,
      [join(root, 'bin', 'geoseal.cjs'), 'bits', 'hello', '--json'],
      { cwd: root, encoding: 'utf8', env: pathlessEnvironment(), timeout: 3000 }
    );

    expect(result.error).toBeUndefined();
    expect(result.status).toBe(0);
    expect(result.stderr).toBe('');
    expect(JSON.parse(result.stdout)).toMatchObject({
      schema: 'scbe_bit_spine_packet_v1',
      action: 'bits',
      text: 'hello',
      byte_len: 5,
      binary: '0110100001100101011011000110110001101111',
      hex: '68656c6c6f',
    });
  });

  it('round-trips text through fixed-width trits in a package-only layout', () => {
    const root = packageOnlyFixture();
    fixtures.push(root);
    const encode = spawnSync(
      process.execPath,
      [join(root, 'bin', 'geoseal.cjs'), 'spine', 'encode', 'Clay', '--json'],
      { cwd: root, encoding: 'utf8', env: pathlessEnvironment(), timeout: 3000 }
    );
    expect(encode.status).toBe(0);
    const encoded = JSON.parse(encode.stdout);
    expect(encoded.trits).toHaveLength(24);
    const decode = spawnSync(
      process.execPath,
      [
        join(root, 'bin', 'geoseal.cjs'),
        'spine',
        'decode',
        encoded.trits.join(','),
        '--from',
        'trits',
        '--json',
      ],
      { cwd: root, encoding: 'utf8', env: pathlessEnvironment(), timeout: 3000 }
    );
    expect(decode.status).toBe(0);
    expect(JSON.parse(decode.stdout)).toMatchObject({
      schema: 'scbe_bit_spine_decode_v1',
      from: 'trits',
      text: 'Clay',
      hex: '436c6179',
    });
  });

  it('rejects malformed trits instead of returning partial bytes', () => {
    const root = packageOnlyFixture();
    fixtures.push(root);
    const result = spawnSync(
      process.execPath,
      [join(root, 'bin', 'geoseal.cjs'), 'spine', 'decode', '0,0,0', '--from', 'trits', '--json'],
      { cwd: root, encoding: 'utf8', env: pathlessEnvironment(), timeout: 3000 }
    );
    expect(result.status).toBe(2);
    expect(JSON.parse(result.stdout)).toMatchObject({
      ok: false,
      error: 'invalid_spine_input',
      command: 'spine decode',
    });
  });

  it('encodes option-like text literally after the end-of-options marker', () => {
    const root = packageOnlyFixture();
    fixtures.push(root);
    const result = spawnSync(
      process.execPath,
      [join(root, 'bin', 'geoseal.cjs'), 'hex', '--', '--help'],
      { cwd: root, encoding: 'utf8', env: pathlessEnvironment(), timeout: 3000 }
    );
    expect(result.status).toBe(0);
    expect(result.stdout.trim()).toBe(Buffer.from('--help', 'utf8').toString('hex'));
  });

  it('reports an honest four-mode support matrix from a package-only layout', () => {
    const root = packageOnlyFixture();
    fixtures.push(root);

    const result = spawnSync(
      process.execPath,
      [join(root, 'bin', 'geoseal.cjs'), 'doctor', '--json'],
      {
        cwd: root,
        encoding: 'utf8',
        env: pathlessEnvironment(),
        timeout: 5000,
      }
    );

    expect(result.error).toBeUndefined();
    expect(result.status).toBe(0);
    const payload = JSON.parse(result.stdout);
    expect(payload.capability_matrix.node_native).toMatchObject({
      support: 'available',
      available_now: true,
    });
    expect(payload.capability_matrix.node_native.commands).toContain('doctor');
    expect(payload.capability_matrix.node_native.commands).toContain('bits');
    expect(payload.capability_matrix.node_native.commands).toContain('spine decode');
    expect(payload.capability_matrix.service_backed).toMatchObject({
      support: 'service_required',
      available_now: false,
      configured: false,
    });
    expect(payload.capability_matrix.optional_python_module).toMatchObject({
      support: 'not_installed',
      available_now: false,
    });
    expect(payload.capability_matrix.source_only).toMatchObject({
      support: 'not_shipped_in_npm',
      available_now: false,
      required_file: 'scbe.py',
    });
    expect(payload.capability_matrix.source_only.commands).not.toContain('bits');
    expect(payload.capability_matrix.source_only.commands).toContain('systems');
  });
});
