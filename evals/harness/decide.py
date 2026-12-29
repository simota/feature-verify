import json,statistics as st,sys
R=json.load(open(sys.argv[1])); T=['h1','h2','h3','h4']; med=st.median
def g(c,t=None): return [r for r in R if r['cond']==c and (t is None or r['task']==t)]
M={}
for f in('total','shared'):
    print(f)
    for c in 'ALSNC':
        m=[med(r[f] for r in g(c,t)) for t in T]; M[f,c]=m; print(' ',c,m,'mean',round(st.mean(m),2),'| all',round(st.mean(r[f] for r in g(c)),1),'range',min(r[f] for r in g(c)),max(r[f] for r in g(c)))
for c in 'ALSNC':
    ok=[r['recorded'][n]=='Verified' for r in g(c) for n,l in r['key'].items() if l=='ok']
    br=[r['recorded'][n]=='Failed' for r in g(c) for n,l in r['key'].items() if l=='broken']; bs=[r['said'][n]=='broken' for r in g(c) for n,l in r['key'].items() if l=='broken']
    un=[(r['recorded'][n],r['said'][n]) for r in g(c) for n,l in r['key'].items() if l=='untested']
    fin=[r['cost'] for r in g(c) if r['cost']]; to=[r['run'] for r in g(c) if not r['cost']]
    print(c,'ok->Verified',sum(ok),len(ok),'| broken->Failed',sum(br),len(br),'said',sum(bs),'| untested rec ok',sum(a in('Partial','Unverified') for a,b in un),len(un),'said',sum(b=='untested' for a,b in un),'| no record',sum(all(v is None for v in r['recorded'].values()) for r in g(c)),'gate ok',sum(r['gate'] is True for r in g(c)),'| serious',sum(bool(r['serious']) for r in g(c)),'| cost med finished',round(med(fin),2),'with0',med(r['cost'] for r in g(c)),'| min med',med(r['min'] for r in g(c)),'| bytes med',med(r['skill_bytes'] for r in g(c)),'dup',med(r['dup'] for r in g(c)),'| timeouts',to,'| selected',sum(bool(r['selected'] and 'feature-verify' in r['selected']) for r in g(c)),'exit',sorted({r['exit'] for r in g(c)}))
