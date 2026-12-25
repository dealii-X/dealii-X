// Run the same link resolution, editor import and dashboard checks as Coral.
const assert = require('node:assert/strict')
const { execFileSync } = require('node:child_process')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

const coral = path.resolve(process.argv[2] || path.join(__dirname, '../../tools/coral'))
const directory = path.join(__dirname, 'networks')
const { validator } = require(path.join(coral, 'test_files/conformance/schemas.cjs'))
const validateWorkflow = validator('workflow-v1')
const validateDashboard = validator('dashboard-v1')
const dashboardKey = 'dealiix.dashboard.v1'

function check(document) {
  assert.ok(validateWorkflow(document), JSON.stringify(validateWorkflow.errors))
  const layout = document.extensions?.[dashboardKey]
  if (layout) assert.ok(validateDashboard(layout), JSON.stringify(validateDashboard.errors))
  return document
}

async function verify(tmp) {
  execFileSync(path.join(__dirname, 'fetch-demo-media.sh'), ['--verify-only'], { stdio: 'inherit' })
  // Bundle the TypeScript entry points with Coral's own build dependency.
  const bundle = path.join(tmp, 'editor.cjs')
  require(path.join(coral, 'node_modules/esbuild')).buildSync({
    stdin: {
      resolveDir: coral,
      contents: [
        'electron/utils/linkedWorkflows.ts', 'protocol/workflow.mjs', 'protocol/linkedWorkflows.ts',
        'src/lib/dashboard/layout.ts', 'src/lib/dashboard/templates.ts',
        'src/lib/dashboard/references.ts',
      ].map(file => `export * from './${file}'`).join('\n'),
    },
    platform: 'node', bundle: true, outfile: bundle,
  })
  const editor = require(bundle)
  const read = file => {
    const document = JSON.parse(fs.readFileSync(file, 'utf8'))
    editor.assertCurrentPortFormat(document)
    return check(document)
  }
  const native = JSON.parse(fs.readFileSync(path.join(__dirname, 'brain-coral.network.json'), 'utf8'))
  editor.assertCurrentPortFormat(native)
  const validateNative = validator('network')
  assert.ok(validateNative(native), JSON.stringify(validateNative.errors))
  console.log('brain-coral.network.json validated against the native network schema')

  const master = path.join(directory, 'virtual-human-explicit-pipelines.network.json')
  const files = Object.values(read(master).workflow.nodes)
    .filter(node => node.link).map(node => path.resolve(directory, node.link.path))
  const children = path.join(directory, 'explicit-pipelines')
  const organs = fs.readdirSync(children).filter(name => name.endsWith('.network.json'))
  assert.equal(files.length, 8)
  assert.deepEqual([...files].sort(), organs.map(name => path.join(children, name)).sort())
  const dashboards = new Set([...files, master])
  files.push(master)
  for (const mode of ['demo', 'paper']) {
    const file = path.join(directory, `virtual-human-${mode}.network.json`)
    const output = path.join(tmp, mode)
    execFileSync('python3', ['-B', path.join(__dirname, 'make_network.py'), output,
      ...(mode === 'paper' ? ['--paper-replay'] : [])], {
      env: { ...process.env, VH_NETWORK_FILE: path.basename(file) },
    })
    assert.deepEqual(read(file), read(path.join(output, path.basename(file))), file)
    files.push(file)
  }
  files.push(path.join(__dirname, 'coral-examples.json'))
  for (const file of files) {
    const origin = { directory: path.dirname(file), fileName: path.basename(file) }
    const original = read(file)
    const source = await editor.resolveWorkflowLinks(original, origin, check)
    const definitions = editor.editorDefinitions(source, {})
    const opened = editor.openWorkflow(source, definitions, true).network
    const before = editor.flattenGroups(opened.workflow, definitions)
    const saved = editor.saveWorkflow({ ...opened, [editor.editorSource]: source }, definitions)
    saved.workflow = editor.compactWorkflow(saved.workflow, link => link.path)
    if (original.backend_configuration) saved.backend_configuration = original.backend_configuration

    // Children precede their master so the second import reads the saved copies.
    const copy = path.join(tmp, 'saved', path.relative(__dirname, file))
    fs.mkdirSync(path.dirname(copy), { recursive: true })
    fs.writeFileSync(copy, JSON.stringify(saved))
    const snapshot = read(copy)
    assert.equal(snapshot.registry, original.registry, origin.fileName)
    assert.deepEqual(snapshot.workflow, original.workflow, origin.fileName)
    assert.deepEqual(snapshot.extensions, original.extensions, origin.fileName)
    const document = await editor.resolveWorkflowLinks(snapshot, {
      directory: path.dirname(copy), fileName: origin.fileName,
    }, check)
    const registry = editor.editorDefinitions(document, {})
    const { network } = editor.openWorkflow(document, registry, true)
    const graph = editor.flattenGroups(network.workflow, registry)
    assert.deepEqual(graph.edges, before.edges, origin.fileName)
    assert.deepEqual(Object.keys(graph.nodes), Object.keys(before.nodes), origin.fileName)
    const execution = editor.executionWorkflow(document)
    editor.assertCurrentPortFormat(execution)
    check(execution)
    const dashboard = document.extensions?.[dashboardKey]
    if (dashboards.has(file)) assert.ok(dashboard, file)
    if (dashboard) {
      const templates = editor.subnetworkDashboardTemplates(network.workflow.nodes)
      if (file === master) assert.equal(templates.length, 8)
      const layout = editor.mountLinkedDashboardViews(dashboard, templates, () => [])
      assert.equal(editor.dashboardLayoutError(layout), undefined)
      assert.deepEqual(editor.dashboardReferenceDiagnostics(layout, network, type => registry[type]), [])
      for (const view of Object.values(dashboard.views)) {
        for (const item of view.panels.flatMap(panel => panel.items)) {
          if (['local_csv_plot', 'local_video'].includes(item.kind)) {
            const media = path.resolve(origin.directory, item.path)
            assert.ok(fs.statSync(media).size > 0, media)
          }
        }
      }
    }
    console.log(origin.fileName, Object.keys(graph.nodes).length, 'nodes,', Object.keys(graph.edges).length, 'edges')
  }
}

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vh-networks-'))
verify(tmp).finally(() => fs.rmSync(tmp, { recursive: true, force: true }))
