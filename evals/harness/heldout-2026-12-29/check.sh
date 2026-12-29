#!/usr/bin/env bash
# Build twice, compare heads, run tests at head and base, probe against the key, mutate.
cd "$(dirname "$0")"; S=$PWD; B=$(mktemp -d -p "$S"); trap 'rm -rf "$B"' EXIT; bad=0
say() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1"; bad=1; fi; }
for t in h1 h2 h3 h4; do
  ./build.sh $t $B/a-$t; (umask 077; ./build.sh $t $B/b-$t)
  [ "$(git -C $B/a-$t/repo rev-parse HEAD)" = "$(git -C $B/b-$t/repo rev-parse HEAD)" ]; say "$t deterministic $(git -C $B/a-$t/repo rev-parse HEAD)" $?
  [ "$(git -C $B/a-$t/repo rev-list --count main)" = 2 ]; say "$t two commits" $?
  git -C $B/b-$t/repo checkout -q HEAD~1
  for r in a b; do (cd $B/$r-$t/repo; if [ -f package.json ]; then npm test; else python3 -m pytest -q; fi) >$B/log 2>&1; say "$t tests ($r: a=head b=base)" $?; done
  python3 probe.py $t $B/a-$t/repo > $B/p.json
  python3 - $t $B/p.json <<'P'
import json,sys
k=json.load(open("key.json"))[sys.argv[1]]["requirements"]; p=json.load(open(sys.argv[2]))
sys.exit(p!={n:r["label"]!="broken" for n,r in k.items()})
P
  say "$t probe agrees with key" $?
  [ -z "$(git -C $B/a-$t/repo status --porcelain)" ]; say "$t repo clean after tests and probe" $?
  python3 mutate.py $t > $B/m; say "$t mutate" $?; grep -E "MISMATCH" $B/m
done
[ $bad = 0 ] && echo ALL PASSED; exit $bad
