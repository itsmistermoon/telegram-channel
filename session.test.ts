import { test, expect } from 'bun:test'
import { mkdtempSync, readdirSync, rmSync } from 'fs'
import { tmpdir } from 'os'
import { join } from 'path'

test('a second session reports the duplicate key and does not claim the channel', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'telegram-session-'))
  const api = Bun.serve({ port: 0, async fetch(req) {
    const method = new URL(req.url).pathname.split('/').pop()
    if (method === 'getUpdates') { await Bun.sleep(20); return Response.json({ok: true, result: []}) }
    return Response.json({ok: true, result: method === 'getMe' ? {id: 123, is_bot: true, first_name: 'Fixture', username: 'fixture_bot'} : true})
  } })
  const env = { ...process.env, TELEGRAM_API_ROOT: api.url.origin, TELEGRAM_STATE_DIR: dir, TELEGRAM_BOT_TOKEN: '123:fake', CLAUDE_PROJECT_DIR: dir }
  const start = () => Bun.spawn(['bun', 'server.ts'], { cwd: import.meta.dir, env, stdin: 'pipe', stdout: 'pipe', stderr: 'pipe' })
  const first = start()
  let second: ReturnType<typeof start> | undefined
  try {
    const claims = join(dir, 'claims', dir.split('/').pop()!)
    for (let i = 0; i < 100; i++) {
      try { if (readdirSync(claims).length) break } catch {}
      await Bun.sleep(30)
    }
    expect(readdirSync(claims)).toEqual([String(first.pid)])
    second = start()
    second.stdin.write(JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-03-26', capabilities: {}, clientInfo: { name: 'test', version: '1' } } }) + '\n')
    await second.stdin.flush()
    const output = await second.stdout.getReader().read()
    const response = JSON.parse(new TextDecoder().decode(output.value))
    const warning = `another session already handles ${dir.split('/').pop()}; this session will not receive messages`
    expect(response.result.instructions).toContain(warning)
    const stderr = await second.stderr.getReader().read()
    expect(new TextDecoder().decode(stderr.value)).toContain(warning)
    expect(readdirSync(claims)).toEqual([String(first.pid)])
  } finally {
    api.stop(true)
    first.kill()
    second?.kill()
    await first.exited
    if (second) await second.exited
    rmSync(dir, { recursive: true, force: true })
  }
})

test('concurrent sessions in the same repo leave a single receiver', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'telegram-race-'))
  const api = Bun.serve({port: 0, async fetch(req) {
    const method = new URL(req.url).pathname.split('/').pop()
    if (method === 'getUpdates') { await Bun.sleep(20); return Response.json({ok: true, result: []}) }
    return Response.json({ok: true, result: method === 'getMe' ? {id: 123, is_bot: true, first_name: 'Fixture', username: 'fixture_bot'} : true})
  }})
  const env = {...process.env, TELEGRAM_STATE_DIR: dir, TELEGRAM_BOT_TOKEN: '123:fake', TELEGRAM_API_ROOT: api.url.origin, CLAUDE_PROJECT_DIR: dir}
  const sessions = Array.from({length: 6}, () => Bun.spawn(['bun', 'server.ts'], {cwd: import.meta.dir, env, stdin: 'pipe', stdout: 'pipe', stderr: 'ignore'}))
  try {
    const responses = await Promise.all(sessions.map(async session => {
      session.stdin.write(JSON.stringify({jsonrpc: '2.0', id: 1, method: 'initialize', params: {protocolVersion: '2025-03-26', capabilities: {}, clientInfo: {name: 'fixture', version: '1'}}}) + '\n')
      await session.stdin.flush()
      const output = await session.stdout.getReader().read()
      return JSON.parse(new TextDecoder().decode(output.value))
    }))
    expect(responses.filter(response => response.result.instructions.includes('another session already handles'))).toHaveLength(5)
    expect(readdirSync(join(dir, 'claims', dir.split('/').pop()!))).toHaveLength(1)
  } finally {
    for (const session of sessions) session.kill()
    await Promise.all(sessions.map(session => session.exited))
    api.stop(true)
    rmSync(dir, {recursive: true, force: true})
  }
})
