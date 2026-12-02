import {test, expect} from 'bun:test'
import {mkdtempSync, readFileSync, readdirSync, rmSync, statSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {writeBindingReceipt} from './binding'

test('binding receipt is private, atomic and replaced per repo key without Telegram data', () => {
  const state = mkdtempSync(join(tmpdir(), 'telegram-bind-test-'))
  try {
    const fields = {adapter: 'opencode' as const, sessionID: 'ses_fixture', directory: '/fixture/repo', key: 'repo'}
    const path = writeBindingReceipt(state, fields)
    expect(JSON.parse(readFileSync(path, 'utf8'))).toEqual({...fields, boundAt: expect.any(String)})
    expect(statSync(path).mode & 0o777).toBe(0o600)
    expect(statSync(join(state, 'bindings')).mode & 0o777).toBe(0o700)
    writeBindingReceipt(state, {...fields, adapter: 'codex', sessionID: '00000000-0000-4000-8000-000000000001'})
    expect(readdirSync(join(state, 'bindings'))).toEqual(['repo.json'])
    expect(JSON.parse(readFileSync(path, 'utf8')).adapter).toBe('codex')
    expect(() => writeBindingReceipt(state, {...fields, key: '../escape'})).toThrow()
  } finally { rmSync(state, {recursive:true, force:true}) }
})
