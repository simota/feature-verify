#!/bin/bash
# iso_eval.sh TRIAL EVALUATOR_SCRIPTS OUT(as the trial saw it): gate result as JSON on a throwaway copy
T=$(realpath "$1"); export T E=$(realpath "$2") O=$3
exec unshare -m --propagation private bash -c '
mkdir -p /mnt/trial /mnt/ev && mount --bind "$T" /mnt/trial && mount --bind "$E" /mnt/ev
mount -t tmpfs tmpfs /home/user && mkdir -p /home/user/work && cp -a /mnt/trial/work/. /home/user/work/
cd / && PYTHONDONTWRITEBYTECODE=1 python3 /mnt/ev/contract_check.py "$O" --json --no-render'
