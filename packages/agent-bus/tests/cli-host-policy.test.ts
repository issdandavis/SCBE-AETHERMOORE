import { describe, expect, it } from 'vitest';
import { createRequire } from 'node:module';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { startAgentBusServer } from '../src/index.js';

const require = createRequire(import.meta.url);
const { normalizeCliLoopbackHost } = require('../bin/cli-host-policy.cjs') as {
  normalizeCliLoopbackHost: (value?: unknown) => string;
};
const packageRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const cli = path.join(packageRoot, 'bin', 'scbe-agent-bus.cjs');

describe('CLI serve host policy', () => {
  it.each([
    [undefined, '127.0.0.1'],
    ['127.0.0.1', '127.0.0.1'],
    ['localhost', '127.0.0.1'],
    ['LOCALHOST', '127.0.0.1'],
    ['::1', '::1'],
    ['[::1]', '::1'],
  ])('normalizes loopback host %s', (input, expected) => {
    expect(normalizeCliLoopbackHost(input)).toBe(expected);
  });

  it.each(['0.0.0.0', '192.168.1.20', '10.0.0.5', 'example.com', '', true])(
    'rejects non-loopback or ambiguous host %s',
    (input) => {
      expect(() => normalizeCliLoopbackHost(input)).toThrow(/only accepts loopback --host values/);
    }
  );

  it('rejects a non-loopback serve request before opening a socket', () => {
    const result = spawnSync(process.execPath, [cli, 'serve', '--host', '0.0.0.0', '--port', '0'], {
      cwd: packageRoot,
      encoding: 'utf8',
      timeout: 10_000,
      windowsHide: true,
    });

    expect(result.status).toBe(1);
    expect(result.stdout).toBe('');
    expect(result.stderr).toMatch(/only accepts loopback --host values/);
  });

  it('binds IPv6 loopback and reports a usable bracketed URL', async () => {
    const host = normalizeCliLoopbackHost('::1');
    const handle = await startAgentBusServer({ host, port: 0 });
    try {
      expect(handle.url).toMatch(/^http:\/\/\[::1\]:\d+$/);
      const response = await fetch(`${handle.url}/health`);
      expect(response.status).toBe(200);
      const payload = (await response.json()) as { ok?: boolean; service?: string };
      expect(payload.ok).toBe(true);
      expect(payload.service).toBe('scbe-agent-bus');
    } finally {
      await handle.close();
    }
  });
});
