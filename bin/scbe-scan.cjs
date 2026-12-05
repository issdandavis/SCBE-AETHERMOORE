#!/usr/bin/env node

const fs = require('node:fs');
const path = require('node:path');

function loadApi() {
  const apiPath = path.resolve(__dirname, '..', 'dist', 'src', 'index.js');
  try {
    return require(apiPath);
  } catch {
    throw new Error(
      `Unable to load built SCBE API at ${apiPath}. Run npm run build before using scbe-scan from source.`
    );
  }
}

function help() {
  process.stdout.write(`scbe-scan

Usage:
  scbe-scan "text to evaluate"
  scbe-scan --json "text to evaluate"
  scbe-scan --batch prompts.txt

Options:
  --json     Emit full JSON records.
  --scores   Emit the numeric score line (default; accepted for Python CLI parity).
  --batch    Read one prompt per line from a UTF-8 file.
  --version  Print the installed package version.
  --         Stop option parsing; remaining values are literal prompt text.

Note: this Node CLI prints the numeric score line and uses the npm scorer,
which does not yet include the L13 intent screen. The Python scbe-scan
(pip install scbe-aethermoore) additionally reports WHERE each trigger
sits (line, column, matched text) and decides with the intent screen, so
its decisions can be stricter for the same input.
`);
}

function parse(argv) {
  const args = { json: false, batch: '', text: [], help: false, version: false };
  for (let i = 2; i < argv.length; i += 1) {
    const token = argv[i];
    if (token === '--') {
      args.text.push(...argv.slice(i + 1));
      break;
    } else if (token === '--help' || token === '-h') {
      args.help = true;
    } else if (token === '--json') {
      args.json = true;
    } else if (token === '--scores') {
      // The Node CLI already prints scores by default. Accept the shared flag
      // explicitly so it cannot silently become part of the scanned prompt.
    } else if (token === '--version' || token === '-V') {
      args.version = true;
    } else if (token === '--batch') {
      args.batch = argv[++i] || '';
      if (!args.batch) throw new Error('--batch requires a UTF-8 file path');
    } else if (token.startsWith('-')) {
      throw new Error(`unknown option: ${token}`);
    } else {
      args.text.push(token);
    }
  }
  return args;
}

const DECISION_ICON = {
  ALLOW: '[OK]',
  QUARANTINE: '[??]',
  ESCALATE: '[!!]',
  DENY: '[XX]',
};

function printRecord(record, json) {
  if (json) {
    process.stdout.write(`${JSON.stringify(record, null, 2)}\n`);
    return;
  }
  const icon = DECISION_ICON[record.decision] || '[??]';
  const decision = record.decision.padEnd(10, ' ');
  process.stdout.write(
    `${icon} ${decision}    score=${record.score.toFixed(4)}  d*=${record.d_star.toFixed(4)}  pd=${record.phase_deviation.toFixed(4)}  len=${record.input_len}\n`
  );
}

function main() {
  let args;
  try {
    args = parse(process.argv);
  } catch (error) {
    process.stderr.write(`${error.message}\nRun scbe-scan --help for supported options.\n`);
    process.exitCode = 2;
    return;
  }
  if (args.help) {
    help();
    return;
  }
  if (args.version) {
    const packageJson = require(path.resolve(__dirname, '..', 'package.json'));
    process.stdout.write(`${packageJson.version}\n`);
    return;
  }
  const api = loadApi();
  const inputs = args.batch
    ? fs
        .readFileSync(args.batch, 'utf-8')
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean)
    : [args.text.join(' ').trim()].filter(Boolean);
  if (!inputs.length) {
    help();
    process.exitCode = 1;
    return;
  }
  const records = api.scanBatch(inputs);
  for (const record of records) {
    printRecord(record, args.json);
  }
}

main();
