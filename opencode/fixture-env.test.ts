import { test, expect } from 'bun:test'

test('the integration replaces inherited TELEGRAM_* variables and rejects state outside scratch', async () => {
  const script = `
from pathlib import Path
from fixture_env import isolated_env
root = Path('/tmp/telegram-fixture').resolve()
env = isolated_env(root, root / 'state', {'PATH':'/bin','TELEGRAM_STATE_DIR':'/production','TELEGRAM_TOPICS_FILE':'/production/topics.tsv','TELEGRAM_API_ROOT':'https://invalid.example','TELEGRAM_HOME_KEY':'real','TELEGRAM_BOT_TOKEN':'inherited-fake','OPENCODE_CONFIG':'/production','CLAUDE_CONFIG_DIR':'/production'})
assert env['TELEGRAM_STATE_DIR'] == str(root / 'state')
assert env['TELEGRAM_TOPICS_FILE'] == str(root / 'state' / 'topics.tsv')
assert env['TELEGRAM_BOT_TOKEN'] == '123:fake'
assert set(k for k in env if k.startswith('TELEGRAM_')) == {'TELEGRAM_STATE_DIR','TELEGRAM_TOPICS_FILE','TELEGRAM_BOT_TOKEN'}
assert 'OPENCODE_CONFIG' not in env and 'CLAUDE_CONFIG_DIR' not in env
try:
    isolated_env(root, Path('/production'), {})
except ValueError:
    pass
else:
    raise AssertionError('Unsafe fixture state accepted')
`
  const child = Bun.spawn(['python3', '-B', '-c', script], {cwd: import.meta.dir, stdout: 'pipe', stderr: 'pipe'})
  const error = await new Response(child.stderr).text()
  expect({code: await child.exited, error}).toEqual({code: 0, error: ''})
})
