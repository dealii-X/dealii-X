#!/usr/bin/env node
// Start with an empty desktop. Build via palette, sockets and configuration dialogs.
// The driver reads the generated reference for expectations and never writes a workflow.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { createRequire } = require('node:module')
const { execFileSync } = require('node:child_process')

async function main() {
  const desktop = path.resolve(process.env.DEALIIX_FRONTEND || path.join(__dirname, '../../tools/dealiiX-platform'))
  const deps = createRequire(path.join(desktop, 'package.json'))
  const { _electron, expect } = deps('@playwright/test')
  const trial = fs.mkdtempSync(path.join(os.tmpdir(), 'vh-simple-electron-'))
  console.log('Electron artifacts:', trial)
  const saved = path.join(trial, 'authored.network.json')
  const profile = path.join(trial, 'backend.config.json')
  const python = process.env.PYTHON || 'python3'
  const orchestrator = path.join(desktop, 'tools/orchestrator/orchestrator')
  execFileSync(python, [path.join(__dirname, 'make_network.py'), trial, '--native-assets', trial], {
    env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1', VH_NETWORK_FILE: 'virtual-human.network.json' },
  })
  const read = (file) => JSON.parse(fs.readFileSync(file, 'utf8'))
  const reference = read(path.join(trial, 'virtual-human.network.json'))
  const preset = path.join(trial, 'virtual-human-backend-settings.json')
  fs.renameSync(profile, preset)
  const base = read(preset)
  fs.writeFileSync(profile, JSON.stringify({
    ...base,
    configuration: { ...base.configuration, Executables: {}, Parameters: {} },
  }))
  const binary = process.env.ELECTRON_BINARY || deps('electron')
  const app = await _electron.launch({
    executablePath: binary,
    cwd: desktop,
    args: [desktop, '--no-sandbox', '--disable-renderer-backgrounding', '--disable-background-timer-throttling'],
    env: {
      ...process.env, E2E_TEST: '1', ELECTRON_USERDATA: path.join(trial, 'userdata'),
      DEALIIX_BACKEND_COMMAND: JSON.stringify([python, orchestrator]),
      DEALIIX_CONFIGURATION: profile,
    },
  })
  const page = await app.firstWindow()
  try {
    page.setDefaultTimeout(7500)
    page.on('pageerror', (error) => console.error(error))
    await app.evaluate(({ BrowserWindow, dialog }, { saved, preset }) => {
      BrowserWindow.getAllWindows()[0].setContentSize(1440, 900)
      dialog.showSaveDialog = async () => ({ canceled: false, filePath: saved })
      dialog.showOpenDialog = async (_window, options) => ({
        canceled: false, filePaths: [options?.title === 'Import backend settings' ? preset : saved],
      })
    }, { saved, preset })
    const nodes = page.locator('.svelte-flow__node')
    const edges = page.locator('.svelte-flow__edge')
    const nodeById = (id) => nodes.and(page.locator('[data-id="' + id + '"]'))
    const button = (name) => page.getByRole('button', { name, exact: true })
    const side = page.getByTestId('sidebar')
    const search = side.getByPlaceholder('Filter by type...')
    const ids = () => nodes.evaluateAll((items) => items.map((el) => el.dataset.id))
    const added = async (before) => {
      await expect.poll(async () => (await ids()).filter((id) => !before.includes(id)).length).toBe(1)
      return (await ids()).find((id) => !before.includes(id))
    }
    const menu = async (title, action) => {
      await page.getByTitle(title, { exact: true }).click()
      await page.getByRole('menu').getByRole('button', { name: action, exact: true }).click()
    }
    await expect(nodes).toHaveCount(0)
    await menu('Settings', 'Backend Settings')
    const backendSettings = page.locator('#settings-modal')
    await backendSettings.getByRole('button', { name: 'Import from file', exact: true }).click()
    await backendSettings.getByRole('button', { name: 'Save', exact: true }).click()
    await expect.poll(() => Object.keys(read(profile).configuration.Executables)).toHaveLength(4)
    await expect(backendSettings.getByRole('button', { name: 'Save', exact: true })).toBeHidden()
    await page.getByTitle('Switch between fixed and collapsible menu').click()
    await side.hover()
    const live = await page.evaluate(async () => {
      const reply = await window.electron.workflow.exchange({ version: 1, operation: 'describe' })
      if (!reply.result) throw new Error(JSON.stringify(reply))
      return reply.result
    })

    async function drop(spec, index) {
      await side.hover()
      await search.fill(spec.type)
      const tile = side.getByTestId('sidebar-node')
      await expect(tile).toHaveCount(1)
      const before = await ids()
      const transfer = await page.evaluateHandle(() => new DataTransfer())
      const coordinates = { clientX: 310 + index % 3 * 320, clientY: 130 + Math.floor(index / 3) * 235 }
      try {
        await tile.dispatchEvent('dragstart', { dataTransfer: transfer })
        await page.locator('.svelte-flow__pane').dispatchEvent('drop', {
          dataTransfer: transfer, ...coordinates,
        })
      } finally {
        await transfer.dispose()
      }
      const id = await added(before)
      const block = nodeById(id)
      await block.getByTitle('Edit name').dispatchEvent('click')
      const name = page.getByRole('textbox', { name: 'Network node name' })
      await name.fill(spec.name)
      await name.press('Enter')
      await expect(name).toBeHidden()
      return id
    }

    async function configure(spec, block) {
      if (!spec.configuration) return
      await block.getByTitle('Configure node', { exact: true }).dispatchEvent('click')
      const modal = page.locator('#node-configuration-modal')
      await expect(modal.getByRole('heading', { name: /Node configuration/ })).toBeVisible()
      await expect(modal.getByText('Loading configuration…')).toBeHidden()
      const fields = spec.configuration.parameters ?? spec.configuration
      for (const [key, value] of Object.entries(fields)) {
        const field = modal.getByLabel(key, { exact: true })
        await expect(field).toBeAttached()
        const [tag, type] = await field.evaluate((el) => [el.tagName, el.type])
        if (type === 'checkbox') {
          if (await field.isChecked() !== value) await field.evaluate((el) => el.click())
        } else if (tag === 'SELECT') await field.selectOption(String(value))
        else await field.fill(String(value))
      }
      for (const { path: [, key] } of spec.configuration_exposures?.exposures ?? []) {
        const input = modal.getByRole('checkbox', { name: 'Expose ' + key + ' as input', exact: true })
        await input.evaluate((el) => el.click())
        await expect(input).toBeChecked()
      }
      await modal.getByRole('button', { name: 'Save', exact: true }).click()
      await expect(modal.getByRole('heading', { name: /Node configuration/ })).toBeHidden()
    }

    function handle(item, direction, port) {
      const names = item.ports?.[direction] ?? Object.keys(live[item.spec.type][direction])
      const index = names.indexOf(port)
      assert.ok(index >= 0, 'Unknown port ' + item.spec.name + ' / ' + port)
      return nodeById(item.id).locator('[data-handleid="' + direction.slice(0, -1) + '-' + index + '"]')
    }

    async function build(graph) {
      const items = new Map()
      for (const [index, spec] of Object.values(graph.nodes).entries()) {
        if (spec.kind !== 'group') {
          const id = await drop(spec, index)
          await configure(spec, nodeById(id))
          items.set(spec.id, { id, spec })
          continue
        }
        const before = await ids()
        await button('Add empty group').click()
        const name = page.locator('#network-node-name-input')
        await name.fill(spec.name)
        await name.press('Enter')
        const id = await added(before)
        const block = nodeById(id)
        await block.getByTitle('Open subnetwork').dispatchEvent('click')
        await expect(nodes).toHaveCount(0)
        const children = await build(spec.workflow)
        const exposed = { inputs: {}, outputs: {} }
        for (const direction of ['inputs', 'outputs']) {
          for (const [key, endpoint] of Object.entries(spec[direction])) {
            const child = children.get(endpoint.node)
            const mark = handle(child, direction, endpoint.port)
            const title = await mark.getAttribute('title')
            const port = title?.split('\n').find((line) => line.startsWith('ID: '))?.slice(4)
            assert.ok(port, 'Missing stable port ID for ' + endpoint.port)
            await mark.dispatchEvent('dblclick')
            await expect(mark).toHaveClass(/group-port-exposed/)
            exposed[direction][key] = { node: child.id, port }
          }
        }
        await button('Back').click()
        await block.getByTitle('Show node definition').dispatchEvent('click')
        const info = block.locator('.node-info-modal:visible pre')
        const current = JSON.parse(await info.innerText())
        await block.locator('.modal-backdrop:has(.node-info-modal) .close').dispatchEvent('click')
        const ports = {}
        for (const direction of ['inputs', 'outputs']) {
          ports[direction] = current.group_bindings[direction].map((binding) => {
            const entry = Object.entries(exposed[direction]).find(([, ep]) =>
              ep.node === String(binding.node) && ep.port === binding.port)
            assert.ok(entry, 'Unexpected exposed port ' + JSON.stringify(binding))
            return entry[0]
          })
        }
        items.set(spec.id, { id, spec, ports })
      }
      for (const edge of Object.values(graph.edges)) {
        const count = await edges.count()
        for (const [side, direction] of [['source', 'outputs'], ['target', 'inputs']]) {
          const end = edge[side]
          await handle(items.get(end.node), direction, end.port).dispatchEvent('click')
        }
        await expect(edges).toHaveCount(count + 1)
      }
      return items
    }

    const canvas = await build(reference.workflow)
    await expect(nodes).toHaveCount(5)
    await menu('Layout', 'Elastic layout')
    await menu('Import / Export', 'Save')
    await expect.poll(() => fs.existsSync(saved)).toBe(true)
    const authored = read(saved)
    const validation = execFileSync(python, [orchestrator, '--configuration', profile, 'validate', saved], { encoding: 'utf8' })
    assert.deepEqual(JSON.parse(validation), { valid: true })
    assert.equal(Object.keys(authored.workflow.edges).length, 6)

    await button('Configure dashboard').click()
    const palette = page.getByRole('complementary', { name: 'Dashboard palette' })
    const placement = page.locator('#dashboard-item-settings')
    const panels = page.locator('[data-panel]')
    const choose = async (kind, panel, file) => {
      await palette.getByRole('button', { name: kind, exact: true }).click()
      if (panel) await placement.locator('select').first().selectOption({ label: panel })
      if (file) {
        const outputs = placement.getByLabel('Artifact output')
        const options = await outputs.locator('option').allTextContents()
        const match = options.find((label) => label.startsWith(panel + ' / ') && label.endsWith(' / ' + file))
        assert.ok(match, file + ' missing from the dashboard picker')
        await outputs.selectOption({ label: match })
      }
      await placement.getByRole('button', { name: 'Add item', exact: true }).click()
    }
    const rename = async (title) => {
      const panel = panels.last()
      await panel.getByTitle('Edit panel', { exact: true }).click()
      await page.getByLabel('Panel title').fill(title)
      await button('Save changes').click()
      await expect(panel.getByRole('heading', { name: title, exact: true })).toBeVisible()
    }
    while (await panels.count()) {
      const count = await panels.count()
      await panels.first().getByTitle('Delete panel', { exact: true }).click()
      await expect(panels).toHaveCount(count - 1)
    }
    for (const panel of reference.extensions['dealiix.dashboard.v1'].views.dashboard.panels) {
      const count = await panels.count()
      await palette.getByRole('button', { name: 'Panel', exact: true }).click()
      await expect(panels).toHaveCount(count + 1)
      await rename(panel.label)
      for (const item of panel.items) {
        const kind = { inputs: 'Exposed inputs', run_controls: 'Run controls',
          run_status: 'Run status', open_artifact: 'Open result' }[item.kind]
        await choose(kind, panel.label, item.source?.name)
      }
    }
    await button('Save dashboard').click()
    await expect.poll(() => Boolean(read(saved).extensions?.['dealiix.dashboard.v1'])).toBe(true)
    const dashboard = read(saved).extensions['dealiix.dashboard.v1']
    assert.equal(dashboard.views[dashboard.default_view].panels.length, 6)
    const resultItems = dashboard.views[dashboard.default_view].panels.flatMap((panel) => panel.items)
    const expectedPanels = reference.extensions['dealiix.dashboard.v1'].views.dashboard.panels
    for (const [index, panel] of dashboard.views[dashboard.default_view].panels.entries()) {
      assert.equal(panel.label, expectedPanels[index].label)
      assert.deepEqual(panel.items.map((item) => [item.kind, item.source?.name]),
        expectedPanels[index].items.map((item) => [item.kind, item.source?.name]))
    }
    assert.equal(resultItems.filter((item) => item.source).length, 8)
    await button('Back to editor').click()
    await menu('Import / Export', 'Import Graph')
    await expect(nodes).toHaveCount(canvas.size)
    console.log('Authored and preflight-validated five root nodes, two shared files, and six dashboard panels:', saved)
  } catch (error) {
    fs.writeFileSync(path.join(trial, 'screen.txt'), await page.locator('body').innerText())
    await page.screenshot({path: path.join(trial, 'screen.png')}).catch(() => {})
    throw error
  } finally {
    await app.close()
  }
}

main().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
