#!/usr/bin/env python3
"""MCP adapters + fake Bot API + isolated recording Codex CLI. Never real Telegram."""
import json, os, subprocess, tempfile, threading, time, sys, shutil
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'opencode'))
from fixture_env import isolated_env
ROOT = Path(tempfile.mkdtemp(prefix='codex-telegram-channel-'))
STATE = ROOT / 'channel'
STATE.mkdir()
STATE.joinpath('access.json').write_text(json.dumps({'dmPolicy':'allowlist','allowFrom':['7'],'groups':{'-100':{'requireMention':False,'allowFrom':['7']}},'pending':{}}))
STATE.joinpath('topics.tsv').write_text('A\t11\nB\t22\n')
TRACE, PROCESSES = [], []
def init_repo(path):
    subprocess.run(['git', 'init', '-q', str(path)], check=True)
    subprocess.run(['git', '-C', str(path), '-c', 'user.name=Prototype', '-c', 'user.email=prototype@example.invalid', 'commit', '-q', '--allow-empty', '-m', 'Disposable fixture ' + path.name], check=True)

def record(event, **data):
    row = {'event': event, **data}
    TRACE.append(row)
    print(json.dumps(row), flush=True)

def wait_for(predicate, label, timeout=30):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        value = predicate()
        if value:
            return value
        time.sleep(.1)
    raise RuntimeError('Timed out: ' + label)

UPDATES = []
SENDS = []
POLLS = []
DOWNLOADS = []
UPDATE_ID = 0
class Telegram(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self):
        assert '/file/bot123:fake/' in self.path, 'Unexpected download endpoint'
        DOWNLOADS.append(self.path)
        payload = b'fixture download'
        self.send_response(200)
        self.send_header('Content-Length',str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
    def do_POST(self):
        if self.headers.get('Transfer-Encoding') == 'chunked':
            chunks = []
            while True:
                size = int(self.rfile.readline().strip().split(b';')[0],16)
                if not size:
                    self.rfile.readline()
                    break
                chunks.append(self.rfile.read(size))
                self.rfile.read(2)
            raw = b''.join(chunks)
        else:
            raw = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        try: body = json.loads(raw) if raw else {}
        except ValueError: body = {'multipart': raw.decode(errors='replace')}
        method = self.path.rsplit('/', 1)[-1]
        if (method == 'getFile' and body.get('file_id') == 'error-secret') or (method == 'sendMessage' and body.get('text') == 'FAIL_SECRET_REPLY'):
            payload = json.dumps({'ok':False,'error_code':400,'description':'fixture token=123:fake'}).encode()
            self.send_response(200)
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if method == 'getFile':
            result = {'file_id':'fixture','file_unique_id':'fixture','file_path':'files/fixture.txt'}
        elif method == 'getMe':
            result = {'id':123,'is_bot':True,'first_name':'Fixture','username':'fixture_bot'}
        elif method == 'getUpdates':
            POLLS.append(self.path.split('/')[1])
            time.sleep(.15)
            offset = body.get('offset', 0)
            # Telegram forgets updates acknowledged by an offset, including across pollers.
            UPDATES[:] = [x for x in UPDATES if x['update_id'] >= offset]
            result = list(UPDATES)
        elif method in ('sendMessage','sendDocument','sendPhoto'):
            SENDS.append({'method':method, **body})
            result = {'message_id':len(SENDS),'date':1,'chat':{'id':-100,'type':'supergroup'},'text':body.get('text','')}
        else: result = True
        payload = json.dumps({'ok':True,'result':result}).encode()
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(payload)))
        self.end_headers()
        try: self.wfile.write(payload)
        except BrokenPipeError: pass

def incoming(thread, text, user=7):
    global UPDATE_ID
    UPDATE_ID += 1
    UPDATES.append({'update_id':UPDATE_ID,'message':{'message_id':UPDATE_ID,'date':int(time.time()),'from':{'id':user,'is_bot':False,'first_name':'Fixture'},'chat':{'id':-100,'type':'supergroup'},'is_topic_message':True,'message_thread_id':thread,'text':text}})

class MCP:
    def __init__(self, key, adapter, queue_path=None):
        repo = ROOT / key
        if not repo.exists(): init_repo(repo)
        env = isolated_env(ROOT, STATE)
        env.update(CLAUDE_PROJECT_DIR=str(repo), TELEGRAM_API_ROOT=f'http://127.0.0.1:{telegram.server_port}/{adapter}')
        # Fully isolated Codex config; fake executable rejects any credential leak.
        env['CODEX_HOME'] = str(ROOT / 'codex-home')
        env['PATH'] = str(queue_path) if queue_path is not None else str(ROOT / 'bin') + os.pathsep + env['PATH']
        self.messages, self.logs = [], []
        self.serial = 0
        entry = HERE/'server.ts' if adapter == 'codex' else HERE.parent/'server.ts'
        self.p = subprocess.Popen([shutil.which('bun'), str(entry)], cwd=repo, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        PROCESSES.append(self.p)
        def reader():
            for line in self.p.stdout: self.messages.append(json.loads(line))
        def errors():
            for line in self.p.stderr: self.logs.append(line)
        threading.Thread(target=reader, daemon=True).start()
        threading.Thread(target=errors, daemon=True).start()
        self.initialize = self.request('initialize', {'protocolVersion':'2025-03-26','capabilities':{},'clientInfo':{'name':'fixture','version':'1'}})
        self.send({'jsonrpc':'2.0','method':'notifications/initialized'})
    def send(self, message):
        self.p.stdin.write(json.dumps(message)+'\n'); self.p.stdin.flush()
    def request(self, method, params):
        self.serial += 1
        serial = self.serial
        self.send({'jsonrpc':'2.0','id':serial,'method':method,'params':params})
        result = wait_for(lambda:next((m for m in self.messages if m.get('id')==serial),None), method)
        assert 'error' not in result, result
        return result['result']
    def tool(self, name, **args): return self.request('tools/call', {'name':name,'arguments':args})
    def stop(self):
        self.p.terminate(); self.p.wait(timeout=10)

def queued():
    path = ROOT / 'queue.jsonl'
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

def quarantined(content):
    return any(json.loads(path.read_text()).get('params',{}).get('content') == content for path in (STATE/'dead'/'B').glob('*.json'))

def main():
    global telegram
    telegram = ThreadingHTTPServer(('127.0.0.1',0), Telegram)
    threading.Thread(target=telegram.serve_forever, daemon=True).start()
    (ROOT/'bin').mkdir()
    fake = ROOT/'bin'/'codex'
    fake.write_text('''#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
assert not any(k.startswith('TELEGRAM_') for k in os.environ)
root = Path(__file__).resolve().parent.parent
args = sys.argv[1:]
assert args[:2] == ['queue','--thread'] and args[3] == '--message'
if 'EXHAUST_RETRY' in args[4]:
    with (root/'failed-attempts.jsonl').open('a') as log: log.write(json.dumps(time.monotonic())+'\\n')
    sys.exit(1)
if 'MISSING_THREAD' in args[4]:
    sys.stderr.write('Error: no rollout found for thread id ' + args[2])
    sys.exit(1)
if (root/'reject').exists(): sys.exit(1)
with (root/'queue.jsonl').open('a') as log: log.write(json.dumps(args)+'\\n')
if 'CODEX_LEADER_LOCAL' in args[4]:
    (root/'admission-pending').touch()
    while not (root/'release-admission').exists(): time.sleep(.02)

''')
    fake.chmod(0o700)
    record('scratch', directory=str(ROOT), codex='recording executable (not a real TUI)')
    try:
        claude = MCP('A', 'claude')
        wait_for(lambda:'claude' in POLLS, 'Claude leader')
        receipts = STATE/'codex-admitted'
        receipts.mkdir(mode=0o755)
        receipts.chmod(0o755)
        codex = MCP('B', 'codex')
        assert receipts.stat().st_mode & 0o777 == 0o700, 'Receipt root must be private even if already present'
        assert '[Telegram' in codex.initialize['instructions']
        names = {x['name'] for x in codex.request('tools/list', {})['tools']}
        assert {'telegram_bind','reply','react','edit_message','download_attachment'} <= names
        unbound = codex.tool('reply',chat_id='-100',text='UNBOUND')
        assert unbound['isError'] and 'Call telegram_bind first' in json.dumps(unbound), unbound
        invalid = codex.tool('telegram_bind',thread_id='latest')
        assert invalid['isError'] and 'UUID' in json.dumps(invalid), invalid
        incoming(22,'CLAUDE_TO_CODEX')
        wait_for(lambda:list((STATE/'spool'/'B').glob('*.json')), 'unbound retention')
        time.sleep(1.2)
        assert not queued()
        assert not codex.tool('telegram_bind',thread_id='00000000-0000-4000-8000-000000000001').get('isError')
        assert not codex.tool('telegram_bind',thread_id='00000000-0000-4000-8000-000000000001').get('isError')
        receipt = json.loads((STATE/'bindings'/'B.json').read_text())
        assert receipt['adapter'] == 'codex' and receipt['sessionID'] == '00000000-0000-4000-8000-000000000001', receipt
        assert receipt['key'] == 'B' and Path(receipt['directory']).name == 'B', receipt
        assert (STATE/'bindings'/'B.json').stat().st_mode & 0o777 == 0o600
        changed = codex.tool('telegram_bind',thread_id='00000000-0000-4000-8000-000000000002')
        assert changed['isError'] and 'restart' in json.dumps(changed), changed
        wait_for(lambda:len(queued())==1, 'Codex admission')
        assert queued()[0][2] == '00000000-0000-4000-8000-000000000001'
        assert 'CLAUDE_TO_CODEX' in queued()[0][4]
        assert set(POLLS) == {'claude'}, POLLS
        assert not codex.tool('reply',chat_id='-100',message_thread_id='22',text='CODEX_REPLY').get('isError')
        assert any(s.get('text')=='CODEX_REPLY' and str(s.get('message_thread_id'))=='22' for s in SENDS)
        failed = codex.tool('reply',chat_id='-100',message_thread_id='22',text='FAIL_SECRET_REPLY')
        assert failed.get('isError') and 'fixture token=' in json.dumps(failed) and '123:fake' not in json.dumps(failed), failed
        record('claude-to-codex-pass')
        replay = STATE/'spool'/'B'/'replay.json'
        replay.write_text(json.dumps({'method':'notifications/claude/channel','params':{'content':'CLAUDE_TO_CODEX','meta':{'chat_id':'-100','message_id':'1','message_thread_id':'22'}}}))
        wait_for(lambda:not replay.exists(), 'idempotent replay')
        assert len(queued()) == 1
        incoming(22,'REJECTED',user=8)
        time.sleep(.8)
        assert len(queued()) == 1
        duplicate = MCP('B','codex')
        assert not duplicate.tool('telegram_bind',thread_id='00000000-0000-4000-8000-000000000002').get('isError')
        assert duplicate.tool('reply',chat_id='-100',text='DUPLICATE_REPLY')['isError'], 'Binding must not grant ownership'
        assert len(queued()) == 1, 'Bound duplicate must not consume the owner spool'
        codex.stop()
        wait_for(lambda:any('after the previous owner left' in line for line in duplicate.logs), 'duplicate claims released repo')
        incoming(22,'DUPLICATE_TAKEOVER')
        wait_for(lambda:len(queued())==2, 'duplicate drains spool with previously saved binding')
        assert queued()[-1][2] == '00000000-0000-4000-8000-000000000002'
        assert 'DUPLICATE_TAKEOVER' in queued()[-1][4]
        codex = duplicate
        record('duplicate-prebound-owner-exit-takeover-pass')
        (ROOT/'reject').touch()
        incoming(22,'RETRY_QUEUE')
        wait_for(lambda:any('did not admit' in line for line in codex.logs), 'failed queue')
        assert list((STATE/'spool'/'B').glob('*.json'))
        (ROOT/'reject').unlink()
        wait_for(lambda:len(queued())==3, 'retry queue')
        record('retention-retry-replay-allowlist-duplicate-pass')
        incoming(22,'MISSING_THREAD')
        wait_for(lambda:list((STATE/'dead'/'B').glob('*.json')), 'missing thread quarantined immediately', timeout=4)
        incoming(22,'AFTER_MISSING')
        wait_for(lambda:len(queued())==4, 'message after missing thread')
        record('missing-thread-quarantine-pass')
        claude.stop()
        wait_for(lambda:'codex' in POLLS, 'Codex takes leadership', timeout=12)
        follower = MCP('A','claude')
        incoming(11,'CODEX_TO_CLAUDE')
        wait_for(lambda:any('CODEX_TO_CLAUDE' in json.dumps(m) for m in follower.messages), 'Codex leader to Claude')
        assert not follower.tool('reply',chat_id='-100',message_thread_id='11',text='CLAUDE_REPLY').get('isError')
        incoming(22,'CODEX_LEADER_LOCAL')
        wait_for(lambda:len(queued())==5, 'Codex leader local queue call')
        wait_for(lambda:(ROOT/'admission-pending').exists(), 'queue paused before exit')
        # Recording argv is not admission: queue must exit, persist its receipt,
        # and let the router acknowledge this exact spool file before restart.
        pending_admission = next(path for path in (STATE/'spool'/'B').glob('*.json') if json.loads(path.read_text()).get('params',{}).get('content') == 'CODEX_LEADER_LOCAL')
        (ROOT/'release-admission').touch()
        wait_for(lambda:not pending_admission.exists(), 'queue admission fully acknowledged before restart')
        record('codex-to-claude-pass')
        codex.stop()
        restarted = MCP('B','codex')
        restarted.tool('telegram_bind',thread_id='00000000-0000-4000-8000-000000000003')
        replay.write_text(json.dumps({'method':'notifications/claude/channel','params':{'content':'CLAUDE_TO_CODEX','meta':{'chat_id':'-100','message_id':'1','message_thread_id':'22'}}}))
        wait_for(lambda:not replay.exists(), 'persistent replay receipt')
        assert len(queued()) == 5
        incoming(22,'EXHAUST_RETRY')
        wait_for(lambda:(ROOT/'failed-attempts.jsonl').exists(), 'first transient failure')
        incoming(22,'AFTER_TRANSIENT')
        wait_for(lambda:len(queued())==6, 'healthy message during backoff', timeout=4)
        wait_for(lambda:quarantined('EXHAUST_RETRY'), 'five failures quarantined', timeout=25)
        attempts = [json.loads(line) for line in (ROOT/'failed-attempts.jsonl').read_text().splitlines()]
        assert len(attempts)==5, attempts
        assert all(later-earlier >= delay-.1 for earlier,later,delay in zip(attempts,attempts[1:],[1,2,4,8])), attempts
        record('backoff-and-exhaustion-pass')
        restarted.stop()
        absent = MCP('B','codex', ROOT/'empty-bin')
        absent.tool('telegram_bind',thread_id='00000000-0000-4000-8000-000000000004')
        incoming(22,'MISSING_EXECUTABLE')
        wait_for(lambda:quarantined('MISSING_EXECUTABLE'), 'missing codex executable quarantined', timeout=4)
        assert any('executable was not found' in line for line in absent.logs)
        record('missing-executable-quarantine-pass')
        record('PASS', checks=['Claude leader to Codex follower','Codex takeover to Claude follower','one poller','MCP tools and topic reply','unbound retention','queue retry','stable persistent receipt','sender allowlist','duplicate retains bind and takes over after owner exit','immutable binding','missing thread and executable quarantine','five failures with exponential backoff','healthy message during backoff','tool error causes'])
    finally:
        for process in PROCESSES:
            if process.poll() is None: process.terminate()
        for process in PROCESSES:
            try: process.wait(timeout=10)
            except subprocess.TimeoutExpired: process.kill(); process.wait()
        telegram.shutdown()
        ROOT.joinpath('evidence.json').write_text(json.dumps(TRACE,indent=2))
        for name in ['claude','codex','duplicate','follower','restarted','absent']:
            inst = locals().get(name)
            if inst: ROOT.joinpath(name+'.log').write_text(''.join(inst.logs))
        assert not list((STATE/'claims').glob('*/*')), 'Claims must be removed'
        record('stopped', scratch=str(ROOT))

if __name__ == '__main__':
    main()
