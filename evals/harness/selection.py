"""selection.py SKILLDIR OUTDIR REQUESTS.json: which skill a request loads first; FV_MODEL names the model. First skill loaded per request; stops the session as soon as one is known."""
import json,sys,subprocess,random,os,shutil,signal
from concurrent.futures import ThreadPoolExecutor
S=os.path.dirname(os.path.abspath(__file__)); skill,out,requests=sys.argv[1:4]
q=json.load(open(requests))
jobs=[(k,i,r,t) for k in q for i,t in enumerate(q[k]) for r in range(3)]; random.Random(20261229).shuffle(jobs)
def one(j):
    k,i,r,t=j; d=f'{out}/{k}{i}-{r}'; os.makedirs(d+'/home/skills'); os.makedirs(d+'/work')
    subprocess.run([S+'/select_repo.sh','x',d+'/work'],check=True); shutil.copytree(skill,d+'/home/skills/feature-verify')
    p=subprocess.Popen(['timeout','240',S+'/iso.sh',d,'claude','-p',t,'--model',os.environ['FV_MODEL'],'--effort','medium','--output-format','stream-json','--verbose','--strict-mcp-config','--permission-mode','acceptEdits','--allowedTools','Bash,Read,Write,Edit,Grep,Glob,Agent,Skill,Task','--disallowedTools','WebSearch,WebFetch','--max-turns','6'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=open(d+'/err','w'),text=True,start_new_session=True)
    skillname=None; n=0; end=None
    with open(d+'/stream.jsonl','w') as f:
        for line in p.stdout:
            f.write(line); e=json.loads(line)
            if e.get('type')=='result': end=e.get('subtype')
            if e.get('type')=='assistant':
                for b in e['message']['content']:
                    if b['type']=='tool_use':
                        n+=1
                        if b['name']=='Skill' and not skillname: skillname=b['input'].get('skill')
            if skillname: break
    try: os.killpg(p.pid,signal.SIGTERM)
    except ProcessLookupError: pass
    p.wait(); return dict(kind=k,i=i,rep=r,skill=skillname,tools=n,end=end)
with ThreadPoolExecutor(4) as ex: res=list(ex.map(one,jobs))
json.dump(res,open(out+'/results.json','w'),indent=0)
for k in q:
    print(k)
    for i,t in enumerate(q[k]): print('  ',[x['skill'] for x in res if x['kind']==k and x['i']==i],t[:70])
