'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const PACKAGE = require('../package.json');
const BIN = path.resolve(__dirname, '..', 'bin', 'polly.js');

test('polly CLI version matches package metadata exactly', () => {
  const result = spawnSync(process.execPath, [BIN, '--version'], {
    encoding: 'utf8',
    windowsHide: true,
  });
  assert.strictEqual(result.status, 0, result.stderr);
  assert.strictEqual(result.stdout.trim(), `polly v${PACKAGE.version}`);
});
