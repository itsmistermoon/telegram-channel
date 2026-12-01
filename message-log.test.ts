import { test, expect } from 'bun:test'
import { mkdtempSync, readFileSync, rmSync } from 'fs'
import { tmpdir } from 'os'
import { join } from 'path'
import { logMessage } from './message-log'

test('logs incoming and outgoing messages with local date and time', () => {
  const dir = mkdtempSync(join(tmpdir(), 'telegram-log-'))
  try {
    const date = new Date(2026, 10, 22, 1, 2, 3)
    logMessage(dir, 'in', 'skills', 'hello\nworld', date)
    logMessage(dir, 'out', 'General', 'reply', date)
    expect(readFileSync(join(dir, 'log', '2026-11-22.md'), 'utf8')).toBe(
      '- 01:02:03 | in | skills | hello\\nworld\n- 01:02:03 | out | General | reply\n',
    )
  } finally { rmSync(dir, { recursive: true, force: true }) }
})

test('redacts the configured token and labeled credentials', () => {
  const dir = mkdtempSync(join(tmpdir(), 'telegram-log-'))
  try {
    logMessage(dir, 'in', 'General', 'token=abc123 key 123:botsecret {"password": "example-password"}', new Date(2026, 10, 22), ['123:botsecret'])
    const log = readFileSync(join(dir, 'log', '2026-11-22.md'), 'utf8')
    expect(log).not.toContain('abc123')
    expect(log).not.toContain('123:botsecret')
    expect(log).not.toContain('example-password')
  } finally { rmSync(dir, { recursive: true, force: true }) }
})
