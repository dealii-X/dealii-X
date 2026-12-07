#!/usr/bin/env node
// Exercise the installed Electron editor with its real Virtual Human backend.
// The reference is read only by the driver. Only the newly saved file can be opened.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { isDeepStrictEqual } = require('node:util')
const { createRequire } = require('node:module')
const { execFileSync } = require('node:child_process')

const state = path.resolve(__dirname, '../../.dealiix-tutorial')
const desktop = path.resolve(process.env.DEALIIX_FRONTEND || path.join(__dirname, '../../tools/dealiiX-platform'))
const configuration = path.join(state, 'shared-data/virtual-human/backend.config.json')
const deps = createRequire(path.join(desktop, 'package.json'))
const { _electron, expect } = deps('@playwright/test')
const entries = (obj) => Object.entries(obj || {})
const scalar = (v) => (typeof v === 'object' && v !== null && 'value' in v ? v.value : v)

// A saved path or alias identifies the file role. Its endpoint ID is local to the node.
function fileRole(entry) {
  return typeof entry === 'string' ? { path: entry }
    : 'path' in entry ? { path: entry.path } : { id: entry.id }
}

function fileIndex(node, direction, port) {
  return (node[`file_${direction}`] ?? []).findIndex((entry, i) =>
    (entry.port_id ?? `${direction.slice(0, -1)}-file-${i + 1}`) === port)
}

async function main() {
  const parent = path.join(state, 'authoring-e2e')
  fs.mkdirSync(parent, { recursive: true })
  const trial = fs.mkdtempSync(path.join(parent, 'run-'))
  const saved = path.join(trial, 'authored.network.json')
  console.log('Artifacts:', trial)
  // Reuse host names from the active profile without touching the user's graph.
  fs.copyFileSync(configuration, path.join(trial, 'backend.config.json'))
  execFileSync(process.env.PYTHON || 'python3', [path.join(__dirname, 'make_network.py'), trial], {
    env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' },
  })
  const reference = JSON.parse(fs.readFileSync(path.join(trial, 'virtual-human.network.json')))
  const app = await _electron.launch({
    cwd: desktop,
    args: [desktop, '--no-sandbox', '--disable-renderer-backgrounding', '--disable-background-timer-throttling', '--disable-backgrounding-occluded-windows'],
    executablePath: deps('electron'),
    env: {
      ...process.env,
      E2E_TEST: '1',
      ELECTRON_USERDATA: path.join(trial, 'userdata'),
      DEALIIX_BACKEND_COMMAND: process.env.DEALIIX_BACKEND_COMMAND || JSON.stringify([path.join(__dirname, 'electron-backend.sh')]),
      DEALIIX_CONFIGURATION: configuration,
    },
  })
  const issues = []
  const issue = (node, field, reason) => {
    issues.push({ node, field, reason })
    fs.writeFileSync(path.join(trial, 'report.json'), JSON.stringify(issues, null, 2))
  }
  const page = await app.firstWindow()
  try {
    page.on('pageerror', (err) => console.error('Renderer:', err.stack))
    page.setDefaultTimeout(7500)
    await app.evaluate(({ BrowserWindow, dialog }, file) => {
      BrowserWindow.getAllWindows()[0].setContentSize(1440, 900)
      dialog.showSaveDialog = async () => ({ canceled: false, filePath: file })
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [file] })
    }, saved)
    const nodes = page.locator('.svelte-flow__node')
    const edges = page.locator('.svelte-flow__edge')
    const side = page.getByTestId('sidebar')
    const search = side.getByPlaceholder('Filter by type...')
    const button = (name) => page.getByRole('button', { name, exact: true })
    const nodeById = (id) => nodes.and(page.locator(`[data-id="${id}"]`))
    const getIds = () => nodes.evaluateAll((items) => items.map((el) => el.dataset.id))
    const nextNode = async (before) => {
      await expect.poll(async () => (await getIds()).filter((id) => !before.has(id)).length).toBe(1)
      return (await getIds()).find((id) => !before.has(id))
    }
    await expect(nodes).toHaveCount(0)
    await page.getByTitle('Switch between fixed and collapsible menu').click()
    await side.hover()
    await search.fill('orchestrator::RunPythonScript')
    await expect(side.getByTestId('sidebar-node')).toHaveCount(1, { timeout: 180000 })

    const live = await page.evaluate(async () => {
      const description = await window.electron.workflow.exchange({ version: 1, operation: 'describe' })
      if (!description.result) throw new Error('Configured backend registry unavailable')
      return description.result
    })
    async function drop(node, label, index, definitions = live) {
      await side.hover()
      await search.fill(node.type)
      let tiles = side.locator('.node-group [data-testid=sidebar-node]')
      if (['std::string', 'unsigned int', 'double', 'int', 'bool'].includes(node.type))
        tiles = tiles.and(page.locator('[data-node-type=elementary_constructor]'))
      // Waiting for the exact filtered list prevents using a tile from the previous search.
      await expect(search).toHaveValue(node.type)
      await side.evaluate(async (el) => {
        await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))
        await Promise.allSettled(
          el
            .getAnimations({ subtree: true })
            .filter((a) => a.effect?.getTiming().iterations !== Infinity)
            .map((a) => a.finished),
        )
      })
      if ((await tiles.count()) > 1 && definitions[node.type]) {
        const { node_type, display_name } = definitions[node.type]
        const typed = tiles.and(page.locator(`[data-node-type="${node_type}"]`))
        if (await typed.count()) tiles = typed
        const short = node.type.split('::').at(-1).replace(/<.*$/, '')
        for (const name of [display_name, node.type, short].filter(Boolean)) {
          const exact = tiles.filter({ has: page.getByText(name, { exact: true }) })
          if ((await exact.count()) === 1) {
            tiles = exact
            break
          }
        }
      }
      const labels = await tiles.allTextContents()
      if (labels.length !== 1) {
        issue(
          label,
          'palette',
          `Search for ${node.type} returned ${labels.length} tiles: ${labels.join(', ')}`,
        )
        return
      }
      const before = new Set(await getIds())
      const dt = await page.evaluateHandle(() => new DataTransfer())
      const point = { clientX: 255 + (index % 4) * 295, clientY: 105 + (Math.floor(index / 4) % 4) * 155 }
      try {
        await tiles.first().dispatchEvent('dragstart', { dataTransfer: dt })
        const pane = page.locator('.svelte-flow__pane')
        await pane.dispatchEvent('dragover', { dataTransfer: dt, ...point })
        await pane.dispatchEvent('drop', { dataTransfer: dt, ...point })
        await tiles.first().dispatchEvent('dragend', { dataTransfer: dt })
      } finally {
        await dt.dispose()
      }
      const id = await nextNode(before)
      await elastic()
      const block = nodeById(id)
      const variant = block.getByRole('combobox', { name: 'Choose variant' })
      if (
        (await variant.count()) &&
        (await variant.locator('option').evaluateAll((opts) => opts.map((opt) => opt.value))).includes(
          node.type,
        )
      )
        await variant.selectOption(node.type)
      if (node.name && node.kind !== 'delegated') {
        await block.getByTitle('Edit name').dispatchEvent('click')
        const input = page.getByRole('textbox', { name: 'Network node name' })
        await input.fill(node.name)
        await input.press('Enter')
        await expect(input).toBeHidden()
      }
      return id
    }

    async function setField(label, key, value, section = page.locator('.parameters-view')) {
      const leaf = section
        .locator('.param-leaf')
        .filter({ has: page.getByText(key, { exact: true }) })
        .first()
      const field = leaf.locator('label select, label input').first()
      if (!(await field.count())) {
        issue(label, key, 'No field in node configuration')
        return
      }
      if (await field.isDisabled()) {
        issue(label, key, 'Node configuration field is read-only')
        return
      }
      const tag = await field.evaluate((el) => [el.tagName, el.type])
      if (tag[1] === 'checkbox') {
        if ((await field.isChecked()) !== (String(value) === 'true')) await field.evaluate((el) => el.click())
      } else if (tag[0] === 'SELECT') {
        if (
          await field
            .locator('option')
            .evaluateAll((opts) => opts.map((opt) => opt.value))
            .then((opts) => opts.includes(String(value)))
        )
          await field.selectOption(String(value))
        else issue(label, key, `Missing choice ${value}`)
      } else await field.fill(String(value))
    }

    async function editChoices(panel, choices, value) {
      const fields = panel.getByRole('textbox', { name: /^Choice [0-9]+$/ })
      while (await fields.count() < choices.length)
        await panel.getByRole('button', { name: 'Add choice' }).click()
      while (await fields.count() > choices.length)
        await panel.getByRole('button', { name: 'Remove', exact: true }).last().click()
      for (const [index, choice] of choices.entries()) await fields.nth(index).fill(choice)
      await panel.getByRole('combobox', { name: /^Selected value/ }).selectOption(String(value))
    }

    async function configure(node, id, label) {
      const block = nodeById(id)
      const gear = block.getByTitle('Configure node', { exact: true })
      const hasGear = (await gear.count()) && (await gear.isEnabled())
      if (node.choices && !hasGear) {
        const choices = await block.locator('select.output-choice option').allTextContents()
        if (JSON.stringify(choices) !== JSON.stringify(node.choices))
          issue(
            label,
            'choices',
            `Canvas offers ${choices.join(' | ')}. Required: ${node.choices.join(' | ')}`,
          )
      }
      if (
        hasGear &&
        (node.configuration ||
          node.file_inputs ||
          node.file_outputs ||
          node.choices ||
          node.value !== undefined)
      ) {
        await gear.dispatchEvent('click')
        await expect(button('Back to graph')).toBeVisible()
        await expect(page.getByText('Resolving connected files…', { exact: true })).toBeHidden({ timeout: 180000 })
        if (!node.choices && node.value !== undefined) {
          // A new child literal initially forwards its input to the delegated
          // parent. Keep fixed values inside CORAL by turning off that exposure.
          const expose = page.getByRole('checkbox', { name: 'Expose value as input', exact: true })
          if ((await expose.count()) && (await expose.isChecked())) {
            await expose.evaluate((el) => el.click())
            await button('Save').click()
            await button('Back to graph').click()
            await gear.dispatchEvent('click')
          }
          await setField(label, 'value', node.value)
        }
        if (node.choices) {
          await editChoices(page.locator('.editor-content'), node.choices, node.value)
        }
        for (const [key, value] of entries(node.configuration)) {
          if (key !== 'parameters') {
            await setField(label, key, value)
            continue
          }
          for (const [param, raw] of entries(value)) {
            const section = page
              .locator('.parameters-view details')
              .filter({ has: page.locator('summary', { hasText: /^parameters/ }) })
              .first()
            const add = section.getByRole('button', { name: 'Add parameter', exact: true }).first()
            if (
              (await section.count()) &&
              !(await section.getByLabel(param, { exact: true }).count()) &&
              (await add.count())
            ) {
              await add.click()
              await page.getByRole('textbox', { name: 'Parameter name' }).fill(param)
              await button('Add').click()
            }
            const selection = node.configuration_exposures?.exposures.find(
              exp => exp.type === 'selection' && exp.input && exp.path.join('.') === `parameters.${param}`)
            if (selection) {
              await section.getByRole('button', { name: `Configure selection input for ${param}`, exact: true }).click()
              const modal = page.locator('.modal-content').filter({ has: page.getByRole('heading', { name: 'Configure selection input' }) })
              await editChoices(modal, selection.choices, raw)
              await modal.getByRole('button', { name: 'Apply selection' }).click()
              await expect(modal).toBeHidden()
            } else await setField(label, param, raw, section)
          }
        }
        for (const direction of ['input', 'output']) {
          for (const f of node[`file_${direction}s`] || []) {
            const name = typeof f === 'string' ? f : f.path ?? f.id
            const box = page.getByRole('textbox', { name: `New file ${direction} name` })
            if (await box.count()) {
              const alreadyDeclared = page.getByRole('region', {name:'File ports'}).getByText(name, {exact:true})
              if (await alreadyDeclared.count()) continue
              await box.fill(name)
              await button(`Add file ${direction}`).click()
            } else issue(label, `file_${direction}s`, `No editor for ${name}`)
          }
        }
        for (const exp of node.configuration_exposures?.exposures || []) {
          for (const direction of ['input', 'output']) {
            if (!exp[direction]) continue
            const check = page.getByRole('checkbox', {
              name: `Expose ${exp.path.at(-1)} as ${direction}`,
              exact: true,
            })
            if (await check.count()) {
              if (!(await check.isChecked())) await check.evaluate((el) => el.click())
            } else issue(label, 'configuration_exposures', `No ${direction} switch for ${exp.path.join('.')}`)
          }
        }
        if (node.run_when) {
          const enabled = page.getByRole('checkbox', { name: 'Only run when', exact: true })
          const field = page.getByLabel('Condition parameter', { exact: true })
          const value = page.getByLabel('Condition value', { exact: true })
          const choose = async () => {
            await enabled.check()
            await field.selectOption(JSON.stringify(node.run_when.path))
          }
          const reopen = async () => {
            await button('Save').click()
            await button('Back to graph').click()
            await gear.dispatchEvent('click')
          }
          await expect(enabled).not.toBeChecked()
          await choose()
          if (node.run_when.equals === 'pilot') {
            await value.selectOption('full run')
            await reopen()
            await expect(value).toHaveValue('full run')
            await value.selectOption('pilot')
            await reopen()
            await expect(value).toHaveValue('pilot')
            await enabled.uncheck()
            await reopen()
            await expect(enabled).not.toBeChecked()
            await choose()
          }
          await value.selectOption(node.run_when.equals)
        }
        await button('Save').click()
        await button('Back to graph').click()
      } else if (Object.keys(node.configuration || {}).length && !hasGear) {
        issue(label, 'configuration', 'Node has no configuration editor')
      }
      if (node.value !== undefined && !node.choices && !hasGear) {
        const value = block.locator('input:not([type=checkbox])').first()
        if ((await value.count()) && (await value.isEditable())) {
          await value.fill(String(node.value))
          await value.press('Tab')
        } else issue(label, 'value', 'No editable literal')
      }
    }

    async function menu(title, action) {
      await page.getByTitle(title, { exact: true }).click()
      await page.getByRole('menu').getByRole('button', { name: action, exact: true }).click()
    }

    async function elastic() {
      const layout = page.getByTitle('Layout', { exact: true })
      await menu('Layout', 'Elastic layout')
      // The menu closes on selection. Its item stays disabled until placement and fitView finish.
      await layout.click()
      await expect(
        page.getByRole('menu').getByRole('button', { name: 'Elastic layout', exact: true }),
      ).toBeEnabled({ timeout: 60000 })
      await layout.click()
    }

    function fileHandle(item, port, direction, registry) {
      const prefix = direction.slice(0, -1)
      if (port.startsWith('parameter-')) return port
      if (item.ports) return item.ports[direction][port]
      const files = item.spec[`file_${direction}`] || []
      const index = fileIndex(item.spec, direction, port)
      if (index >= 0) {
        const { path, id } = fileRole(files[index])
        const label = path ?? id
        if (!label) return
        return nodeById(item.id)
          .locator('.port-label')
          .filter({
            has: page.getByText(`${prefix === 'input' ? 'Input' : 'Output'} file ${index + 1} · ${label}`, {
              exact: true,
            }),
          })
          .locator('[data-handleid]')
          .getAttribute('data-handleid', { timeout: 300 })
          .catch(() => undefined)
      }
      const fixed = Object.keys(registry[item.spec.type]?.[direction] || {}).indexOf(port)
      return fixed < 0 ? undefined : prefix + '-' + fixed
    }

    async function wire(edge, items, registry, prefix) {
      const handles = []
      for (const [side, direction] of [
        ['source', 'outputs'],
        ['target', 'inputs'],
      ]) {
        const endpoint = edge[side]
        const item = items.get(String(endpoint.node))
        const id = item?.id && (await fileHandle(item, endpoint.port, direction, registry))
        const socket = id && nodeById(item.id).locator(`[data-handleid="${id}"]`)
        if (!socket || !(await socket.count())) {
          issue(
            item?.label || prefix,
            endpoint.port,
            'Port unavailable while connecting ' + JSON.stringify(edge),
          )
          return
        }
        handles.push(socket)
      }
      const count = await edges.count()
      for (const socket of handles) await socket.dispatchEvent('click')
      try {
        await expect(edges).toHaveCount(count + 1)
      } catch {
        issue(prefix, 'connection', edge)
      }
    }

    async function saveCheckpoint() {
      const previous = fs.existsSync(saved) && fs.statSync(saved).mtimeMs
      await menu('Import / Export', 'Save')
      await expect.poll(() => fs.existsSync(saved) && fs.statSync(saved).mtimeMs !== previous).toBe(true)
      return JSON.parse(fs.readFileSync(saved)).workflow
    }

    async function buildGroup(item, registry) {
      const before = new Set(await getIds())
      await button('Add empty group').click()
      const name = page.locator('#network-node-name-input')
      await name.fill(item.spec.name)
      await name.press('Enter')
      item.id = await nextNode(before)
      await expect(name).toBeHidden()
      await elastic()
      await nodeById(item.id).getByTitle('Open subnetwork').dispatchEvent('click')
      await expect(nodes).toHaveCount(0)
      const children = await build(item.spec.workflow, registry, item.label)
      const aliases = { inputs: {}, outputs: {} }
      for (const direction of ['inputs', 'outputs']) {
        for (const [key, endpoint] of entries(item.spec[direction])) {
          const child = children.get(String(endpoint.node))
          const id = child?.id && (await fileHandle(child, endpoint.port, direction, registry))
          const socket = id && nodeById(child.id).locator(`[data-handleid="${id}"]`)
          if (!socket || !(await socket.count())) {
            issue(item.label, key, 'Cannot expose child port ' + endpoint.port)
            continue
          }
          const title = (await socket.getAttribute('title')) || ''
          const stablePort = title
            .split('\n')
            .find((line) => line.startsWith('ID: '))
            ?.slice(4)
          if (!(await socket.evaluate((el) => el.classList.contains('group-port-exposed'))))
            await socket.dispatchEvent('dblclick')
          if (!(await socket.evaluate((el) => el.classList.contains('group-port-exposed')))) {
            issue(item.label, key, 'Editor did not expose ' + endpoint.port)
            continue
          }
          aliases[direction][key] = { node: child.id, port: stablePort }
        }
      }
      if (children.size) await elastic()
      await button('Back').click()
      await expect(nodeById(item.id)).toBeAttached()
      // Inspect the boundary on the current canvas, including for nested groups.
      await nodeById(item.id).getByTitle('Show node definition').dispatchEvent('click')
      const definition = nodeById(item.id).locator('.node-info-modal:visible pre')
      const current = JSON.parse(await definition.innerText())
      await nodeById(item.id).locator('.modal-backdrop:has(.node-info-modal) .close').dispatchEvent('click')
      await expect(definition).toHaveCount(0)
      assert(current.group_bindings, 'Expected an explicit group boundary')
      item.ports = { inputs: {}, outputs: {} }
      for (const direction of ['inputs', 'outputs']) {
        for (const [key, ep] of entries(aliases[direction])) {
          const idx = Object.values(current.group_bindings[direction]).findIndex(
            (x) => String(x.node) === ep.node && x.port === ep.port,
          )
          if (idx >= 0) item.ports[direction][key] = direction.slice(0, -1) + '-' + idx
          else issue(item.label, key, 'Exposed socket missing from the saved group')
        }
      }
    }

    async function build(scope, registry, prefix, order = producerOrder(scope)) {
      const items = new Map(),
        pending = new Map(entries(scope.edges))
      for (const key of order) {
        const spec = scope.nodes[key]
        const label = prefix + '/' + (spec.name || key)
        const item = { spec, label }
        if (!prefix) console.log('Building', label)
        if (spec.kind === 'group') {
          await buildGroup(item, registry)
        } else {
          item.id = await drop(spec, label, items.size, registry)
          if (item.id) {
            await configure(spec, item.id, label)
            if (spec.kind === 'delegated') {
              await nodeById(item.id).getByTitle('Open subnetwork').dispatchEvent('click')
              await expect(nodes).toHaveCount(0, { timeout: 30000 })
              await page.getByTitle('Rename subnetwork').click()
              await page.locator('.graph-breadcrumbs input').fill(spec.name)
              await page.locator('.graph-breadcrumbs input').press('Enter')
              await build(spec.workflow, registry[spec.type].value.registry, label)
              if (await nodes.count()) await elastic()
              await button('Back').click()
              await expect(nodeById(item.id)).toBeAttached()
            }
          }
        }
        items.set(String(spec.id ?? key), item)
        for (const [id, edge] of pending) {
          if (items.has(String(edge.source.node)) && items.has(String(edge.target.node))) {
            await wire(edge, items, registry, prefix)
            pending.delete(id)
          }
        }
      }
      assert.equal(pending.size, 0, 'Unknown endpoint in reference scope ' + prefix)
      return items
    }

    const order = actorOrder(reference.workflow)
    const result = await build(reference.workflow, live, '', order)
    const generator = result.get('poisson-parameters')
    if (generator) {
      const file = result.get('poisson-parameter-file')
      const fileGear = nodeById(file.id).getByTitle('Configure node', { exact: true })
      const generatorGear = nodeById(generator.id).getByTitle('Configure node', { exact: true })
      for (const [location, overwrite, collection] of [['rundir', false, ''], ['workdir', true, ''],
        ['workdir', false, file.spec.configuration.workdir_collection]]) {
        await fileGear.dispatchEvent('click')
        await setField(file.label, 'workdir_collection', collection)
        await setField(file.label, 'location', location)
        await setField(file.label, 'overwrite', overwrite)
        await button('Save').click()
        await button('Back to graph').click()
        await fileGear.dispatchEvent('click')
        const policy = page.locator('.param-leaf').filter({ has: page.getByText('overwrite', { exact: true }) })
        await expect(policy.getByRole('checkbox').first()).toBeChecked({ checked: overwrite })
        await button('Back to graph').click()
        await generatorGear.dispatchEvent('click')
        const prefix = collection ? collection + '/<run>/<stage>/' : ''
        await expect(page.getByLabel('Parameter file destination')).toContainText(`{${location}}/${prefix}solver.prm`)
        await expect(page.locator('.parameters-view')).toContainText('Linear adapter', { timeout: 15000 })
        await button('Back to graph').click()
      }
    }
    await elastic()
    await saveCheckpoint()
    // Discard one node in memory. Its reappearance proves that the saved file was reopened.
    const count = await nodes.count()
    await nodes
      .filter({ has: page.getByTitle('Delete', { exact: true }) })
      .first()
      .getByTitle('Delete', { exact: true })
      .dispatchEvent('click')
    await expect(nodes).toHaveCount(count - 1)
    await menu('Import / Export', 'Import Graph')
    await expect(nodes).toHaveCount([...result.values()].filter((item) => item.id).length)
    const actual = JSON.parse(fs.readFileSync(saved))
    const reopenedPath = path.join(trial, 'reopened.network.json')
    await app.evaluate(({ dialog }, file) => {
      dialog.showSaveDialog = async () => ({ canceled: false, filePath: file })
    }, reopenedPath)
    await menu('Import / Export', 'Download Graph')
    await expect.poll(() => fs.existsSync(reopenedPath)).toBe(true)
    const reopened = JSON.parse(fs.readFileSync(reopenedPath))
    const roundTrip = []
    compare(actual.workflow, reopened.workflow, '', (...difference) => roundTrip.push(difference), true)
    for (const [label, field, reason] of roundTrip) issue(label, 'reopen.' + field, reason)
    compare(reference.workflow, actual.workflow, '', issue)
    const report = path.join(trial, 'report.json')
    fs.writeFileSync(report, JSON.stringify(issues, null, 2) + '\n')
    console.log(`Saved and reopened ${saved}. Differences: ${issues.length}. Report: ${report}`)
    if (issues.length) process.exitCode = 1
  } catch (error) {
    if (!page.isClosed()) {
      fs.writeFileSync(path.join(trial, 'screen.txt'), await page.locator('body').innerText())
      await page.screenshot({path: path.join(trial, 'screen.png')}).catch(() => {})
    }
    throw error
  } finally {
    await app.close()
  }
}

// Within an actor, place each producer before its files and consumers.
// The outer organ sequence is chosen explicitly in actorOrder.
function producerOrder(scope) {
  const keys = new Map(entries(scope.nodes).map(([key, n]) => [String(n.id ?? key), key]))
  const upstream = new Map([...keys.values()].map((key) => [key, new Set()]))
  for (const [, edge] of entries(scope.edges)) {
    const source = keys.get(String(edge.source.node))
    const target = keys.get(String(edge.target.node))
    assert(source !== undefined && target !== undefined, 'Unknown endpoint in reference workflow')
    upstream.get(target).add(source)
  }
  const order = []
  while (upstream.size) {
    const next = [...upstream.keys()].find((key) => upstream.get(key).size === 0)
    assert(next !== undefined, 'Cycle in reference workflow')
    order.push(next)
    upstream.delete(next)
    for (const deps of upstream.values()) deps.delete(next)
  }
  return order
}

// The reference keeps MOX at the root. Give its three nodes the requested
// Heart boundary while preserving every original data dependency.
function actorOrder(root) {
  function named(name) {
    const pair = entries(root.nodes).find(([, node]) => node.name === name)
    assert(pair, 'Missing actor or handoff: ' + name)
    return pair[0]
  }
  const members = ['Pressure profile', 'MOX heart mock', 'Selected MOX history'].map(named)
  const heart = {
    kind: 'group',
    name: 'Heart · MOX',
    id: 'heart',
    workflow: { nodes: {}, edges: {} },
    inputs: {},
    outputs: {},
  }
  for (const key of members) {
    heart.workflow.nodes[key] = root.nodes[key]
    delete root.nodes[key]
  }
  for (const [key, edge] of entries(root.edges)) {
    if (members.includes(edge.target.node) && members.includes(edge.source.node)) {
      heart.workflow.edges[key] = edge
      delete root.edges[key]
    } else
      for (const [side, direction] of [
        ['source', 'outputs'],
        ['target', 'inputs'],
      ]) {
        const endpoint = edge[side]
        if (!members.includes(endpoint.node)) continue
        const port = endpoint.node + ':' + endpoint.port
        heart[direction][port] = endpoint
        edge[side] = { node: 'heart', port }
      }
  }
  root.nodes.heart = heart
  const order = [
    'heart',
    ...[
      'Systemic circulation · ADAN56',
      '4C run selection',
      '4C · Lungs',
      'ExaDG · Alveolar',
      'CORAL · deal.II mesh',
      'Bulk mesh',
      'Coupled Poisson template',
      'Prepare coupled Poisson parameters',
      'Coupled Poisson parameter file',
      'CORAL · ImmersX coupled Poisson',
      'Coupled Poisson results',
    ].map(named),
  ]
  assert.equal(order.length, Object.keys(root.nodes).length, 'Update the authoring order for new actors')
  return order
}

// Node and wire IDs belong to the editor. Compare paths and port endpoints,
// with multiplicity, instead of assuming that two creation orders use the same IDs.
function compare(expected, actual, prefix, issue, checkPosition = false) {
  const groups = (scope) => {
    const map = new Map()
    for (const [key, n] of entries(scope.nodes)) {
      const name = n.name || n.type
      const list = map.get(name) || []
      list.push({ n, key })
      map.set(name, list)
    }
    return map
  }
  const want = groups(expected),
    got = groups(actual)
  function endpoints(scope, direction, ref) {
    const pair = entries(scope.nodes).find(([key, n]) => String(n.id ?? key) === String(ref.node))
    if (!pair) return ['?', ref.node, ref.port]
    const [key, n] = pair
    const name = n.name || n.type
    const occurrence = entries(scope.nodes)
      .filter(([, other]) => (other.name || other.type) === name)
      .findIndex(([k]) => k === key)
    if (n.kind === 'group' && n[direction]?.[ref.port])
      return [name, occurrence, ...endpoints(n.workflow, direction, n[direction][ref.port])]
    const index = fileIndex(n, direction, ref.port)
    return [name, occurrence, index < 0 ? ref.port : fileRole(n[`file_${direction}`][index])]
  }
  const connections = (s) =>
    Object.values(s.edges || {})
      .map((e) => JSON.stringify([endpoints(s, 'outputs', e.source), endpoints(s, 'inputs', e.target)]))
      .sort()
  if (!isDeepStrictEqual(connections(actual), connections(expected)))
    issue(prefix || '/', 'edges', { expected: connections(expected), actual: connections(actual) })
  for (const name of new Set([...want.keys(), ...got.keys()])) {
    const required = want.get(name) || [],
      observed = got.get(name) || []
    const label = prefix + '/' + name
    if (required.length !== observed.length)
      issue(label, 'count', { expected: required.length, actual: observed.length })
    for (let i = 0; i < Math.min(required.length, observed.length); i++) {
      const n = required[i].n,
        m = observed[i].n
      for (const key of [
        'type',
        'kind',
        'choices',
        'value',
        'run_when',
        'configuration_exposures',
        'parameter_bindings',
        'metadata',
      ]) {
        if ((key in n || (key === 'run_when' && key in m)) && !isDeepStrictEqual(n[key], m[key]))
          issue(label, key, { expected: n[key], actual: m[key] })
      }
      for (const field of ['file_inputs', 'file_outputs']) {
        const before = (n[field] ?? []).map(fileRole)
        const after = (m[field] ?? []).map(fileRole)
        if (!isDeepStrictEqual(before, after)) issue(label, field, { expected: before, actual: after })
      }
      function config(tree, saved, field) {
        for (const [k, v] of entries(tree)) {
          if (v !== null && typeof v === 'object') config(v, saved?.[k], field + '.' + k)
          else if (String(scalar(saved?.[k])) !== String(v))
            issue(label, field + '.' + k, { expected: v, actual: scalar(saved?.[k]) })
        }
      }
      config(n.configuration, m.configuration, 'configuration')
      if (checkPosition && !isDeepStrictEqual(n.position, m.position))
        issue(label, 'position', { expected: n.position, actual: m.position })
      if (n.kind === 'group' && m.kind === 'group') {
        for (const direction of ['inputs', 'outputs']) {
          const bindings = (g) =>
            Object.values(g[direction] || {})
              .map((ep) => JSON.stringify(endpoints(g.workflow, direction, ep)))
              .sort()
          if (!isDeepStrictEqual(bindings(n), bindings(m)))
            issue(label, direction, { expected: bindings(n), actual: bindings(m) })
        }
      }
      if (n.workflow && m.workflow) compare(n.workflow, m.workflow, label, issue, checkPosition)
      else if (n.workflow) issue(label, 'workflow', 'Missing child workflow')
    }
  }
}

main().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
