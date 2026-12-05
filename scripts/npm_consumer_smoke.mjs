#!/usr/bin/env node
/*
Fresh-install smoke for the public npm surfaces.

This packs the root `scbe-aethermoore` package and the `packages/agent-bus`
package, installs both tarballs into a new temp project, and verifies the API
and CLI entrypoints a downloader expects to use.
*/

import { execFileSync } from 'node:child_process';
import {
  appendFileSync,
  copyFileSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
} from 'node:fs';
import { fileURLToPath } from 'node:url';
import os from 'node:os';
import path from 'node:path';

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const node = process.execPath;
const npmCli =
  process.env.npm_execpath ||
  path.join(path.dirname(node), 'node_modules', 'npm', 'bin', 'npm-cli.js');
const npxCli = path.join(path.dirname(npmCli), 'npx-cli.js');

function run(cmd, args, options = {}) {
  return execFileSync(cmd, args, {
    cwd: options.cwd || repoRoot,
    encoding: 'utf-8',
    stdio: options.stdio || ['ignore', 'pipe', 'pipe'],
    env: { ...process.env, ...(options.env || {}) },
  });
}

const scratchRoot = mkdtempSync(path.join(os.tmpdir(), 'scbe-npm-consumer-'));
const tarballDir = path.join(scratchRoot, 'tarballs');
const npmCache = path.join(scratchRoot, '.npm-cache');
const consumerDir = path.join(scratchRoot, 'consumer');
mkdirSync(tarballDir, { recursive: true });
mkdirSync(consumerDir, { recursive: true });

process.on('exit', () => {
  rmSync(scratchRoot, { recursive: true, force: true });
});

function pack(cwd) {
  run(node, [npmCli, 'run', 'build', '--if-present'], { cwd });
  const stdout = run(
    node,
    [
      npmCli,
      'pack',
      '--json',
      '--ignore-scripts',
      '--pack-destination',
      tarballDir,
      '--cache',
      npmCache,
    ],
    { cwd }
  );
  const lines = stdout.split(/\r?\n/);
  const jsonStart = lines.findIndex((line) => line.trim() === '[');
  if (jsonStart < 0) {
    throw new Error(`npm pack did not emit JSON: ${stdout.slice(0, 1000)}`);
  }
  const payload = JSON.parse(lines.slice(jsonStart).join('\n'));
  return path.join(tarballDir, payload[0].filename);
}

function assertIncludes(text, expected, label) {
  if (!text.includes(expected)) {
    throw new Error(`${label} did not include ${JSON.stringify(expected)}: ${text.slice(0, 500)}`);
  }
}

const rootTarball = pack(repoRoot);
const busTarball = pack(path.join(repoRoot, 'packages', 'agent-bus'));
const rootPackage = JSON.parse(readFileSync(path.join(repoRoot, 'package.json'), 'utf-8'));

run(node, [npmCli, 'init', '-y'], { cwd: consumerDir });
run(
  node,
  [npmCli, 'install', rootTarball, busTarball, '--cache', path.join(consumerDir, '.npm-cache')],
  {
    cwd: consumerDir,
  }
);

assertIncludes(
  run(
    node,
    [
      '-e',
      "const scbe=require('scbe-aethermoore'); const r=scbe.scan('hello world'); if(r.decision!=='ALLOW') throw new Error('scan failed'); console.log('root-api', r.decision, typeof scbe.scanBatch, typeof scbe.isSafe, typeof scbe.harmonicWall);",
    ],
    { cwd: consumerDir }
  ),
  'root-api ALLOW function function function',
  'root CommonJS API'
);

assertIncludes(
  run(
    node,
    [
      '--input-type=module',
      '-e',
      "import scbe, { scan } from 'scbe-aethermoore'; const r=scan('hello from esm'); if(!r || r.decision!=='ALLOW') throw new Error('esm scan failed'); console.log('root-esm', r.decision, typeof scbe.scanBatch);",
    ],
    { cwd: consumerDir }
  ),
  'root-esm ALLOW function',
  'root ESM API'
);

// The VERSION constant must be the installed package's own version. It was a
// typed literal that stayed '4.3.0' through four releases (found 2026-12-03).
assertIncludes(
  run(
    node,
    [
      '-e',
      "const scbe=require('scbe-aethermoore'); const pkg=require('scbe-aethermoore/package.json'); if(scbe.VERSION!==pkg.version) throw new Error('VERSION '+scbe.VERSION+' != package.json '+pkg.version); console.log('version-match', scbe.VERSION===pkg.version);",
    ],
    { cwd: consumerDir }
  ),
  'version-match true',
  'VERSION constant matches package.json'
);
if (rootPackage.exports['./package.json'] !== './package.json') {
  throw new Error('package.json must be an export path');
}

// The 14-layer pipeline must be importable. Until 2026-12-03 no export path
// reached it: the harmonic barrel leaves it out and deep imports are blocked.
assertIncludes(
  run(
    node,
    [
      '-e',
      "const p=require('scbe-aethermoore/pipeline14'); const r=p.scbe14LayerPipeline([1,2,3,4,5,6,0.1,0.2,0.3,0.4,0.5,0.6]); if(!['ALLOW','QUARANTINE','DENY'].includes(r.decision)) throw new Error('pipeline decision '+r.decision); console.log('pipeline-cjs', typeof p.scbe14LayerPipeline, typeof p.Pipeline14Session, p.canonicalDecision('REVIEW'));",
    ],
    { cwd: consumerDir }
  ),
  'pipeline-cjs function function QUARANTINE',
  'pipeline14 CommonJS API'
);

assertIncludes(
  run(
    node,
    [
      '--input-type=module',
      '-e',
      "import { scbe14LayerPipeline, mobiusAdd, layer5HyperbolicDistance } from 'scbe-aethermoore/pipeline14'; const u=[0.3,-0.2,0.1,0.05], w=[-0.1,0.4,0.2,-0.3], a=[0.7,0,0,0]; const err=Math.abs(layer5HyperbolicDistance(mobiusAdd(a,u),mobiusAdd(a,w))-layer5HyperbolicDistance(u,w)); if(!(err<1e-8)) throw new Error('mobiusAdd is not an isometry: '+err); console.log('pipeline-esm', typeof scbe14LayerPipeline, err<1e-8);",
    ],
    { cwd: consumerDir }
  ),
  'pipeline-esm function true',
  'pipeline14 ESM API and Mobius isometry'
);

const scanRecord = JSON.parse(
  run(node, [npxCli, 'scbe-scan', '--json', 'hello world'], { cwd: consumerDir })
);
if (scanRecord.decision !== 'ALLOW') {
  throw new Error(`scbe-scan returned ${scanRecord.decision}`);
}

assertIncludes(
  run(node, [npxCli, 'geoseal', 'version'], { cwd: consumerDir }),
  rootPackage.version,
  'geoseal version'
);
assertIncludes(
  run(node, [npxCli, 'scbe-aethermoore', 'version'], { cwd: consumerDir }),
  rootPackage.version,
  'package-name CLI alias'
);
const spinePacket = JSON.parse(
  run(node, [npxCli, 'scbe-aethermoore', 'spine', 'encode', 'Clay', '--json'], {
    cwd: consumerDir,
  })
);
if (spinePacket.hex !== '436c6179' || spinePacket.trits.length !== 24) {
  throw new Error(`byte spine encode failed: ${JSON.stringify(spinePacket)}`);
}
const spineDecoded = JSON.parse(
  run(
    node,
    [
      npxCli,
      'scbe-aethermoore',
      'spine',
      'decode',
      spinePacket.trits.join(','),
      '--from',
      'trits',
      '--json',
    ],
    { cwd: consumerDir }
  )
);
if (spineDecoded.text !== 'Clay') {
  throw new Error(`byte spine decode failed: ${JSON.stringify(spineDecoded)}`);
}
assertIncludes(
  run(
    node,
    [
      '-e',
      "const bus=require('scbe-agent-bus'); const keys=['runEvent','runBatch','startAgentBusServer','postAgentBusEvent','runAgentBusTerminalUi']; for (const k of keys) if(typeof bus[k]!=='function') throw new Error('missing '+k); console.log('bus-api', keys.join(','));",
    ],
    { cwd: consumerDir }
  ),
  'bus-api runEvent,runBatch,startAgentBusServer,postAgentBusEvent,runAgentBusTerminalUi',
  'agent-bus API'
);

assertIncludes(
  run(node, [npxCli, 'scbe-agent-bus', '--help'], { cwd: consumerDir }),
  'SCBE Agent Bus',
  'agent-bus help'
);
assertIncludes(
  run(
    node,
    [
      '-e',
      "const bus=require('scbe-agent-bus'); (async()=>{const h=await bus.startAgentBusServer({port:8791}); const res=await fetch(h.url+'/health').then(r=>r.json()); await h.close(); if(!res.ok) throw new Error('health failed'); console.log('bus-health', res.ok, h.url);})().catch(e=>{console.error(e); process.exit(1);});",
    ],
    { cwd: consumerDir }
  ),
  'bus-health true http://127.0.0.1:8791',
  'agent-bus local health'
);

assertIncludes(
  run(
    node,
    [
      '-e',
      "const bus=require('scbe-agent-bus'); (async()=>{const r=await bus.runEvent({task:'npm harness smoke from installed package', taskType:'smoke', privacy:'remote_allowed', dispatch:false},{repoRoot:process.env.SCBE_REPO_ROOT}); console.log('bus-run', r.ok, r.exit_code, r.event.task_chars); if(!r.ok) { console.error(r.stderr_tail); process.exit(1); }})().catch(e=>{console.error(e); process.exit(1);});",
    ],
    { cwd: consumerDir, env: { ...process.env, SCBE_REPO_ROOT: repoRoot } }
  ),
  'bus-run true 0 40',
  'agent-bus repo-backed run'
);

let exportedTarball = null;
if (process.env.GITHUB_OUTPUT) {
  if (!process.env.RUNNER_TEMP) {
    throw new Error('RUNNER_TEMP is required when exporting a release tarball');
  }
  exportedTarball = path.join(process.env.RUNNER_TEMP, path.basename(rootTarball));
  copyFileSync(rootTarball, exportedTarball);
  appendFileSync(process.env.GITHUB_OUTPUT, `tarball=${exportedTarball}${os.EOL}`);
}

console.log(
  JSON.stringify(
    {
      ok: true,
      temporary_artifacts_cleaned_on_exit: true,
      exported_tarball: exportedTarball,
    },
    null,
    2
  )
);
