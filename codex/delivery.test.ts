import {test, expect} from 'bun:test'
import {mkdtempSync, rmSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {createDelivery} from './delivery'

const thread = '00000000-0000-4000-8000-000000000001'
const message = {method:'notifications/claude/channel', params:{content:'Hola',meta:{chat_id:'-100',message_id:'5',message_thread_id:'22'}}}

test('retiene el mensaje hasta vincular una sesión', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'codex-unbound-'))
  const calls: string[][] = []
  const delivery = createDelivery(dir, async args => { calls.push(args); return 0 })
  try {
    await expect(delivery.deliver(message, 'first.json')).rejects.toThrow('telegram_bind')
    expect(calls).toHaveLength(0)
    delivery.bind(thread)
    await delivery.deliver(message, 'first.json')
    expect(calls).toHaveLength(1)
    expect(calls[0].slice(0, 4)).toEqual(['queue','--thread',thread,'--message'])
    expect(calls[0][4]).toContain('[Telegram chat_id=-100 message_thread_id=22')
    expect(calls[0][4]).toContain('Hola')
  } finally { rmSync(dir, {recursive:true, force:true}) }
})

test('el recibo evita reencolar el mismo mensaje tras reiniciar con otro UUID', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'codex-receipt-'))
  let attempts = 0
  const run = async () => { attempts++; return 0 }
  try {
    const first = createDelivery(dir, run)
    first.bind(thread)
    await first.deliver(message, 'first.json')
    const restarted = createDelivery(dir, run)
    restarted.bind('00000000-0000-4000-8000-000000000002')
    await restarted.deliver(message, 'replay.json')
    expect(attempts).toBe(1)
  } finally { rmSync(dir, {recursive:true, force:true}) }
})

test('una admisión fallida permite reintentar el mensaje', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'codex-retry-'))
  let attempts = 0
  const delivery = createDelivery(dir, async () => ++attempts === 1 ? 1 : 0)
  try {
    delivery.bind(thread)
    await expect(delivery.deliver(message,'one.json')).rejects.toThrow('did not admit')
    await delivery.deliver(message,'one.json')
    expect(attempts).toBe(2)
  } finally { rmSync(dir,{recursive:true,force:true}) }
})

test('el vínculo rechaza nombres ambiguos que no sean un UUID', () => {
  const delivery = createDelivery('/unused', async () => 0)
  expect(() => delivery.bind('latest')).toThrow('UUID')
})
