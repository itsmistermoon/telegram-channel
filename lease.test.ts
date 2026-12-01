import { test, expect } from 'bun:test'
import { mkdtempSync, rmSync, utimesSync, writeFileSync } from 'fs'
import { join } from 'path'
import { tmpdir } from 'os'
import { createLease, isLiveRecord } from './lease'

test('a live PID without a heartbeat retains neither leadership nor its claim', () => {
  const dir = mkdtempSync(join(tmpdir(), 'telegram-lease-'))
  try {
    for (const name of ['bot.pid', 'claim']) {
      const file = join(dir, name)
      writeFileSync(file, `${process.pid} stale`)
      const old = new Date(Date.now() - 31000)
      utimesSync(file, old, old)
      expect(isLiveRecord(file, process.pid)).toBe(false)
      const lease = createLease(file, `${process.pid} current`)
      expect(lease.acquire()).toBe(true)
      expect(lease.touch()).toBe(true)
      expect(isLiveRecord(file, process.pid)).toBe(true)
    }
  } finally { rmSync(dir, {recursive: true, force: true}) }
})
