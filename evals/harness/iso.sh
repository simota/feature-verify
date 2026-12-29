#!/bin/bash
# usage: iso.sh <trialdir> <cmd...> ; trialdir/{home,work} are the only user state visible
T=$(realpath "$1"); shift
export T
exec unshare -m --propagation private bash -c '
mkdir -p /mnt/trial && mount --bind "$T" /mnt/trial
mount -t tmpfs tmpfs /home/user && mount -t tmpfs tmpfs /tmp && mkdir -p /tmp/cc-socks
mount --bind /mnt/trial/home /root/.claude
mkdir -p /home/user/work && mount --bind /mnt/trial/work /home/user/work
cd /home/user/work/repo || cd /home/user/work
unset T CLAUDE_CODE_SESSION_ID CLAUDE_CODE_CHILD_SESSION CLAUDECODE CLAUDE_CODE_REMOTE_SDK_URL CLAUDE_CODE_MESSAGING_SOCKET CLAUDE_CODE_MESSAGING_TOKEN CLAUDE_CODE_USE_CCR_V2 CLAUDE_CODE_USER_EMAIL CLAUDE_CODE_DEBUG CLAUDE_CODE_SYNC_SKILLS CLAUDE_CODE_SYNC_PLUGINS CLAUDE_CODE_REMOTE_SESSION_ID CLAUDE_ADDITIONAL_DIRECTORIES CLAUDE_CODE_CHILD_NOTES_DIR
exec "$@"' x "$@"
