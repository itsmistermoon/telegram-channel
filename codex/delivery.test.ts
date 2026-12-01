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
  const {setSystemTime} = await import('bun:test')
  const dir = mkdtempSync(join(tmpdir(), 'codex-retry-'))
  let attempts = 0
  const delivery = createDelivery(dir, async () => ++attempts === 1 ? 1 : 0)
  try {
    delivery.bind(thread)
    await expect(delivery.deliver(message,'one.json')).rejects.toThrow('did not admit')
    setSystemTime(new Date(Date.now() + 1000))
    await delivery.deliver(message,'one.json')
    expect(attempts).toBe(2)
  } finally { setSystemTime(); rmSync(dir,{recursive:true,force:true}) }
})

test('el vínculo rechaza nombres ambiguos que no sean un UUID', () => {
  const delivery = createDelivery('/unused', async () => 0)
  expect(() => delivery.bind('latest')).toThrow('UUID')
})

test('un quinto fallo consecutivo pone fin a los reintentos del mensaje', async () => {
  const {PermanentDeliveryError} = await import('../routing')
  const {setSystemTime} = await import('bun:test')
  const dir = mkdtempSync(join(tmpdir(), 'codex-exhausted-'))
  const delivery = createDelivery(dir, async () => 1)
  delivery.bind(thread)
  try {
    for (let attempt = 0; attempt < 4; attempt++) {
      setSystemTime(new Date(1800000000000 + attempt * 20000))
      await expect(delivery.deliver(message,'poison.json')).rejects.toThrow('did not admit')
    }
    setSystemTime(new Date(1800000080000))
    await expect(delivery.deliver(message,'poison.json')).rejects.toBeInstanceOf(PermanentDeliveryError)
  } finally { setSystemTime(); rmSync(dir,{recursive:true,force:true}) }
})

test('el backoff no ejecuta queue antes de tiempo ni impide admitir otro mensaje', async () => {
  const {setSystemTime} = await import('bun:test')
  const dir = mkdtempSync(join(tmpdir(), 'codex-backoff-'))
  const calls: string[] = []
  const delivery = createDelivery(dir, async args => {
    calls.push(args[4])
    return args[4].includes('Hola') && calls.length === 1 ? 1 : 0
  })
  delivery.bind(thread)
  try {
    setSystemTime(new Date(1800000000000))
    await expect(delivery.deliver(message,'first.json')).rejects.toThrow('did not admit')
    setSystemTime(new Date(1800000000500))
    await expect(delivery.deliver(message,'first.json')).rejects.toThrow('backoff')
    expect(calls).toHaveLength(1)
    await delivery.deliver({...message,params:{content:'Siguiente',meta:{chat_id:'-100',message_id:'6'}}},'next.json')
    expect(calls).toHaveLength(2)
    setSystemTime(new Date(1800000001000))
    await delivery.deliver(message,'first.json')
    expect(calls).toHaveLength(3)
  } finally { setSystemTime(); rmSync(dir,{recursive:true,force:true}) }
})

test('el vínculo admite repetir el mismo UUID y exige reiniciar para cambiarlo', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'codex-binding-'))
  const calls: string[][] = []
  const delivery = createDelivery(dir, async args => { calls.push(args); return 0 })
  try {
    delivery.bind(thread)
    delivery.bind(thread)
    expect(() => delivery.bind('00000000-0000-4000-8000-000000000002')).toThrow('restart')
    await delivery.deliver(message,'bound.json')
    expect(calls[0][2]).toBe(thread)
  } finally { rmSync(dir,{recursive:true,force:true}) }
})

test('no encola si el directorio de recibos no se puede crear', async () => {
  const {writeFileSync} = await import('node:fs')
  const dir = mkdtempSync(join(tmpdir(), 'codex-unwritable-'))
  const blocker = join(dir,'not-a-directory')
  writeFileSync(blocker,'')
  let calls = 0
  const delivery = createDelivery(join(blocker,'repo'), async () => { calls++; return 0 })
  delivery.bind(thread)
  try {
    await expect(delivery.deliver(message,'first.json')).rejects.toThrow()
    expect(calls).toBe(0)
  } finally { rmSync(dir,{recursive:true,force:true}) }
})

test('la raíz de recibos ya es privada cuando queue admite el mensaje', async () => {
  const {statSync} = await import('node:fs')
  const dir = mkdtempSync(join(tmpdir(), 'codex-private-'))
  const root = join(dir,'codex-admitted')
  const modes: number[] = []
  const delivery = createDelivery(join(root,'repo'), async () => {
    modes.push(statSync(root).mode & 0o777)
    return 0
  })
  delivery.bind(thread)
  try {
    await delivery.deliver(message,'private.json')
    expect(modes).toEqual([0o700])
  } finally { rmSync(dir,{recursive:true,force:true}) }
})
