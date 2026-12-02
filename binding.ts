import {randomUUID} from 'node:crypto'
import {mkdirSync, chmodSync, writeFileSync, renameSync, rmSync} from 'node:fs'
import {join} from 'node:path'

type Binding = {adapter: 'opencode' | 'codex'; sessionID: string; directory: string; key: string}

// A receipt confirms this adapter executed bind, not ownership or Telegram delivery.
export function writeBindingReceipt(state: string, binding: Binding) {
  if (!binding.key || binding.key === '.' || binding.key === '..' || /[/\\\0]/.test(binding.key)) throw new Error('Invalid binding key')
  const directory = join(state, 'bindings')
  mkdirSync(directory, {recursive:true, mode:0o700})
  chmodSync(directory, 0o700)
  const path = join(directory, `${binding.key}.json`)
  const temporary = join(directory, `.${binding.key}.${randomUUID()}.tmp`)
  try {
    writeFileSync(temporary, JSON.stringify({...binding, boundAt:new Date().toISOString()}) + '\n', {mode:0o600, flag:'wx'})
    renameSync(temporary, path)
  } finally { rmSync(temporary, {force:true}) }
  return path
}
