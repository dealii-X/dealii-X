const fs = require('node:fs')
const path = require('node:path')
const {createRequire} = require('node:module')

const platform = process.argv[2]
const localRequire = createRequire(path.join(platform, 'package.json'))
const Ajv2020 = localRequire('ajv/dist/2020').default
const ajv = new Ajv2020({strictTypes: false})
const directory = path.join(platform, 'schemas')
let service
for (const name of fs.readdirSync(directory)) {
  if (!name.endsWith('.schema.json')) continue
  const schema = JSON.parse(fs.readFileSync(path.join(directory, name), 'utf8'))
  ajv.addSchema(schema)
  if (name === 'execution-service.schema.json') service = schema.$id
}

const validate = service && ajv.getSchema(service + '#/$defs/response')
const reply = JSON.parse(fs.readFileSync(0, 'utf8'))
if (!validate || !validate(reply) || reply.result?.__backend?.id !== 'orchestrator') {
  console.error('The local Platform checkout and the Virtual Human backend use incompatible execution protocols.')
  console.error('Use the tools/dealiiX-platform submodule pinned by this checkout, or pass a compatible desktop checkout.')
  process.exitCode = 1
}
