#!/usr/bin/env python3
"""Real Codex TUI/queue/MCP + local model and Bot API; no credentials."""
import fcntl
import json
import os
import pty
import re
import select
import struct
import subprocess
import termios
import threading
import time
import sys
sys.dont_write_bytecode = True
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import verify as fixture

ROOT, STATE = fixture.ROOT, fixture.STATE
REQUESTS = []
BOUND = threading.Event()
BUSY = threading.Event()
RELEASE = threading.Event()

class Model(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        REQUESTS.append(body)
        ROOT.joinpath('model-requests.json').write_text(json.dumps(REQUESTS, indent=2))
        inputs = body.get('input', [])
        names = []
        for tool in body.get('tools', []):
            if tool.get('type') == 'namespace':
                names.extend(tool['name']+'.'+child['name'] for child in tool.get('tools', []))
            else: names.append(tool.get('name',''))
        text = json.dumps(inputs)
        def call(suffix, args):
            name = next(name for name in names if name.endswith(suffix))
            namespace, _, local_name = name.rpartition('.')
            return {'id':'fc_'+str(time.time_ns()), 'type':'function_call','call_id':'call_'+str(time.time_ns()),'name':local_name or name,**({'namespace':namespace} if namespace else {}),'arguments':json.dumps(args),'status':'completed'}
        if not BOUND.is_set():
            rollout = next((ROOT/'codex-home'/'sessions').rglob('rollout-*.jsonl'))
            thread = json.loads(rollout.read_text().splitlines()[0])['payload']['id']
            item = call('telegram_bind', {'thread_id':thread})
            BOUND.set()
        elif inputs and inputs[-1].get('type') == 'function_call_output':
            item = {'id':'m_'+str(time.time_ns()),'type':'message','role':'assistant','content':[{'type':'output_text','text':'READY','annotations':[]}],'status':'completed'}
        elif 'REAL_QUEUE' in text or 'BUSY_BASE' in text or 'AFTER_BUSY' in text:
            # Pick only the newest user input, so previous messages cannot cause a reply.
            latest = next((json.dumps(x) for x in reversed(inputs) if x.get('role')=='user'), '')
            if 'BUSY_BASE' in latest:
                BUSY.set()
                if not RELEASE.wait(30): raise RuntimeError('Busy gate timed out')
            marker = 'AFTER_BUSY' if 'AFTER_BUSY' in latest else 'BUSY_BASE' if 'BUSY_BASE' in latest else 'REAL_QUEUE'
            item = call('reply', {'chat_id':'-100','message_thread_id':'22','text':marker})
        else:
            item = {'id':'m_'+str(time.time_ns()),'type':'message','role':'assistant','content':[{'type':'output_text','text':'READY','annotations':[]}],'status':'completed'}
        response = {'id':'r_'+str(time.time_ns()),'object':'response','status':'completed','output':[item],'usage':{'input_tokens':1,'output_tokens':1,'total_tokens':2}}
        events = [
            {'type':'response.created','response':{**response,'status':'in_progress','output':[]}},
            {'type':'response.output_item.done','output_index':0,'item':item},
            {'type':'response.completed','response':response},
        ]
        data = ''.join('event: '+e['type']+'\ndata: '+json.dumps(e)+'\n\n' for e in events).encode()
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

model = ThreadingHTTPServer(('127.0.0.1',0), Model)
telegram = ThreadingHTTPServer(('127.0.0.1',0), fixture.Telegram)
fixture.telegram = telegram
for server in (model,telegram): threading.Thread(target=server.serve_forever,daemon=True).start()
repo = ROOT/'B'
fixture.init_repo(repo)
home = ROOT/'codex-home'
home.mkdir()
# TOML strings are JSON-compatible for these local paths.
q = json.dumps
home.joinpath('config.toml').write_text(f'''model = "fixture"
model_provider = "fixture"
[model_providers.fixture]
name = "fixture"
base_url = "http://127.0.0.1:{model.server_port}/v1"
wire_api = "responses"
requires_openai_auth = false
[mcp_servers.telegram]
command = "bun"
args = [{q(str(fixture.HERE/'server.ts'))}]
[mcp_servers.telegram.env]
CODEX_HOME = {q(str(home))}
TELEGRAM_STATE_DIR = {q(str(STATE))}
TELEGRAM_API_ROOT = "http://127.0.0.1:{telegram.server_port}/codex"
TELEGRAM_BOT_TOKEN = "123:fake"
[projects.{q(str(repo))}]
trust_level = "trusted"
''')
env = fixture.isolated_env(ROOT, STATE)
env = {key:value for key,value in env.items() if not key.startswith(('CODEX_','OPENAI_'))}
env.update(CODEX_HOME=str(home), TERM='xterm-256color')
master, slave = pty.openpty()
fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH',40,140,0,0))
p = None
terminal = bytearray()
stop_reader = threading.Event()
def read_terminal():
    approval_screen = bytearray()
    while not stop_reader.is_set():
        if select.select([master],[],[],.1)[0]:
            try: data = os.read(master,65536)
            except OSError: return
            terminal.extend(data)
            ROOT.joinpath('terminal.log').write_bytes(terminal)
            approval_screen.extend(data)
            screen = re.sub(rb'\x1b\[[0-?]*[ -/]*[@-~]', b'', bytes(approval_screen))
            if b'Allow the telegram MCP server' in screen and b'enter to submit' in screen:
                # Only this disposable TUI and its local fake Bot API are approved.
                time.sleep(.2)
                os.write(master,b'1\r\x1b[13u')
                ROOT.joinpath('approval-sent').touch()
                approval_screen.clear()
            if b'\x1b[6n' in data: os.write(master,b'\x1b[1;1R')
def terminal_session():
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)

try:
    claude = fixture.MCP('A','claude')
    fixture.wait_for(lambda:'claude' in fixture.POLLS, 'Claude leader')
    p = subprocess.Popen(['codex','--no-alt-screen','-C',str(repo),'Bind Telegram now, then say READY.'], env=env, stdin=slave, stdout=slave, stderr=slave, preexec_fn=terminal_session)
    os.close(slave)
    threading.Thread(target=read_terminal,daemon=True).start()
    fixture.wait_for(lambda:BOUND.is_set() or p.poll() is not None,'real Codex startup')
    if p.poll() is not None:
        raise RuntimeError('Codex TUI exited; inspect terminal.log (sandbox may deny ps for daemon startup)')
    fixture.wait_for(lambda:any('Telegram bound for B' in json.dumps(r.get('input',[])) for r in REQUESTS),'real MCP bind')
    fixture.record('real-bind-pass')
    fixture.incoming(22,'REAL_QUEUE')
    fixture.wait_for(lambda:any(s.get('text')=='REAL_QUEUE' for s in fixture.SENDS),'real idle queue and MCP reply')
    assert set(fixture.POLLS)=={'claude'}
    fixture.record('real-idle-queue-reply-pass')
    fixture.incoming(22,'BUSY_BASE')
    fixture.wait_for(BUSY.is_set,'real busy turn')
    fixture.incoming(22,'AFTER_BUSY')
    fixture.wait_for(lambda:not list((STATE/'spool'/'B').glob('*.json')),'busy queue admission')
    RELEASE.set()
    fixture.wait_for(lambda:any(s.get('text')=='AFTER_BUSY' for s in fixture.SENDS),'queued turn after busy turn')
    fixture.record('real-busy-queue-pass')
    claude.stop()
    fixture.wait_for(lambda:'codex' in fixture.POLLS,'real Codex takeover',timeout=12)
    follower = fixture.MCP('A','claude')
    fixture.incoming(11,'REAL_CODEX_TO_CLAUDE')
    fixture.wait_for(lambda:any('REAL_CODEX_TO_CLAUDE' in json.dumps(m) for m in follower.messages),'real Codex leader to Claude')
    fixture.record('PASS', checks=['real Codex TUI','real MCP bind and reply','real idle queue','real busy queue','Claude leader to Codex follower','Codex leader to Claude follower'])
finally:
    RELEASE.set()
    if p and p.poll() is None:
        try:
            os.write(master,b'\x03')
            time.sleep(.3)
            if p.poll() is None: os.write(master,b'\x03')
        except OSError: pass
        try: p.wait(timeout=10)
        except subprocess.TimeoutExpired: p.terminate(); p.wait(timeout=10)
    stop_reader.set()
    ROOT.joinpath('terminal.log').write_bytes(terminal)
    for process in fixture.PROCESSES:
        if process.poll() is None: process.terminate()
        process.wait(timeout=10)
    # Stop only the daemon of this scratch CODEX_HOME, never the user's daemon.
    subprocess.run(['codex','app-server','daemon','stop'], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    os.close(master)
    for server in (model,telegram): server.shutdown()
    ROOT.joinpath('evidence.json').write_text(json.dumps(fixture.TRACE,indent=2))
    fixture.wait_for(lambda:not list((STATE/'claims').glob('*/*')),'claims removed on cleanup')
    print('Evidence:',ROOT,flush=True)
