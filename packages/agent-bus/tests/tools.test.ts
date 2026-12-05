import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import {
  registerTool,
  unregisterTool,
  listTools,
  getTool,
  clearTools,
  buildToolArgv,
  autoDiscoverTools,
  auditToolRegistry,
  type CliTool,
} from '../src/tools.js';
import { runEvent } from '../src/index.js';
import { enqueueEvent, processOneEvent, getEventStatus } from '../src/queue.js';
import { clearPlugins } from '../src/plugins.js';

describe('tool registry', () => {
  beforeEach(() => clearTools());

  it('registers and lists tools', () => {
    const tool: CliTool = { name: 'echo-task', command: 'node', args: ['-e', 'console.log("ok")'] };
    registerTool(tool);
    expect(listTools()).toHaveLength(1);
    expect(listTools()[0].name).toBe('echo-task');
  });

  it('replaces tools with the same name', () => {
    registerTool({ name: 'dup', command: 'node', args: ['a.js'] });
    registerTool({ name: 'dup', command: 'python', args: ['a.py'] });
    expect(listTools()).toHaveLength(1);
    expect(listTools()[0].command).toBe('python');
  });

  it('unregisters a tool', () => {
    registerTool({ name: 'x', command: 'node', args: [] });
    expect(unregisterTool('x')).toBe(true);
    expect(listTools()).toHaveLength(0);
    expect(unregisterTool('x')).toBe(false);
  });

  it('getTool returns registered tool', () => {
    registerTool({ name: 'y', command: 'node', args: ['y.js'] });
    expect(getTool('y')?.command).toBe('node');
    expect(getTool('missing')).toBeUndefined();
  });

  it('buildToolArgv substitutes template variables', () => {
    const tool: CliTool = {
      name: 'runner',
      command: 'node',
      args: ['run.js', '--task', '{task}', '--series', '{seriesId}', '--root', '{repoRoot}'],
    };
    const event = { task: 'hello world', seriesId: 'abc123' };
    const opts = { repoRoot: '/tmp/repo' };
    const { command, args } = buildToolArgv(tool, event, opts, 'run-id-1');
    expect(command).toBe('node');
    expect(args).toContain('hello world');
    expect(args).toContain('abc123');
    expect(args).toContain('/tmp/repo');
  });

  it('buildToolArgv uses run_id as seriesId when event.seriesId is absent', () => {
    const tool: CliTool = { name: 'x', command: 'echo', args: ['{seriesId}'] };
    const { args } = buildToolArgv(tool, { task: 't' }, {}, 'fallback-id');
    expect(args[0]).toBe('fallback-id');
  });

  it('buildToolArgv leaves unknown placeholders intact', () => {
    const tool: CliTool = { name: 'x', command: 'echo', args: ['{unknownVar}'] };
    const { args } = buildToolArgv(tool, { task: 't' }, {}, 'r1');
    expect(args[0]).toBe('{unknownVar}');
  });

  it('autoDiscoverTools skips GeoSeal exec tools that pass task as a command', () => {
    const oldEnv = process.env.SCBE_BUS_TOOLS;
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'agent-bus-tools-autodiscover-'));
    const file = path.join(dir, 'tools.json');
    fs.writeFileSync(
      file,
      JSON.stringify([
        {
          name: 'safe-compile',
          command: 'python',
          args: ['-m', 'src.geoseal_cli', 'compile', '--json', '{task}'],
        },
        {
          name: 'geoseal-exec',
          command: 'python',
          args: ['-m', 'src.geoseal_cli', 'exec', '--json', '--max-tier', 'ALLOW', '--', '{task}'],
        },
      ]),
      'utf8'
    );

    try {
      process.env.SCBE_BUS_TOOLS = file;
      autoDiscoverTools();
      expect(getTool('safe-compile')).toBeDefined();
      expect(getTool('geoseal-exec')).toBeUndefined();
    } finally {
      if (oldEnv === undefined) {
        delete process.env.SCBE_BUS_TOOLS;
      } else {
        process.env.SCBE_BUS_TOOLS = oldEnv;
      }
      fs.rmSync(dir, { recursive: true, force: true });
    }
  });

  it('autoDiscoverTools loads the shipped built-in catalog without unsafe exec entries', () => {
    const oldEnv = process.env.SCBE_BUS_TOOLS;
    delete process.env.SCBE_BUS_TOOLS;

    try {
      autoDiscoverTools();
      expect(listTools().length).toBeGreaterThan(0);
      expect(getTool('research-arxiv')).toBeDefined();
      expect(getTool('geoseal-exec')).toBeUndefined();
    } finally {
      if (oldEnv === undefined) {
        delete process.env.SCBE_BUS_TOOLS;
      } else {
        process.env.SCBE_BUS_TOOLS = oldEnv;
      }
    }
  });

  it('audits tools into patent-facing surfaces and env readiness', () => {
    const oldUsptoKey = process.env.USPTO_ODP_API_KEY;
    delete process.env.USPTO_ODP_API_KEY;
    const audit = auditToolRegistry([
      {
        name: 'geoseal-compile',
        description: 'Compile natural-language intent into a GeoSeal command plan',
        command: 'python',
        args: ['-m', 'src.geoseal_cli', 'compile', '{task}'],
      },
      {
        name: 'research-uspto',
        description: 'Search USPTO patent applications. Requires USPTO_ODP_API_KEY env var.',
        command: 'python',
        args: ['scripts/research_api_bus.py', '--api', 'uspto', '--query', '{task}'],
      },
    ]);
    if (oldUsptoKey === undefined) {
      delete process.env.USPTO_ODP_API_KEY;
    } else {
      process.env.USPTO_ODP_API_KEY = oldUsptoKey;
    }

    expect(audit.schema_version).toBe('scbe.agent_bus.tool_registry_audit.v1');
    expect(audit.tool_count).toBe(2);
    expect(audit.surface_counts['hyperbolic-governance']).toBe(1);
    expect(audit.surface_counts['research-evidence']).toBe(1);
    expect(audit.missing_required_env['research-uspto']).toContain('USPTO_ODP_API_KEY');
  });
});

describe('queue: tool routing', () => {
  let queueRoot: string;

  beforeEach(() => {
    queueRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'agent-bus-tools-test-'));
    process.env.SCBE_BUS_QUEUE_ROOT = queueRoot;
    clearTools();
    clearPlugins();
  });

  afterEach(() => {
    try {
      fs.rmSync(queueRoot, { recursive: true, force: true });
    } catch {
      // tolerate
    }
    delete process.env.SCBE_BUS_QUEUE_ROOT;
  });

  it('blocks tool dispatch when allowToolDispatch is not enabled', async () => {
    registerTool({
      name: 'echo-json',
      command: 'node',
      args: ['-e', 'process.stdout.write(JSON.stringify({ok:true,task:{sha256:null}}))'],
    });

    const runId = enqueueEvent({ task: 'hi', tool: 'echo-json' }, {}, 0);
    await processOneEvent();

    const status = getEventStatus(runId);
    expect(status!.status).toBe('failed');
    expect(status!.result?.stderr_tail).toMatch(/tool dispatch is disabled/);
  });

  it('dispatches to a registered tool and captures stdout', async () => {
    registerTool({
      name: 'echo-json',
      command: 'node',
      args: ['-e', 'process.stdout.write(JSON.stringify({ok:true,task:{sha256:null}}))'],
    });

    const runId = enqueueEvent({ task: 'hi', tool: 'echo-json' }, { allowToolDispatch: true }, 0);
    await processOneEvent({ allowToolDispatch: true });

    const status = getEventStatus(runId);
    expect(status).not.toBeNull();
    expect(status!.status).toBe('completed');
    expect(status!.result?.ok).toBe(true);
  });

  it('returns failed when tool exits with non-zero', async () => {
    registerTool({
      name: 'exit-1',
      command: 'node',
      args: ['-e', 'process.exit(1)'],
    });

    const runId = enqueueEvent({ task: 'fail', tool: 'exit-1' }, { allowToolDispatch: true }, 0);
    await processOneEvent({ allowToolDispatch: true });

    const status = getEventStatus(runId);
    expect(status!.status).toBe('failed');
    expect(status!.result?.ok).toBe(false);
  });

  it('returns failed immediately for unknown tool name', async () => {
    const runId = enqueueEvent(
      { task: 'hi', tool: 'no-such-tool' },
      { allowToolDispatch: true },
      0
    );
    await processOneEvent({ allowToolDispatch: true });

    const status = getEventStatus(runId);
    expect(status!.status).toBe('failed');
    expect(status!.result?.stderr_tail).toMatch(/unknown tool/);
  });

  it('task template variable is passed to tool args', async () => {
    // Tool writes its received args to stdout as JSON so we can assert on them
    registerTool({
      name: 'echo-task',
      command: 'node',
      args: [
        '-e',
        'const t=process.argv[1]; process.stdout.write(JSON.stringify({ok:true,task:{sha256:null,echo:t}}))',
        '{task}',
      ],
    });

    const runId = enqueueEvent(
      { task: 'my-special-task', tool: 'echo-task' },
      { allowToolDispatch: true },
      0
    );
    await processOneEvent({ allowToolDispatch: true });

    const status = getEventStatus(runId);
    expect(status!.status).toBe('completed');
    const resultPayload = status!.result?.result as Record<string, unknown> | null;
    expect((resultPayload?.task as Record<string, unknown>)?.echo).toBe('my-special-task');
  });
});

describe('direct runEvent: tool routing', () => {
  beforeEach(() => {
    clearTools();
    clearPlugins();
  });

  it('dispatches direct events to registered tools', async () => {
    registerTool({
      name: 'direct-echo',
      command: 'node',
      args: [
        '-e',
        'const t=process.argv[1]; process.stdout.write(JSON.stringify({ok:true,echo:t}))',
        '{task}',
      ],
    });

    const refused = await runEvent({ task: 'direct-task', tool: 'direct-echo' });
    expect(refused.reason).toBe('tool_dispatch_disabled');
    const result = await runEvent(
      { task: 'direct-task', tool: 'direct-echo' },
      { allowToolDispatch: true }
    );

    expect(result.ok).toBe(true);
    expect(result.exit_code).toBe(0);
    const payload = result.result as Record<string, unknown>;
    expect(payload.tool).toBe('direct-echo');
    expect((payload.parsed as Record<string, unknown>).echo).toBe('direct-task');
  });

  it('fails direct events with unknown tools without falling through to Python agentbus', async () => {
    const result = await runEvent(
      { task: 'direct-task', tool: 'missing-tool' },
      { allowToolDispatch: true }
    );

    expect(result.ok).toBe(false);
    expect(result.exit_code).toBeNull();
    expect(result.stderr_tail).toMatch(/unknown tool/);
  });

  it('accepts no-tool events without a source checkout or Python', async () => {
    const emptyRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'agent-bus-installed-'));
    try {
      const result = await runEvent(
        { task: 'Summarize the changed training files.', taskType: 'review' },
        { repoRoot: emptyRoot, python: 'definitely-not-installed-python' }
      );

      expect(result.ok).toBe(true);
      expect(result.receipt_id).toMatch(/^evt_[a-f0-9]{24}$/);
      expect(result.event.task_sha256).toMatch(/^[a-f0-9]{64}$/);
      expect((result.result as Record<string, unknown>).status).toBe('accepted');
    } finally {
      fs.rmSync(emptyRoot, { recursive: true, force: true });
    }
  });

  it('refuses raw operation commands unless they name a registered tool', async () => {
    const result = await runEvent({ task: 'run this', operationCommand: 'echo unsafe' });

    expect(result.ok).toBe(false);
    expect(result.exit_code).toBe(403);
    expect(result.reason).toBe('operation_command_requires_registered_tool');
    expect(JSON.stringify(result.result)).not.toContain('echo unsafe');
  });
});
