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
    expect(readdirSync(claims).filter(pid => /^\d+$/.test(pid))).toEqual([String(first.pid)])
    second = start()
    second.stdin.write(JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-03-26', capabilities: {}, clientInfo: { name: 'test', version: '1' } } }) + '\n')
    await second.stdin.flush()
    const reader = second.stdout.getReader()
    const output = await reader.read()
    reader.releaseLock()
    const response = JSON.parse(new TextDecoder().decode(output.value))
    const warning = `another session already handles ${dir.split('/').pop()}; this session will not receive messages`
    expect(response.result.instructions).toContain(warning)
    for (const name of ['reply','react','edit_message','download_attachment']) {
      second.stdin.write(JSON.stringify({jsonrpc:'2.0',id:2,method:'tools/call',params:{name,arguments:{chat_id:'7',text:'blocked',message_id:'1',emoji:'👍',file_id:'fixture'}}})+'\n')
      await second.stdin.flush()
      const reader = second.stdout.getReader()
      const reply = JSON.parse(new TextDecoder().decode((await reader.read()).value))
      reader.releaseLock()
      expect(reply.result.isError).toBe(true)
      expect(JSON.stringify(reply.result)).toContain('Another session already handles')
    }

    const stderr = await second.stderr.getReader().read()
    expect(new TextDecoder().decode(stderr.value)).toContain(warning)
    expect(readdirSync(claims).filter(pid => /^\d+$/.test(pid))).toEqual([String(first.pid)])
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
    expect(readdirSync(join(dir, 'claims', dir.split('/').pop()!)).filter(pid => /^\d+$/.test(pid))).toHaveLength(1)
  } finally {
    for (const session of sessions) session.kill()
    await Promise.all(sessions.map(session => session.exited))
    api.stop(true)
    rmSync(dir, {recursive: true, force: true})
  }
})

for (const departure of ['expiry', 'clean exit']) {
  test(`duplicates elect one receiver and drain its spool after owner ${departure}`, async () => {
    const {mkdirSync, writeFileSync, utimesSync, readFileSync} = await import('fs')
    const dir = mkdtempSync(join(tmpdir(), 'telegram-takeover-'))
    const key = dir.split('/').pop()!
    const claims = join(dir, 'claims', key)
    const owner = join(dir, 'owners', key)
    mkdirSync(claims, {recursive:true})
    mkdirSync(join(dir, 'owners'))
    const claim = join(claims, String(process.pid))
    for (const file of [owner, claim]) writeFileSync(file, `${process.pid} fixture`)
    const api = Bun.serve({port:0, async fetch(req) {
      const method = new URL(req.url).pathname.split('/').pop()
      if (method === 'getUpdates') await Bun.sleep(20)
      return Response.json({ok:true, result:method === 'getUpdates' ? [] : method === 'getMe' ? {id:123,is_bot:true,first_name:'Fixture',username:'fixture_bot'} : true})
    }})
    const sessions = Array.from({length:2}, () => Bun.spawn(['bun','server.ts'], {
      cwd:import.meta.dir, env:{...process.env, TELEGRAM_STATE_DIR:dir, TELEGRAM_BOT_TOKEN:'123:fake', TELEGRAM_API_ROOT:api.url.origin, CLAUDE_PROJECT_DIR:dir},
      stdin:'pipe', stdout:'pipe', stderr:'pipe',
    }))
    try {
      for (const session of sessions) {
        session.stdin.write(JSON.stringify({jsonrpc:'2.0',id:1,method:'initialize',params:{protocolVersion:'2025-03-26',capabilities:{},clientInfo:{name:'fixture',version:'1'}}})+'\n')
        await session.stdin.flush()
        const reader = session.stdout.getReader()
        const response = JSON.parse(new TextDecoder().decode((await reader.read()).value))
        reader.releaseLock()
        expect(response.result.instructions).toContain('another session already handles')
        session.stdin.write(JSON.stringify({jsonrpc:'2.0',method:'notifications/initialized'})+'\n')
        await session.stdin.flush()
      }
      mkdirSync(join(dir,'spool',key), {recursive:true})
      const spool = join(dir,'spool',key,'pending.json')
      writeFileSync(spool, JSON.stringify({method:'notifications/claude/channel',params:{content:'TAKEOVER_PENDING'}}))
      for (const file of [owner,claim]) {
        if (departure === 'clean exit') rmSync(file)
        else { const old = new Date(Date.now()-31000); utimesSync(file,old,old) }
      }
      for (let i=0;i<120;i++) {
        try { if (sessions.some(s => readFileSync(owner,'utf8').startsWith(`${s.pid} `))) break } catch {}
        await Bun.sleep(50)
      }
      const winner = sessions.find(s => readFileSync(owner,'utf8').startsWith(`${s.pid} `))
      expect(winner).toBeDefined()
      const output = await Promise.race([winner!.stdout.getReader().read(), Bun.sleep(3000).then(() => {throw new Error('spool not delivered')})])
      expect(new TextDecoder().decode(output.value)).toContain('TAKEOVER_PENDING')
      expect(readdirSync(claims).filter(pid => sessions.some(s => String(s.pid)===pid))).toEqual([String(winner!.pid)])
    } finally {
      for (const session of sessions) session.kill()
      await Promise.all(sessions.map(s => s.exited))
      api.stop(true)
      rmSync(dir,{recursive:true,force:true})
    }
  }, 15000)
}
