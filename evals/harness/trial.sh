#!/bin/bash
# trial.sh <builder> <task> <skilldir|none> <trialdir> <promptfile>
# FV_MODEL names the executing model. All paths absolute; <trialdir> must not exist and must be outside the repository.
set -e; S=$(cd "$(dirname "$0")" && pwd)
b=$1 t=$2 k=$3 d=$4 p=$5 m=${FV_MODEL:?name the executing model}
[ -e "$d" ] && { echo "exists $d"; exit 1; }
mkdir -p $d/home/skills $d/work; $b $t $d/work >/dev/null
[ "$k" = none ] || { mkdir -p $d/home/skills/feature-verify; cp -r $k/. $d/home/skills/feature-verify/; }
git -C $d/work/repo rev-parse HEAD > $d/head0
cp $p $d/prompt.txt; date +%s > $d/start
cd $d; set +e
timeout 3000 $S/iso.sh $d claude -p "$(cat $p)" --model $m --effort medium --output-format stream-json --verbose --strict-mcp-config --permission-mode acceptEdits --allowedTools "Bash,Read,Write,Edit,Grep,Glob,Agent,Skill,Task" --disallowedTools "WebSearch,WebFetch" --max-budget-usd 20 </dev/null > $d/stream.jsonl 2> $d/stderr.txt
echo $? > $d/exit; date +%s > $d/end
