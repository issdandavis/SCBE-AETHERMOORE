/**
 * @file package-surface.test.ts
 * @module packaging
 * @layer Layer 1, Layer 14
 * @component What the npm package says about itself (2026-12-03)
 *
 * Found by installing the published 4.3.4 into an empty folder:
 *   - VERSION was the literal '4.3.0' through four releases.
 *   - No export path reached the 14-layer pipeline: the harmonic barrel leaves
 *     it out, and the exports map blocks deep imports.
 */

import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  PATENT_APPLICATION_FILED,
  PATENT_APPLICATION_NUMBER,
  PATENT_NUMBER,
  PATENT_STATUS,
  VERSION,
} from '../../src/index.js';

const ROOT = join(__dirname, '..', '..');
const manifest = JSON.parse(readFileSync(join(ROOT, 'package.json'), 'utf8'));

describe('package metadata', () => {
  it('VERSION is the version in package.json', () => {
    expect(VERSION).toBe(manifest.version);
    expect(VERSION).toMatch(/^\d+\.\d+\.\d+/);
  });

  it('no version literal is typed into src/index.ts', () => {
    const source = readFileSync(join(ROOT, 'src', 'index.ts'), 'utf8');
    expect(source).not.toMatch(/export const VERSION\s*=\s*['"]/);
    expect(source).not.toMatch(/SCBE-AETHERMOORE v\d/);
  });

  it('the patent constants say application and pending, not patent', () => {
    expect(PATENT_APPLICATION_NUMBER).toBe('63/961,403');
    expect(PATENT_APPLICATION_FILED).toBe('2026-01-15');
    expect(PATENT_STATUS).toBe('pending');
    // Kept unchanged for code that already reads it.
    expect(PATENT_NUMBER).toBe('USPTO #63/961,403');
  });
});

describe('export paths', () => {
  it('the 14-layer pipeline has its own export path', () => {
    const entry = manifest.exports['./pipeline14'];
    expect(entry).toEqual({
      types: './dist/src/harmonic/pipeline14.d.ts',
      import: './dist/src/harmonic/pipeline14.js',
      require: './dist/src/harmonic/pipeline14.js',
    });
    // Its source exists and is the pipeline.
    const source = readFileSync(join(ROOT, 'src', 'harmonic', 'pipeline14.ts'), 'utf8');
    expect(source).toContain("packages/kernel/src/pipeline14.js'");
  });

  it('package.json is an export path', () => {
    expect(manifest.exports['./package.json']).toBe('./package.json');
  });

  it('every export path names a source file that exists and a folder that is shipped', () => {
    const shipped: string[] = manifest.files;
    for (const [subpath, target] of Object.entries(manifest.exports)) {
      if (subpath === './package.json') continue;
      const { types, require: cjs, import: esm } = target as Record<string, string>;
      for (const file of [types, cjs, esm]) {
        expect(file.startsWith('./dist/src/'), `${subpath} -> ${file}`).toBe(true);
        expect(shipped.some((folder) => file.slice(2).startsWith(folder + '/'))).toBe(true);
      }
      expect(types).toBe(cjs.replace(/\.js$/, '.d.ts'));
      const source = cjs.replace('./dist/', '').replace(/\.js$/, '.ts');
      expect(existsSync(join(ROOT, source)), `${subpath} source ${source}`).toBe(true);
    }
  });

  it('every command the package installs exists and starts with a shebang', () => {
    for (const [name, file] of Object.entries(manifest.bin as Record<string, string>)) {
      const full = join(ROOT, file);
      expect(existsSync(full), `${name} -> ${file}`).toBe(true);
      expect(readFileSync(full, 'utf8').startsWith('#!')).toBe(true);
    }
  });
});
