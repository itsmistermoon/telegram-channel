import { test, expect } from 'bun:test'
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'fs'
import { tmpdir } from 'os'
import { join } from 'path'
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js'
import { startChannel, type Payload } from './channel'
import { createRouter } from './routing'

async function waitFor(predicate: () => boolean) {
  for (let i = 0; i < 100; i++) {
    if (predicate()) return
    await Bun.sleep(30)
  }
  expect(predicate()).toBe(true)
}

async function fixture(home?: string) {
  const dir = mkdtempSync(join(tmpdir(), 'telegram-home-'))
  const updates: unknown[] = []
  let updateId = 0
  writeFileSync(join(dir, '.env'), home === undefined ? '' : `TELEGRAM_HOME_KEY=${home}\n`)
  writeFileSync(join(dir, 'access.json'), JSON.stringify({dmPolicy: 'allowlist', allowFrom: ['7'], groups: {'-100': {requireMention: false, allowFrom: ['7']}}, pending: {}}))
  writeFileSync(join(dir, 'topics.tsv'), 'absent\t11\n')
  const api = Bun.serve({port: 0, async fetch(req) {
    const method = new URL(req.url).pathname.split('/').pop()
    if (method === 'getUpdates') {
      await Bun.sleep(20)
      return Response.json({ok: true, result: updates.splice(0)})
    }
    return Response.json({ok: true, result: method === 'getMe' ? {id: 123, is_bot: true, first_name: 'Fixture', username: 'fixture_bot'} : true})
  }})
  const sessions: Awaited<ReturnType<typeof startChannel>>[] = []
  const originalEnv = Object.fromEntries(Object.entries(process.env).filter(([key]) => key.startsWith('TELEGRAM_')))
  for (const key of Object.keys(originalEnv)) delete process.env[key]
  return {
    dir,
    async session(key: string) {
      const directory = join(dir, key)
      mkdirSync(directory)
      const messages: Payload[] = []
      const [transport] = InMemoryTransport.createLinkedPair()
      sessions.push(await startChannel({directory, stateDir: dir, token: '123:fake', apiRoot: api.url.origin, transport, deliver: async payload => { messages.push(payload) }}))
      return messages
    },
    send(topic = false) {
      updates.push({update_id: ++updateId, message: {message_id: updateId, date: 1, from: {id: 7, is_bot: false, first_name: 'Fixture'}, chat: {id: topic ? -100 : 7, type: topic ? 'supergroup' : 'private'}, text: topic ? 'orphan topic' : 'DM', ...(topic ? {is_topic_message: true, message_thread_id: 11} : {})}})
    },
    async close() {
      await Promise.all(sessions.map(session => session.close()))
      api.stop(true)
      Object.assign(process.env, originalEnv)
      rmSync(dir, {recursive: true, force: true})
    },
  }
}

test('without a configured home a DM without topics reaches the only session', async () => {
  const f = await fixture()
  try {
    const messages = await f.session('project')
    f.send()
    await waitFor(() => messages.length === 1)
    expect(messages.map(m => m.params.content)).toEqual(['DM'])
  } finally { await f.close() }
})

test('without a configured home the leader receives an unowned topic and drains abandoned spools', async () => {
  const f = await fixture()
  try {
    const leader = await f.session('leader')
    const follower = await f.session('follower')
    createRouter<Payload>(f.dir, 'unused').spool('abandoned', {method: 'notifications/claude/channel', params: {content: 'pending'}})
    f.send(true)
    await waitFor(() => leader.length === 2)
    expect(leader.map(m => m.params.content).sort()).toEqual(['orphan topic', 'pending'])
    expect(follower).toEqual([])
  } finally { await f.close() }
})

test('with a configured home the leader leaves unowned messages for that session', async () => {
  const f = await fixture('home')
  try {
    const leader = await f.session('leader')
    f.send()
    f.send(true)
    const home = await f.session('home')
    await waitFor(() => home.length === 2)
    expect(home.map(m => m.params.content).sort()).toEqual(['DM', 'orphan topic'])
    expect(leader).toEqual([])
  } finally { await f.close() }
})
