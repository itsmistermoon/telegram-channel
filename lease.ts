import { readFileSync, rmSync, statSync, utimesSync, writeFileSync } from 'fs'

export const HEARTBEAT_MS = 5000
export const STALE_MS = 30000

export function isLiveRecord(file: string, pid: number): boolean {
  if (!(pid > 1)) return false
  try {
    if (Date.now() - statSync(file).mtimeMs > STALE_MS) return false
    process.kill(pid, 0)
    return true
  } catch { return false }
}

export function createLease(file: string, identity: string) {
  function acquire(): boolean {
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        writeFileSync(file, identity, {flag: 'wx', mode: 0o600})
        return true
      } catch (error) {
        if ((error as NodeJS.ErrnoException).code !== 'EEXIST') throw error
      }
      try {
        const holder = readFileSync(file, 'utf8')
        const observed = statSync(file)
        if (holder === identity) return touch()
        // Creation and writing are separate syscalls: allow the writer to finish.
        if (!holder.trim() && Date.now() - observed.mtimeMs <= STALE_MS) return false
        if (isLiveRecord(file, parseInt(holder, 10))) return false
        const current = statSync(file)
        if (current.ino === observed.ino && current.mtimeMs === observed.mtimeMs && readFileSync(file, 'utf8') === holder) rmSync(file)
      } catch (error) {
        if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error
      }
    }
    return false
  }
  function touch(): boolean {
    try {
      if (readFileSync(file, 'utf8') !== identity) return false
      const now = new Date()
      utimesSync(file, now, now)
      return true
    } catch { return false }
  }
  function release(): void {
    try { if (readFileSync(file, 'utf8') === identity) rmSync(file) } catch {}
  }
  return {acquire, touch, release}
}
