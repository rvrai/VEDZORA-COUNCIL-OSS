"""Council-local pinned text inference. No tools, network endpoint, shell, or private-context access."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import tarfile
import tempfile
import time
import unicodedata

ARCHIVE_SHA='783b66dc63f09d61b4027d48a7895e9fc18d2c166a8cae3a82ac663aea980429'
CLI_SHA='7e955bf824571eaffc91f4b419f12a88f6a8648a36b199b054043517faa5d670'
MODELS={
 'qwen3-0.6b-q4km':('Qwen3-0.6B-Q4_K_M.gguf','b0638f08417a2d3c8652760462eb5407c6e30173cf9608ad0820757a281eea0e'),
 'qwen3-1.7b-q4km':('Qwen3-1.7B-Q4_K_M.gguf','d2387ca2dbfee2ffabce7120d3770dadca0b293052bc2f0e138fdc940d9bc7b5'),
}
ROLES={'ceo','hr','cto','developer','tester','designer','security_specialist','senior_developer','junior_developer'}
CONTEXT=4096
MARK='COUNCIL_END_TEXT'

class ProviderError(RuntimeError):pass

def digest(stream):
    h=hashlib.sha256()
    for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

def checked_path(value,name,directory=False):
    if type(value) is not str:raise ProviderError('explicit absolute path required')
    p=Path(value)
    if not p.is_absolute() or p.name!=name or p.resolve(strict=True)!=p:raise ProviderError('canonical pinned path required')
    s=p.lstat()
    if not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)) or s.st_mode&(stat.S_IWGRP|stat.S_IWOTH):
        raise ProviderError('unsafe artifact permissions')
    return p

def verify_bundle(runtime,archive):
    # Validate every dynamic library and link against the pinned official archive.
    with archive.open('rb') as f:
        if digest(f)!=ARCHIVE_SHA:raise ProviderError('runtime archive mismatch')
        f.seek(0);expected=set()
        with tarfile.open(fileobj=f,mode='r|gz') as tar:
            for m in tar:
                prefix='llama-b13695/'
                if not m.name.startswith(prefix):continue
                name=m.name[len(prefix):]
                if '/' in name or not (name.startswith('lib') or name in {'llama-cli','LICENSE'}):continue
                if name in expected:raise ProviderError('duplicate archive member')
                expected.add(name);p=runtime/name;s=p.lstat()
                if m.issym():
                    if not stat.S_ISLNK(s.st_mode) or '/' in m.linkname or os.readlink(p)!=m.linkname or p.resolve(strict=True).parent!=runtime:
                        raise ProviderError('runtime link mismatch')
                elif m.isfile():
                    if not stat.S_ISREG(s.st_mode) or s.st_mode&(stat.S_IWGRP|stat.S_IWOTH):raise ProviderError('unsafe library')
                    with p.open('rb') as actual,tar.extractfile(m) as original:
                        if digest(actual)!=digest(original):raise ProviderError('runtime file mismatch')
                else:raise ProviderError('unsupported runtime member')
        if {'llama-cli','LICENSE'}-expected or {p.name for p in runtime.iterdir()}!=expected:raise ProviderError('runtime bundle mismatch')

def verify_artifacts(config):
    keys={'enabled','tools','model','runtime_dir','archive_path','model_path'}
    if type(config) is not dict or set(config)!=keys or config['enabled'] is not True or config['tools'] is not False or type(config['model']) is not str or config['model'] not in MODELS:
        raise ProviderError('explicit approved local model and no-tools config required')
    try:
        name,sha=MODELS[config['model']]
        runtime=checked_path(config['runtime_dir'],'llama-b13695',True)
        archive=checked_path(config['archive_path'],'llama-b13695-bin-ubuntu-x64.tar.gz')
        model=checked_path(config['model_path'],name)
        cli=checked_path(str(runtime/'llama-cli'),'llama-cli')
        verify_bundle(runtime,archive)
        with cli.open('rb') as f:
            if digest(f)!=CLI_SHA:raise ProviderError('CLI mismatch')
        with model.open('rb') as f:
            if digest(f)!=sha:raise ProviderError('model mismatch')
        if not os.access(cli,os.X_OK):raise ProviderError('CLI not executable')
        return cli,model
    except (OSError,ValueError,tarfile.TarError) as exc:
        raise ProviderError('pinned artifact verification failed') from None

def build_prompt(role,scope,text,max_tokens,require_json=True):
    if type(role) is not str or role not in ROLES or type(scope) is not str or scope not in ('public','synthetic') or type(text) is not str or not text.strip() or type(max_tokens) is not int or not 1<=max_tokens<=256 or type(require_json) is not bool:
        raise ProviderError('explicit public or synthetic bounded role text required')
    if any(unicodedata.category(c).startswith('C') and c!='\n' for c in text) or any(x in text for x in (MARK,'<|','|>','\n> ')) or len(text.encode('utf-8'))>3072:
        raise ProviderError('input control, reserved marker, or size issue')
    mode='Return only one valid JSON object, without Markdown or prose.' if require_json else f'End the text with a separate final line exactly {MARK}.'
    p=f'Council {role} role. No tools or commands. {mode}\n{scope} input:\n{text.strip()}'
    if len(p.encode('utf-8'))+max_tokens+512>CONTEXT:raise ProviderError('context budget exceeded')
    return p

def validate_json_schema(schema):
    """Only closed, bounded controller-generated reasoning schemas; no remote refs."""
    count=0
    def check(node,depth=0):
        nonlocal count
        count+=1
        if type(node) is not dict or depth>8 or count>256:raise ProviderError('unsupported schema bounds')
        if 'oneOf' in node or 'anyOf' in node:
            key='oneOf' if 'oneOf' in node else 'anyOf'
            if set(node)!={key} or type(node[key]) is not list or not 1<=len(node[key])<=8:raise ProviderError('unsupported schema alternatives')
            for item in node[key]:check(item,depth+1)
            return
        kind=node.get('type')
        if kind=='object':
            if set(node)!={'type','properties','required','additionalProperties'} or node['additionalProperties'] is not False or type(node['properties']) is not dict or not 1<=len(node['properties'])<=12 or type(node['required']) is not list or not all(type(x) is str for x in node['required']) or len(node['required'])!=len(node['properties']) or set(node['required'])!=set(node['properties']):raise ProviderError('closed exact object schema required')
            for name,item in node['properties'].items():
                if not re.fullmatch(r'[a-z_][a-z0-9_]{0,40}',name):raise ProviderError('unsafe schema key')
                check(item,depth+1)
        elif kind=='array':
            if set(node)-{'type','items','minItems','maxItems'} or 'items' not in node or type(node.get('maxItems')) is not int or not 0<=node['maxItems']<=6 or type(node.get('minItems',0)) is not int or not 0<=node.get('minItems',0)<=node['maxItems']:raise ProviderError('bounded array schema required')
            check(node['items'],depth+1)
        elif kind=='string':
            if set(node)-{'type','enum','const','minLength','maxLength','pattern'} or ('enum' in node and 'const' in node):raise ProviderError('unsupported string schema')
            values=node.get('enum',[node['const']] if 'const' in node else None)
            if values is not None and (type(values) is not list or not 1<=len(values)<=32 or any(type(x) is not str or not 1<=len(x)<=128 or any(unicodedata.category(c).startswith('C') for c in x) for x in values) or len(set(values))!=len(values)):raise ProviderError('bounded string enum required')
            for k in ('minLength','maxLength'):
                if k in node and (type(node[k]) is not int or not 0<=node[k]<=128):raise ProviderError('string length bound')
            if node.get('minLength',0)>node.get('maxLength',128):raise ProviderError('string length order')
            if 'pattern' in node and node['pattern']!='^#[0-9A-Fa-f]{6}$':raise ProviderError('unsupported regex')
            if values is None and 'pattern' not in node and 'maxLength' not in node:raise ProviderError('unbounded string schema')
        elif kind=='integer':
            if set(node)-{'type','minimum','maximum'} or any(type(node.get(k)) is not int for k in ('minimum','maximum')) or not 0<=node['minimum']<=node['maximum']<=100:raise ProviderError('bounded integer schema required')
        else:raise ProviderError('unsupported schema type')
    if type(schema) is not dict or schema.get('type')!='object':raise ProviderError('root object schema required')
    check(schema)
    encoded=json.dumps(schema,ensure_ascii=True,separators=(',',':'),allow_nan=False)
    if len(encoded)>8192:raise ProviderError('schema size bound')
    return encoded

def unique_pairs(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError('duplicate key')
        result[k]=v
    return result

def reject_constant(_):raise ValueError('nonfinite JSON')

def finite_float(value):
    x=float(value)
    if not math.isfinite(x):raise ValueError('nonfinite JSON')
    return x

def parse_result(stdout,stderr,prompt,model,require_json=True):
    if stderr or len(stdout)>32768:raise ProviderError('unexpected native diagnostics or output')
    # Exact pinned b13695 tools/cli/cli-ui.h blob43aaba6f...: echo()
    # outputs first 500 bytes plus literal truncation suffix if larger.
    # Check raw bytes before decoding; the cutoff can split a UTF-8 character.
    raw=prompt.encode('utf-8')
    echo=b'\n> '+(raw[:500]+b' ... (truncated)' if len(raw)>500 else raw)+b'\n'
    if stdout.count(echo)!=1:raise ProviderError('missing or ambiguous input echo')
    h,b=stdout.split(echo,1)
    try:header=h.decode('utf-8','strict');body=b.decode('utf-8','strict')
    except UnicodeError:raise ProviderError('invalid native encoding') from None
    if not header.startswith('\n\nLoading model... \n\n') or header.count('\nbuild      : b13695-e4b54f391\n')!=1 or header.count('\nmodel      : '+str(model)+'\n')!=1 or header.count('\nmodalities : text\n')!=1:
        raise ProviderError('unexpected native banner')
    match=re.search(r'\n\n\[ Prompt: ([0-9]+(?:\.[0-9]+)?) t/s \| Generation: ([0-9]+(?:\.[0-9]+)?) t/s \]\n\n\nExiting\.\.\.\n\Z',body)
    if not match or not all(math.isfinite(x) and x>0 for x in (float(match.group(1)),float(match.group(2)))):raise ProviderError('missing terminal generation metrics')
    answer=body[:match.start()].strip()
    if require_json:
        try:
            if type(json.loads(answer,object_pairs_hook=unique_pairs,parse_constant=reject_constant,parse_float=finite_float)) is not dict:raise ValueError('object required')
        except (ValueError,RecursionError):raise ProviderError('incomplete or malformed JSON object') from None
    else:
        suffix='\n'+MARK
        if answer.count(MARK)!=1 or not answer.endswith(suffix):raise ProviderError('missing completion marker')
        answer=answer[:-len(suffix)].strip()
    if not answer or len(answer.encode('utf-8'))>12000 or any(x in answer for x in ('[ Prompt:','Exiting...','\n> ','<think>','</think>','available commands:')) or any(re.match(r'^\s*/(?:read|glob|regen|clear|exit)\b',line) for line in answer.splitlines()) or any(unicodedata.category(c).startswith('C') and c not in '\n\t' for c in answer):
        raise ProviderError('ambiguous assistant text')
    return answer

def capture(argv,env,cwd,timeout=90.0):
    deadline=time.monotonic()+timeout
    proc=subprocess.Popen(argv,shell=False,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,cwd=cwd,env=env,start_new_session=True,close_fds=True)
    chunks=[bytearray(),bytearray()];caps=(32768,8192)
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(proc.stdout,selectors.EVENT_READ,0);sel.register(proc.stderr,selectors.EVENT_READ,1)
            while sel.get_map():
                remaining=deadline-time.monotonic()
                if remaining<=0:raise ProviderError('inference timeout')
                for key,_ in sel.select(remaining):
                    i=key.data;data=os.read(key.fd,min(4096,caps[i]-len(chunks[i])+1))
                    if not data:sel.unregister(key.fileobj)
                    else:
                        chunks[i].extend(data)
                        if len(chunks[i])>caps[i]:raise ProviderError('output limit')
        # Observe leader status without reaping: its PID/group cannot be reused
        # until this owner has cleaned up any descendants and reaped it.
        while True:
            remaining=deadline-time.monotonic()
            if remaining<=0:raise ProviderError('inference timeout')
            status=os.waitid(os.P_PID,proc.pid,os.WEXITED|os.WNOHANG|os.WNOWAIT)
            if status is not None:break
            time.sleep(min(0.01,remaining))
        if status.si_code!=os.CLD_EXITED or status.si_status!=0:raise ProviderError('inference failed')
        return bytes(chunks[0]),bytes(chunks[1])
    except subprocess.TimeoutExpired:raise ProviderError('inference timeout') from None
    finally:
        try:
            # Signal only our unreaped, start_new_session process group. This
            # also terminates a descendant holding a pipe after leader exit.
            try:os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:raise ProviderError('process cleanup timeout') from None
        finally:proc.stdout.close();proc.stderr.close()

def generate(config,role,scope,text,max_tokens=128,*,require_json=True,json_schema=None):
    """The caller establishes exact authorized public/synthetic context. Never execute model output."""
    p=build_prompt(role,scope,text,max_tokens,require_json)
    if json_schema is not None and not require_json:raise ProviderError('schema requires JSON mode')
    schema_text=validate_json_schema(json_schema) if json_schema is not None else '{"type":"object"}'
    cli,model=verify_artifacts(config)
    argv=[str(cli),'-m',str(model),'--offline','--single-turn','--no-display-prompt','--simple-io','--color','off','--reasoning','off','-ngl','0','-t','2','-c',str(CONTEXT),'-n',str(max_tokens),'--temp','0']
    if require_json:argv+=['--json-schema',schema_text]
    argv+=['-p',p]
    try:
        with tempfile.TemporaryDirectory(prefix='council-local-text-') as folder:
            root=Path(folder)
            for name in ('home','tmp','cache','config'):(root/name).mkdir(mode=0o700)
            env={'PATH':'/usr/bin:/bin','HOME':str(root/'home'),'TMPDIR':str(root/'tmp'),'XDG_CACHE_HOME':str(root/'cache'),'XDG_CONFIG_HOME':str(root/'config'),'LD_LIBRARY_PATH':str(cli.parent),'LANG':'C.UTF-8','LC_ALL':'C.UTF-8'}
            stdout,stderr=capture(argv,env,folder,90.0)
        answer=parse_result(stdout,stderr,p,model,require_json)
    except (OSError,ValueError) as exc:raise ProviderError('local inference launch failed') from None
    return {'provider':'local_qwen3','model':config['model'],'role':role,'scope':scope,'text':answer,'model_called':True,'quality_verified':False,'tools':False,'dispatch':False,'decision':'not_reviewed'}
