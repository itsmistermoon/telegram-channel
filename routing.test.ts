import { test, expect } from 'bun:test'
import { mkdtempSync, rmSync } from 'fs'
import { tmpdir } from 'os'
import { join } from 'path'
import { createRouter } from './routing'

async function drain(router: ReturnType<typeof createRouter>, key: string, live: Set<string>) {
  const messages: any[] = []
  await router.deliver(key, live, async payload => { messages.push(payload) })
  return messages
}

test('a live topic receives its message', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'telegram-routing-'))
  try {
    const router = createRouter(dir, 'home')
    router.route('repo', { text: 'hello' }, new Set(['repo']))
    expect((await drain(router, 'repo', new Set(['repo'])))).toEqual([{ text: 'hello' }])
  } finally { rmSync(dir, { recursive: true, force: true }) }
})

test('unknown and General topics go home', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'telegram-routing-'))
  try {
    const router = createRouter(dir, 'home')
    router.route('absent', { text: 'unknown' }, new Set(['repo']))
    router.route(undefined, { text: 'general' }, new Set(['repo']))
    expect((await drain(router, 'home', new Set(['repo']))).map((p: any) => p.text).sort()).toEqual(['general', 'unknown'])
  } finally { rmSync(dir, { recursive: true, force: true }) }
})

test('home drains abandoned spools but leaves live sessions alone', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'telegram-routing-'))
  try {
    const router = createRouter(dir, 'home')
    router.spool('absent', { text: 'waiting' })
    router.spool('repo', { text: 'live' })
    expect((await drain(router, 'home', new Set(['home', 'repo'])))).toEqual([{ text: 'waiting' }])
    expect((await drain(router, 'repo', new Set(['home', 'repo'])))).toEqual([{ text: 'live' }])
  } finally { rmSync(dir, { recursive: true, force: true }) }
})

test('a spooled message is delivered only once', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'telegram-routing-'))
  try {
    const router = createRouter(dir, 'home')
    router.spool('repo', { text: 'once' })
    expect((await drain(router, 'repo', new Set(['repo'])))).toEqual([{ text: 'once' }])
    expect((await drain(router, 'repo', new Set(['repo'])))).toEqual([])
  } finally { rmSync(dir, { recursive: true, force: true }) }
})


test('failed admission retains a message and successful admission acknowledges it once', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'telegram-routing-'))
  try {
    const router = createRouter<{text: string}>(dir, 'home')
    router.spool('repo', {text: 'retry'})
    await expect(router.deliver('repo', new Set(['repo']), async () => { throw new Error('busy') })).rejects.toThrow('busy')
    const accepted: string[] = []
    await Promise.all([1, 2].map(() => router.deliver('repo', new Set(['repo']), async p => { await Bun.sleep(10); accepted.push(p.text) })))
    expect(accepted).toEqual(['retry'])
    await router.deliver('repo', new Set(['repo']), async p => { accepted.push(p.text) })
    expect(accepted).toEqual(['retry'])
  } finally { rmSync(dir, {recursive: true, force: true}) }
})

test('an unresponsive admission times out without blocking the next message', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'telegram-timeout-'))
  try {
    const router = createRouter<{text: string}>(dir, 'home')
    router.spool('repo', {text: 'hung'})
    await Bun.sleep(2)
    router.spool('repo', {text: 'next'})
    let release!: () => void
    const hung = new Promise<void>(resolve => { release = resolve })
    const accepted: string[] = []
    const accept = async (payload: {text: string}) => {
      if (payload.text === 'hung') await hung
      accepted.push(payload.text)
    }
    const delivery = router.deliver('repo', new Set(['repo']), accept, {timeoutMs: 20})
    await expect(Promise.race([delivery, Bun.sleep(200).then(() => { throw new Error('queue stuck') })])).rejects.toThrow('admission timed out')
    expect(accepted).toEqual(['next'])
    await router.deliver('repo', new Set(['repo']), accept, {timeoutMs: 20})
    expect(accepted).toEqual(['next'])
    release()
    await Bun.sleep(5)
    await router.deliver('repo', new Set(['repo']), accept, {timeoutMs: 20})
    expect(accepted).toEqual(['next', 'hung'])
  } finally { rmSync(dir, {recursive: true, force: true}) }
})

test('an impossible admission moves to dead once and lets subsequent messages proceed', async () => {
  const { PermanentDeliveryError } = await import('./routing')
  const { readdirSync, readFileSync } = await import('fs')
  const dir = mkdtempSync(join(tmpdir(), 'telegram-dead-'))
  try {
    const router = createRouter<{text: string}>(dir, 'home')
    router.spool('repo', {text: 'attachment'})
    await Bun.sleep(2)
    router.spool('repo', {text: 'next'})
    const accepted: string[] = []
    const quarantined: string[] = []
    const accept = async (payload: {text: string}) => {
      if (payload.text === 'attachment') throw new PermanentDeliveryError('unsupported attachment')
      accepted.push(payload.text)
    }
    const options = {onDead: (id: string) => { quarantined.push(id) }}
    await router.deliver('repo', new Set(['repo']), accept, options)
    await router.deliver('repo', new Set(['repo']), accept, options)
    expect(accepted).toEqual(['next'])
    expect(quarantined).toHaveLength(1)
    const files = readdirSync(join(dir, 'dead', 'repo'))
    expect(files).toHaveLength(1)
    expect(JSON.parse(readFileSync(join(dir, 'dead', 'repo', files[0]), 'utf8'))).toEqual({text: 'attachment'})
  } finally { rmSync(dir, {recursive: true, force: true}) }
})

test('a follower drains its own spool without taking abandoned messages', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'telegram-routing-'))
  try {
    const router = createRouter(dir, 'follower')
    router.spool('absent', {text: 'waiting'})
    router.spool('follower', {text: 'own'})
    const messages: unknown[] = []
    await router.deliver('follower', new Set(['leader', 'follower']), async payload => { messages.push(payload) }, {drainAbandoned: false})
    expect(messages).toEqual([{text: 'own'}])
    expect(await drain(router, 'follower', new Set(['leader', 'follower']))).toEqual([{text: 'waiting'}])
  } finally { rmSync(dir, {recursive: true, force: true}) }
})
