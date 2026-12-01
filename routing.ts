import { randomBytes } from 'crypto'
import { mkdirSync, readFileSync, readdirSync, renameSync, rmSync, writeFileSync } from 'fs'
import { join, relative, dirname } from 'path'

export class PermanentDeliveryError extends Error {}

export function createRouter<T>(stateDir: string, home: string) {
  const root = join(stateDir, 'spool')
  function spool(key: string, payload: T): void {
    const dir = join(root, key)
    mkdirSync(dir, { recursive: true, mode: 0o700 })
    const name = `${Date.now()}-${randomBytes(4).toString('hex')}.json`
    writeFileSync(join(dir, `.${name}`), JSON.stringify(payload), { mode: 0o600 })
    renameSync(join(dir, `.${name}`), join(dir, name))
  }
  function route(topic: string | undefined, payload: T, live: Set<string>): void {
    spool(topic && live.has(topic) ? topic : home, payload)
  }
  function pending(key: string, live: Set<string>, drainAbandoned: boolean): {path: string; payload: T}[] {
    const out: {path: string; payload: T}[] = []
    const keys = [key]
    if (drainAbandoned) {
      try { for (const k of readdirSync(root)) if (k !== key && !live.has(k)) keys.push(k) } catch {}
    }
    for (const k of keys) {
      const dir = join(root, k)
      let files: string[] = []
      try { files = readdirSync(dir).filter(n => n.endsWith('.json') && !n.startsWith('.')).sort() } catch { continue }
      for (const n of files) {
        const path = join(dir, n)
        try { const payload = JSON.parse(readFileSync(path, 'utf8')) as T; out.push({path, payload}) } catch {}
      }
    }
    return out
  }
  // Keep a timed-out call in flight until it settles: retries cannot overlap it.
  // Late success still acknowledges the original file after actual admission.
  let delivering = false
  const inFlight = new Set<string>()
  async function deliver(key: string, live: Set<string>, accept: (payload: T, id: string) => Promise<void>, options: {drainAbandoned?: boolean; timeoutMs?: number; onDead?: (id: string, error: Error) => void} = {}): Promise<void> {
    if (delivering) return
    delivering = true
    let firstError: unknown
    try {
      for (const {path, payload} of pending(key, live, options.drainAbandoned ?? key === home)) {
        if (inFlight.has(path)) continue
        inFlight.add(path)
        const admission = Promise.resolve().then(() => accept(payload, path.split('/').pop()!))
          .then(() => { rmSync(path) })
          .finally(() => { inFlight.delete(path) })
        let timer: ReturnType<typeof setTimeout> | undefined
        try {
          await Promise.race([admission, new Promise<never>((_, reject) => {
            timer = setTimeout(() => reject(new Error('admission timed out')), options.timeoutMs ?? 30000)
          })])
        } catch (error) {
          if (error instanceof PermanentDeliveryError) {
            const destination = join(stateDir, 'dead', relative(root, path))
            mkdirSync(dirname(destination), {recursive: true, mode: 0o700})
            renameSync(path, destination)
            options.onDead?.(relative(root, path), error)
          } else firstError ??= error
        }
        finally { if (timer) clearTimeout(timer) }
      }
      if (firstError) throw firstError
    } finally { delivering = false }
  }
  return { spool, route, deliver }
}
