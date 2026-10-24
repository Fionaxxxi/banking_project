"""Launch frozen M5 HTTP control inside the existing Agent container."""
import hashlib,json,os,subprocess,sys,zipfile
from pathlib import Path
ROOT=Path('/app');archive=Path('/tmp/m6-m5-control.zip');target=Path('/tmp/m6-m5-control')
expected='8a493684591bae1ef58c8f6d12e3ad97e1c462a08bd9bb6f741e6382c0e6c168'
assert hashlib.sha256(archive.read_bytes()).hexdigest()==expected
if target.exists():
    import signal,time,socket
    receipt=json.loads((ROOT/'datasets/m6_acceptance/control-runtime.json').read_text(encoding='utf-8'))
    pid=receipt['pid'];command=Path(f'/proc/{pid}/cmdline')
    if command.exists():
        assert str(target).encode() in command.read_bytes() and b'uvicorn' in command.read_bytes()
        os.kill(pid,signal.SIGTERM)
        for _ in range(50):
            try:
                with socket.create_connection(('127.0.0.1',8002),timeout=.2):pass
            except OSError:break
            time.sleep(.2)
else:target.mkdir()
with zipfile.ZipFile(archive) as source:
    for name in source.namelist():
        path=(target/name).resolve()
        assert target in path.parents
        if path.exists():assert hashlib.sha256(path.read_bytes()).digest()==hashlib.sha256(source.read(name)).digest()
        else:source.extract(name,target)
for relative in ['data-persistence/data','datasets']:
    link=target/relative
    if not link.exists():link.symlink_to(ROOT/relative,target_is_directory=True)
environment=os.environ.copy()
for key in ['KNOWLEDGE_WIKI_ENTERPRISE_ONLINE','KNOWLEDGE_WIKI_PERSONAL_ONLINE','KNOWLEDGE_MEMORY_V5_ENABLED','KNOWLEDGE_RESEARCH_V5_ENABLED']:
    environment[key]='false'
environment['PYTHONPATH']=os.pathsep.join(str(target/f) for f in ['agent','toolset','data-pipeline','data-persistence'])+os.pathsep+str(target)
log=Path('/tmp/m6-control.log').open('ab')
process=subprocess.Popen([sys.executable,'-m','uvicorn','app:app','--app-dir',str(target/'agent'),'--host','127.0.0.1','--port','8002','--no-access-log'],
    cwd=target,env=environment,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
receipt={'pid':process.pid,'port':8002,'source_archive_sha256':expected,'model':environment.get('LLM_MODEL'),
         'thinking':environment.get('LLM_ENABLE_THINKING'),'source_directory':str(target),
         'new_container_created':False,'service_dependencies':'Existing real PG/Redis/MinIO/Milvus, same corpus and hardware.'}
(ROOT/'datasets/m6_acceptance/control-runtime.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
print(json.dumps(receipt))
