"""sched.py OUT BUILDER PROMPTDIR TASKS CONDITIONS(name=skilldir|none,...) REPS SEED: shuffled, four at a time; one rerun for infrastructure failures."""
import sys,random,subprocess,os,json,time,shutil
from concurrent.futures import ThreadPoolExecutor
S=os.path.dirname(os.path.abspath(__file__)); out,builder,pd,tasks,conds,reps,seed=sys.argv[1:8]
conds=dict(c.split('=') for c in conds.split(',')); os.makedirs(out,exist_ok=True)
jobs=[(c,t,r) for t in tasks.split(',') for c in conds for r in range(1,int(reps)+1)]; random.Random(int(seed)).shuffle(jobs)
json.dump(jobs,open(out+'/order.json','w'))
def ok(d):
    try: return any('"type":"result"' in l and '"is_error":false' in l for l in open(d+'/stream.jsonl'))
    except OSError: return False
def one(j):
    c,t,r=j; d=f'{out}/{c}-{t}-{r}'
    for k in range(2):
        subprocess.run([S+'/trial.sh',builder,t,conds[c],d,f'{pd}/{t}.txt'],stdout=subprocess.DEVNULL,stderr=open(out+'/sched.err','a'))
        code=open(d+'/exit').read().strip() if os.path.exists(d+'/exit') else 'none'
        last=[l for l in open(d+'/stream.jsonl') if '"type":"result"' in l][-1:] if os.path.exists(d+'/stream.jsonl') else []
        infra=not last and code!='124' or bool(last and 'API Error' in last[0] and '"is_error":true' in last[0])
        open(out+'/log.txt','a').write(f'{time.strftime("%H:%M:%S")} {c}-{t}-{r} try={k+1} exit={code} infra={infra}\n')
        if not infra or k: return
        os.rename(d,d+'.infra')
with ThreadPoolExecutor(4) as ex: list(ex.map(one,jobs))
