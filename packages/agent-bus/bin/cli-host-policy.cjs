'use strict';

const CLI_LOOPBACK_HOSTS = new Map([
  ['127.0.0.1', '127.0.0.1'],
  ['localhost', '127.0.0.1'],
  ['::1', '::1'],
  ['[::1]', '::1'],
]);

function normalizeCliLoopbackHost(value) {
  const raw = value === undefined || value === null ? '127.0.0.1' : String(value).trim();
  const normalized = CLI_LOOPBACK_HOSTS.get(raw.toLowerCase());
  if (!normalized) {
    throw new Error(
      'scbe-agent-bus serve only accepts loopback --host values ' +
        `(127.0.0.1, localhost, ::1); received ${raw || '<empty>'}`
    );
  }
  return normalized;
}

module.exports = { normalizeCliLoopbackHost };
