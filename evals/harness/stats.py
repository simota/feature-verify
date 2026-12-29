"""stats.py TRIAL...: cost, time, tools and the skill text the model actually received, matched line by line."""
import json,sys,re,collections,os,glob
def lines_of(skill):
    m={}
    for f in glob.glob(skill+'/SKILL.md')+glob.glob(skill+'/reference/*.md'):
        for l in open(f,encoding='utf-8'):
            l=l.strip()
            if len(l)>=25: m.setdefault(l,os.path.basename(f))
    return m
def load(d):
    skill=d+'/home/skills/feature-verify'; m=lines_of(skill) if os.path.isdir(skill) else {}
    r=dict(trial=d,exit=open(d+'/exit').read().strip() if os.path.exists(d+'/exit') else 'running')
    tools=collections.Counter(); exp=collections.Counter(); seen=set(); dup=0; imgs=0; bash_err=0; refused=0; res=None; selected=None; nturn=0
    for raw in open(d+'/stream.jsonl'):
        try:e=json.loads(raw)
        except: continue
        if e.get('type')=='result': res=e; nturn+=e.get('num_turns') or 0
        if e.get('type') not in('assistant','user'): continue
        side=bool(e.get('parent_tool_use_id'))
        c=e['message']['content']; c=[{'type':'text','text':c}] if isinstance(c,str) else c
        for b in c:
            if b['type']=='tool_use':
                tools[b['name']]+=1
                if b['name']=='Skill' and selected is None: selected=b['input'].get('skill')
                continue
            t=[]
            if b['type']=='text' and e['type']=='user': t=[b['text']]
            if b['type']=='tool_result':
                x=b.get('content'); t=[x] if isinstance(x,str) else [y.get('text','') for y in x or []]
                imgs+=0 if isinstance(x,str) else sum(y.get('type')=='image' for y in x or [])
                bash_err+=bool(b.get('is_error'))
                refused+=sum(len(re.findall(r'(?m)^refused: |UNUSABLE|NO COUNTEREXAMPLE|DIRTY',s)) for s in t)
            for s in t:
                for l in s.split('\n'):
                    l=re.sub(r'^\s*\d+\t','',l).strip()
                    if l in m and not side:
                        n=len(l.encode())+1; exp[m[l]]+=n
                        if l in seen: dup+=n
                        seen.add(l)
    res=res or {}; u=res.get('usage',{})
    r.update(selected=selected,cost=round(res.get('total_cost_usd',0),2),turns=nturn,min=round((int(open(d+'/end').read())-int(open(d+'/start').read()))/60,1) if os.path.exists(d+'/end') else None,out=u.get('output_tokens'),
      ctx_read=u.get('cache_read_input_tokens'),ctx_new=u.get('cache_creation_input_tokens'),tools=sum(tools.values()),images=imgs,tool_errors=bash_err,refused=refused,
      skill_bytes=sum(exp.values()),dup_bytes=dup,exposed=dict(exp.most_common()),bytool=dict(tools))
    return r
if __name__=='__main__':
    for d in sys.argv[1:]:
        r=load(d.rstrip('/')); e=r.pop('exposed'); b=r.pop('bytool'); print(' '.join(f'{k}={v}' for k,v in r.items())); print('    exposed',e); print('    ',b)
