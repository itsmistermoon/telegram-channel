#!/usr/bin/env python3
"""Real OpenCode servers + deterministic HTTP fixture; no credentials/model/Telegram."""
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sys
sys.dont_write_bytecode = True
from fixture_env import isolated_env

HERE = Path(__file__).resolve().parent
ROOT = Path(tempfile.mkdtemp(prefix='opencode-telegram-channel-'))
STATE = ROOT / 'channel'
STATE.mkdir()
STATE.joinpath('access.json').write_text(json.dumps({'dmPolicy':'allowlist','allowFrom':['7'],'groups':{'-100':{'requireMention':False,'allowFrom':['7']}},'pending':{}}))
STATE.joinpath('topics.tsv').write_text('A\t11\nB\t22\nC\t33\n')
TRACE = []
GATE_ENTERED = threading.Event()
GATE_RELEASE = threading.Event()
GATED = set()
PROCESSES = []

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

class Mock(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        sid = self.headers.get('x-proto-session', 'missing')
        messages = body.get('messages', [])
        user = next((m for m in reversed(messages) if m['role'] == 'user'), {})
        text = user.get('content', '')
        if isinstance(text, list):
            text = '\n'.join(x.get('text', '') for x in text)
        record('model-request', sessionID=sid, lastRole=messages[-1]['role'], text=text)
        if 'BUSY_BASE' in text and sid not in GATED:
            GATED.add(sid)
            GATE_ENTERED.set()
            if not GATE_RELEASE.wait(30):
                raise RuntimeError('Gate was not released by verifier')
        if messages[-1]['role'] == 'tool':
            delta, finish = {'content': 'Done.'}, 'stop'
        else:
            match = re.search(r'chat_id=(\S+) message_thread_id=([^\]]+)', text)
            chat, topic = match.groups() if match else ('sim-A', 'A')
            args = json.dumps({'chat_id': chat, 'message_thread_id': topic, 'text': text.split('\n')[1] if '\n' in text else text, **({'files':[str(ROOT/'answer.txt')]} if 'FILE_REPLY' in text else {})})
            delta = {'tool_calls': [{'index': 0, 'id': 'call_' + str(time.time_ns()), 'type': 'function', 'function': {'name': 'reply', 'arguments': args}}]}
            finish = 'tool_calls'
        chunks = [
            {'id': 'proto', 'object': 'chat.completion.chunk', 'created': int(time.time()), 'model': 'mock', 'choices': [{'index': 0, 'delta': {'role': 'assistant', **delta}, 'finish_reason': None}]},
            {'id': 'proto', 'object': 'chat.completion.chunk', 'created': int(time.time()), 'model': 'mock', 'choices': [{'index': 0, 'delta': {}, 'finish_reason': finish}], 'usage': {'prompt_tokens': 1, 'completion_tokens': 1, 'total_tokens': 2}},
        ]
        payload = ''.join('data: ' + json.dumps(x) + '\n\n' for x in chunks) + 'data: [DONE]\n\n'
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(len(payload.encode())))
        self.end_headers()
        self.wfile.write(payload.encode())

class Instance:
    def __init__(self, key):
        self.repo = ROOT / key
        self.repo.mkdir()
        init_repo(self.repo)
        xdg = ROOT / ('xdg-' + key)
        env = isolated_env(ROOT, STATE)
        for kind in ['DATA', 'STATE', 'CONFIG', 'CACHE']:
            env['XDG_' + kind + '_HOME'] = str(xdg / kind.lower())
        config = xdg / 'config' / 'opencode'
        config.mkdir(parents=True)
        config.joinpath('opencode.json').write_text(json.dumps({'plugins': [
            {'package': str(HERE), 'options': {'stateDir': str(STATE), 'apiRoot': f'http://127.0.0.1:{telegram.server_port}/open'}},
            {'package': str(HERE / 'mock-provider'), 'options': {'baseURL': f'http://127.0.0.1:{mock.server_port}/v1'}},
        ]}))
        self.password = None
        self.url = None
        self.logs = []
        self.p = subprocess.Popen(['opencode', 'serve', '--hostname', '127.0.0.1', '--port', '0'], cwd=self.repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        PROCESSES.append(self.p)
        def reader():
            for line in self.p.stdout:
                if line.startswith('server password '):
                    self.password = line.strip().split(' ', 2)[2]
                else:
                    self.logs.append(line)
                    if line.startswith('server listening on '):
                        self.url = line.strip().split(' ', 3)[3]
        threading.Thread(target=reader, daemon=True).start()
        wait_for(lambda: self.password and self.url, 'server ' + key)
        record('server', key=key, pid=self.p.pid, url=self.url, repo=str(self.repo))

    def api(self, method, path, data=None):
        auth = base64.b64encode(('opencode:' + self.password).encode()).decode()
        req = urllib.request.Request(self.url + path, data=json.dumps(data).encode() if data is not None else None, method=method, headers={'Authorization': 'Basic ' + auth, 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raise RuntimeError(f'{method} {path}: {e.code} {e.read().decode()}') from None

    def session(self, title, directory=None):
        payload = {'title': title, 'model': {'providerID': 'telegram-proto', 'id': 'mock'}}
        if directory:
            payload['location'] = {'directory': str(directory)}
        return self.api('POST', '/api/session', payload)['data']['id']

    def bind(self, sid, directory=None):
        self.api('POST', f'/api/session/{sid}/command', {'name': 'telegram-bind', 'text': ''})
        directory = directory or self.repo
        receipt = json.loads((STATE/'bindings'/(directory.name+'.json')).read_text())
        assert receipt['adapter'] == 'opencode' and receipt['sessionID'] == sid, receipt
        assert Path(receipt['directory']).resolve() == directory.resolve() and receipt['key'] == directory.name, receipt
        assert (STATE/'bindings'/(directory.name+'.json')).stat().st_mode & 0o777 == 0o600

    def context(self, sid):
        return self.api('GET', f'/api/session/{sid}/context')['data']

    def idle(self, sid):
        self.api('POST', f'/api/experimental/session/{sid}/wait', {})
        return self.api('GET', f'/api/session/{sid}')['data']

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
        if method == 'getFile' and body.get('file_id') == 'error-secret':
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
            result = [x for x in UPDATES if x['update_id'] >= offset]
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

class Claude:
    def __init__(self):
        repo = ROOT / 'A'
        if not repo.exists(): init_repo(repo)
        env = isolated_env(ROOT, STATE)
        env.update(CLAUDE_PROJECT_DIR=str(repo),TELEGRAM_API_ROOT=f'http://127.0.0.1:{telegram.server_port}/claude')
        self.messages = []
        self.logs = []
        self.p = subprocess.Popen(['bun',str(HERE.parent/'server.ts')],cwd=repo,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        PROCESSES.append(self.p)
        def read():
            for line in self.p.stdout:
                self.messages.append(json.loads(line))
        def errors():
            for line in self.p.stderr: self.logs.append(line)
        threading.Thread(target=read,daemon=True).start()
        threading.Thread(target=errors,daemon=True).start()
        self.send({'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26','capabilities':{},'clientInfo':{'name':'fixture','version':'1'}}})
        wait_for(lambda:any(x.get('id')==1 for x in self.messages),'Claude initialization')
        self.send({'jsonrpc':'2.0','method':'notifications/initialized'})
    def send(self, message):
        self.p.stdin.write(json.dumps(message)+'\n'); self.p.stdin.flush()
    def stop(self):
        self.p.terminate(); self.p.wait(timeout=10)

mock = ThreadingHTTPServer(('127.0.0.1',0), Mock)
telegram = ThreadingHTTPServer(('127.0.0.1',0), Telegram)
for fixture in [mock,telegram]: threading.Thread(target=fixture.serve_forever,daemon=True).start()
record('scratch',directory=str(ROOT))
try:
    claude = Claude()
    wait_for(lambda:'claude' in POLLS,'Claude leader')
    b = Instance('B')
    sb = b.session('Telegram B')
    b.api('GET', '/api/command')
    wait_for(lambda:list((STATE/'claims'/'B').glob('*')),'OpenCode claim')
    heartbeat_files = [STATE/'bot.pid', STATE/'owners'/'B', STATE/'claims'/'B'/str(b.p.pid), STATE/'claims'/'A'/str(claude.p.pid)]
    heartbeat_initial = {path:path.stat().st_mtime_ns for path in heartbeat_files}
    incoming(22,'CLAUDE_TO_OPENCODE')
    wait_for(lambda:list((STATE/'spool'/'B').glob('*.json')),'unbound spool')
    time.sleep(3.2)
    assert sum('Run /telegram-bind' in line for line in b.logs)==1, b.logs
    assert not SENDS, 'An unbound session must not admit a message'
    b.bind(sb)
    wait_for(lambda:any(x.get('text')=='CLAUDE_TO_OPENCODE' for x in SENDS),'Claude leader routes to OpenCode and real reply')
    assert set(POLLS)=={'claude'}, POLLS
    assert any(str(x.get('message_thread_id'))=='22' for x in SENDS)
    record('claude-leader-pass',sends=SENDS)
    b.idle(sb)
    # Recreate a file after admission, as if the process had crashed before unlink.
    replay = STATE/'spool'/'B'/'replay.json'
    replay.write_text(json.dumps({'method':'notifications/claude/channel','params':{'content':'CLAUDE_TO_OPENCODE','meta':{'chat_id':'-100','message_id':'1','message_thread_id':'22','topic':'B'}}}))
    wait_for(lambda:not replay.exists(),'idempotent replay acknowledgment')
    b.idle(sb)
    assert sum(x.get('text')=='CLAUDE_TO_OPENCODE' for x in SENDS)==1
    record('replay-pass')
    ROOT.joinpath('answer.txt').write_text('fixture file')
    incoming(22,'FILE_REPLY')
    wait_for(lambda:any(x.get('method')=='sendDocument' for x in SENDS),'OpenCode sends real file through fake Bot API')
    assert any('22' in x.get('multipart','') for x in SENDS if x['method']=='sendDocument')
    record('opencode-file-pass')
    # A rejected sender must not reach the model.
    incoming(22,'REJECTED_SENDER',user=8)
    time.sleep(1)
    assert 'REJECTED_SENDER' not in json.dumps(b.context(sb))
    # Stop the leader, then start a Claude follower after OpenCode has taken over.
    wait_for(lambda:all(path.stat().st_mtime_ns > previous for path,previous in heartbeat_initial.items()),'leader and claim heartbeat',timeout=7)
    record('heartbeat-pass')
    claude.stop()
    wait_for(lambda:'open' in POLLS,'OpenCode takeover',timeout=12)
    follower = Claude()
    incoming(11,'OPENCODE_TO_CLAUDE')
    wait_for(lambda:any('OPENCODE_TO_CLAUDE' in json.dumps(x) for x in follower.messages),'OpenCode leader routes to Claude')
    record('opencode-leader-pass',notifications=[x for x in follower.messages if x.get('method')=='notifications/claude/channel'])
    assert sum(x.get('text')=='CLAUDE_TO_OPENCODE' for x in SENDS)==1
    attachment = ROOT / 'answer.txt'
    attachment.write_text('fixture file')
    follower.send({'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':'reply','arguments':{'chat_id':'-100','message_thread_id':'11','text':'CLAUDE_REPLY','files':[str(attachment)]}}})
    result = wait_for(lambda:next((x for x in follower.messages if x.get('id')==2),None),'Claude reply with file')
    assert not result.get('result',{}).get('isError'), result
    assert sum(x.get('method')=='sendDocument' for x in SENDS)==2
    assert any(x.get('text')=='CLAUDE_REPLY' and str(x.get('message_thread_id'))=='11' for x in SENDS)
    follower.send({'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'download_attachment','arguments':{'file_id':'fixture'}}})
    downloaded = wait_for(lambda:next((x for x in follower.messages if x.get('id')==3),None),'download through configured API root')
    assert not downloaded['result'].get('isError'), downloaded
    download_path = Path(downloaded['result']['content'][0]['text'])
    assert download_path.resolve().is_relative_to(ROOT.resolve())
    assert download_path.read_text() == 'fixture download'
    assert DOWNLOADS and DOWNLOADS[-1].startswith('/claude/file/')
    follower.send({'jsonrpc':'2.0','id':4,'method':'tools/call','params':{'name':'download_attachment','arguments':{'file_id':'error-secret'}}})
    failed = wait_for(lambda:next((x for x in follower.messages if x.get('id')==4),None),'redacted download error')
    assert failed['result'].get('isError') and '123:fake' not in json.dumps(failed)
    record('download-root-redaction-pass')
    # Unsupported OpenCode attachments are quarantined once and do not block text.
    global_update = {'update_id':UPDATE_ID+1,'message':{'message_id':UPDATE_ID+1,'date':int(time.time()),'from':{'id':7,'is_bot':False,'first_name':'Fixture'},'chat':{'id':-100,'type':'supergroup'},'is_topic_message':True,'message_thread_id':22,'document':{'file_id':'fixture','file_unique_id':'fixture','file_name':'fixture.txt'}}}
    UPDATE_ID += 1
    UPDATES.append(global_update)
    wait_for(lambda:list((STATE/'dead'/'B').glob('*.json')),'unsupported attachment quarantined')
    incoming(22,'AFTER_ATTACHMENT')
    wait_for(lambda:any(x.get('text')=='AFTER_ATTACHMENT' for x in SENDS),'text after unsupported attachment')
    time.sleep(1.2)
    assert sum('quarantined' in line for line in b.logs)==1
    record('dead-letter-pass')
    # Verify steer admission in a busy real session.
    incoming(22,'BUSY_BASE')
    wait_for(GATE_ENTERED.is_set,'busy provider')
    incoming(22,'STEER_NOW')
    inbox = wait_for(lambda:(x if (x:=b.api('GET',f'/api/session/{sb}/inbox')['data']) else None),'steer inbox')
    assert any(x['delivery']=='steer' for x in inbox)
    record('steer-pass',inbox=inbox)
    GATE_RELEASE.set()
    wait_for(lambda:any(x.get('text')=='STEER_NOW' for x in SENDS),'steered reply')
    cdir = ROOT/'C'
    init_repo(cdir)
    sc = b.session('C on same server', cdir)
    b.bind(sc, cdir)
    incoming(33,'ONLY_C')
    wait_for(lambda:any(x.get('text')=='ONLY_C' for x in SENDS),'second location in one server')
    assert 'ONLY_C' not in json.dumps(b.context(sb))
    assert sum('leader for routing' in line for line in b.logs)==1
    record('multi-location-pass')
    record('PASS',checks=['Claude leader to real OpenCode follower','OpenCode takeover to Claude follower','one poller','sender allowlist','topic reply','file reply','busy steer','unbound retention','idempotent replay','multiple locations one poller','download API root and redaction','dead-letter without queue blocking'])
finally:
    GATE_RELEASE.set()
    for p in PROCESSES:
        if p.poll() is None: p.terminate()
    for p in PROCESSES:
        try: p.wait(timeout=10)
        except subprocess.TimeoutExpired: p.kill(); p.wait()
    for fixture in [mock,telegram]: fixture.shutdown()
    ROOT.joinpath('evidence.json').write_text(json.dumps(TRACE,indent=2))
    for name in ['b','claude','follower']:
        inst = locals().get(name)
        if inst: ROOT.joinpath(name+'.log').write_text(''.join(inst.logs))
    assert not list((STATE/'claims').glob('*/*')), 'Claims must be removed on cleanup'
    record('stopped',scratch=str(ROOT))
