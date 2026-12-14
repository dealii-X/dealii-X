#!/usr/bin/env node
/** Rebuild the demo through the Platform MCP tools. Only preflight is requested. */
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdtemp, mkdir, readFile, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { parseArgs } from 'node:util'

const { values, positionals } = parseArgs({
  allowPositionals: true,
  options: { platform: { type: 'string' }, python: { type: 'string', default: 'python3' },
    'native-assets': { type: 'string' } },
})
assert.equal(positionals.length, 1, 'Usage: node author-demo.mjs DESTINATION [--platform PATH] [--python PYTHON] [--native-assets PATH]')
const output = resolve(positionals[0])
const platform = resolve(values.platform ?? join(import.meta.dirname, '../../tools/dealiiX-platform'))
const require = createRequire(join(platform, 'package.json'))
const { Client } = require('@modelcontextprotocol/client')
const { StdioClientTransport } = require('@modelcontextprotocol/client/stdio')
const read = async (path) => JSON.parse(await readFile(path, 'utf8'))
const input = await mkdtemp(join(tmpdir(), 'vh-demo-recipe-'))
const profile = join(output, 'backend.config.json')
await mkdir(output, { recursive: true })
execFileSync(values.python, [
  join(import.meta.dirname, 'make_network.py'), input,
  ...(values['native-assets'] ? ['--native-assets', resolve(values['native-assets'])] : []),
], { env: { ...process.env, VH_NETWORK_FILE: 'virtual-human.network.json', PYTHONDONTWRITEBYTECODE: '1' } })
const recipe = await read(join(input, 'virtual-human.network.json'))
const { backend, configuration } = await read(join(input, 'backend.config.json'))
const { Executables, Parameters, ...hosts } = configuration
if (values['native-assets']) {
  for (const [section, key, path] of [
    [hosts, 'runs_directory', 'records'],
    [hosts.Hosts.compute, 'workdir', 'work'],
    [hosts.Hosts.compute, 'rundir', 'stages'],
    [hosts.Hosts.compute, 'visualizer_root', 'stages'],
  ]) section[key].value = section[key].default_value = join(output, path)
}
await writeFile(profile, JSON.stringify({
  backend, configuration: { ...hosts, Executables: {}, Parameters: {} },
}, null, 2) + '\n', { flag: 'wx' })

const admin = new Client({ name: 'virtual-human-configuration', version: '1' })
const workflow = new Client({ name: 'virtual-human-authoring', version: '1' })
const launch = (entry) => new StdioClientTransport({
  command: process.execPath,
  cwd: platform,
  args: [
    join(platform, 'tools/workflow-mcp/src', entry),
    '--backend', values.python,
    '--backend-arg', join(platform, 'tools/orchestrator/orchestrator'),
    '--configuration', profile,
  ],
})
async function call(client, name, args) {
  const reply = await client.callTool({ name, arguments: args })
  const result = reply.structuredContent
  assert.ok(!reply.isError && result && !result.error,
    name + ' ' + JSON.stringify(result ?? reply.content))
  return result
}
let document
async function edit(tool, changes) {
  ;({ document } = await call(workflow, tool, { ...changes, ...(document && { document }) }))
}
async function author(graph, path = []) {
  for (const [key, node] of Object.entries(graph.nodes)) {
    const { id = key, kind, type, workflow: child, inputs, outputs, configuration_exposures,
      ...settings } = node
    if (kind === 'group') {
      await edit('add_workflow_group', { path, id, ...settings })
      await author(child, [...path, id])
      await edit('set_group_ports', { path, id, inputs, outputs })
      continue
    }
    await edit('add_workflow_node', { path, id, type, settings })
    for (const { path: parameter_path, type, choices } of configuration_exposures?.exposures ?? []) {
      await edit('expose_dashboard_input', { node_path: [...path, id], parameter_path, type, choices })
    }
  }
  for (const edge of Object.values(graph.edges))
    await edit('connect_workflow_ports', { path, ...edge })
}
try {
  await admin.connect(launch('orchestrator-admin.ts'))
  for (const [section, definitions] of Object.entries({ Executables, Parameters })) {
    for (const [entry, definition] of Object.entries(definitions)) {
      const current = await call(admin, 'describe_service', { configuration_path: [section] })
      assert.ok(current.configuration_schema, 'The orchestrator publishes a configuration schema')
      const installed = await call(admin, 'register_executable', {
        section_path: [section], entry, definition, configuration_digest: current.configuration_digest,
      })
      assert.equal(installed.result.configuration_applied, true)
    }
  }
  await workflow.connect(launch('server.ts'))
  await author(recipe.workflow)
  await edit('set_workflow_dashboard', { dashboard: recipe.extensions['dealiix.dashboard.v1'] })
  const inspected = await call(workflow, 'inspect_workflow_dashboard', { document })
  assert.equal(inspected.inputs.length, 4)
  const artifacts = new Set(inspected.artifacts.map(({ source }) => JSON.stringify([source.node_path, source.name])))
  for (const { items } of inspected.dashboard.views.dashboard.panels)
    for (const { source } of items)
      if (source) assert.ok(artifacts.has(JSON.stringify([source.node_path, source.name])), source.name)
  const validation = await call(workflow, 'validate_workflow', { document })
  assert.equal(validation.result.valid, true)
  const file = join(output, 'virtual-human.network.json')
  await writeFile(file, JSON.stringify(document, null, 2) + '\n', { flag: 'wx' })
  console.log('Registered five definitions and validated the MCP-authored graph and dashboard:', file)
} finally {
  await Promise.allSettled([workflow.close(), admin.close()])
}
