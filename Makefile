# feature-verify — install helpers
#
#   make link      symlink skills/feature-verify into every installed host's skills dir
#   make unlink    remove those symlinks
#   make status    show what is installed, per host
#   make check     run the tests, then verify the skill is self-contained and consistent
#   make test      run the offline tests
#   make demo      build a verified output from a throwaway app and gate it
#
# A host that is not installed is skipped and named. Narrowing is explicit:
#
#   make link AGENT=claude             # this host only
#   make link PROJECT=/path/to/repo    # that project's .claude/skills instead
#   make link SKILLS_DIR=/some/path    # one literal path; AGENT unused

NAME    := feature-verify
# Pass paths as literal shell arguments, including spaces and single quotes.
shell_quote = '$(subst ','"'"',$(1))'
# The directory holding this Makefile, via the shell: make's own path functions split on spaces.
REPO    := $(shell cd -- $(call shell_quote,$(dir $(lastword $(MAKEFILE_LIST)))) && pwd -P)
SKILL   := $(REPO)/skills/$(NAME)
PYTHON  ?= python3
# How many processes run the tests; empty means 1.5 per CPU. TEST_JOBS=1 runs them one after another.
TEST_JOBS ?=
RUN_TESTS = PYTHONDONTWRITEBYTECODE=1 $(PYTHON) scripts/ci/run_tests.py $(if $(TEST_JOBS),--jobs $(TEST_JOBS))

AGENT   ?= claude codex agy
PROJECT ?=

CODEX_HOME ?= $(HOME)/.codex
AGY_HOME   ?= $(HOME)/.gemini/antigravity-cli

# Each target is a pair of quoted arguments; no filesystem character is a delimiter.
tgt_claude := $(call shell_quote,$(HOME)/.claude) $(call shell_quote,$(HOME)/.claude/skills)
tgt_codex  := $(call shell_quote,$(CODEX_HOME)) $(call shell_quote,$(CODEX_HOME)/skills)
tgt_agy    := $(call shell_quote,$(AGY_HOME)) $(call shell_quote,$(AGY_HOME)/skills)

ifneq ($(SKILLS_DIR),)
QTARGETS := $(call shell_quote,$(SKILLS_DIR)) $(call shell_quote,$(SKILLS_DIR))
WHERE    := SKILLS_DIR=$(SKILLS_DIR)
else ifneq ($(PROJECT),)
QTARGETS := $(call shell_quote,$(PROJECT)) $(call shell_quote,$(PROJECT)/.claude/skills)
WHERE    := PROJECT=$(PROJECT)
else
UNKNOWN := $(filter-out claude codex agy,$(AGENT))
ifneq ($(UNKNOWN),)
$(error unknown AGENT '$(UNKNOWN)' - use claude, codex or agy, or set SKILLS_DIR)
endif
QTARGETS := $(foreach a,$(sort $(AGENT)),$(tgt_$(a)))
WHERE    := $(AGENT)
endif

DOCS := README.md docs/*.md evals/*.md skills/$(NAME)/*.md skills/$(NAME)/reference/*.md


.PHONY: help link unlink status check test demo

help: ## list targets
	@echo "$(NAME) - skill install"
	@echo
	@grep -E '^[a-z-]+:.*## ' $(lastword $(MAKEFILE_LIST)) \
	  | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'
	@echo
	@printf '%s\n' $(call shell_quote,  skill:  $(SKILL))
	@echo "  vars:   AGENT PROJECT SKILLS_DIR CODEX_HOME AGY_HOME"
	@echo "          PYTHON TEST_JOBS"

link: ## symlink the skill into every installed host's skills dir
	@n=0; skill=$(call shell_quote,$(SKILL)); where=$(call shell_quote,$(WHERE)); \
	set -- $(QTARGETS); \
	while [ "$$#" -gt 0 ]; do \
	  guard=$$1; dir=$$2; shift 2; d="$$dir/$(NAME)"; \
	  if [ ! -d "$$guard" ]; then echo "skip     $$d - $$guard does not exist"; continue; fi; \
	  if [ -L "$$d" ]; then \
	    if [ "$$(readlink "$$d")" = "$$skill" ]; then echo "ok       $$d already linked"; n=$$((n+1)); continue; fi; \
	    echo "refusing $$d is a symlink to $$(readlink "$$d") - resolve it, then re-run" >&2; exit 1; \
	  elif [ -e "$$d" ]; then \
	    echo "refusing $$d exists and is not a symlink - move it aside first" >&2; exit 1; \
	  fi; \
	  [ -d "$$skill" ] || { echo "refusing: $$skill is not a directory" >&2; exit 1; }; \
	  mkdir -p "$$dir" && ln -s "$$skill" "$$d" || exit 1; \
	  echo "linked   $$d -> $$skill"; n=$$((n+1)); \
	done; \
	if [ $$n -eq 0 ]; then echo "nothing linked - no skills directory found for: $$where" >&2; exit 1; fi; \
	echo "invoke it with:  feature-verify   (or /feature-verify in a slash-command harness)"

unlink: ## remove the symlinks this Makefile created
	@skill=$(call shell_quote,$(SKILL)); set -- $(QTARGETS); \
	while [ "$$#" -gt 0 ]; do \
	  dir=$$2; shift 2; d="$$dir/$(NAME)"; \
	  if [ -L "$$d" ]; then \
	    if [ "$$(readlink "$$d")" = "$$skill" ]; then rm -f "$$d"; echo "unlinked $$d"; \
	    else echo "left     $$d - points at $$(readlink "$$d"), not this repo"; fi; \
	  elif [ -e "$$d" ]; then echo "left     $$d - not a symlink"; \
	  else echo "absent   $$d"; fi; \
	done

status: ## show what is installed, per host
	@set -- $(QTARGETS); \
	while [ "$$#" -gt 0 ]; do \
	  guard=$$1; dir=$$2; shift 2; d="$$dir/$(NAME)"; \
	  if [ ! -d "$$guard" ]; then echo "skip     $$d - host not installed"; \
	  elif [ -L "$$d" ]; then echo "symlink  $$d -> $$(readlink "$$d")"; \
	  elif [ -d "$$d" ]; then echo "dir      $$d - not a symlink"; \
	  elif [ -e "$$d" ]; then echo "file     $$d - not a skill directory"; \
	  else echo "absent   $$d"; fi; \
	done


demo: ## build a verified output from a throwaway app and gate it (DEMO_LANG=en for English)
	@cd $(call shell_quote,$(REPO)) && PYTHONDONTWRITEBYTECODE=1 $(PYTHON) scripts/demo.py --lang $(or $(DEMO_LANG),ja)

test: ## run the offline tests (git and python3 only; no browser, no ffmpeg)
	@cd $(call shell_quote,$(REPO)) && $(RUN_TESTS)

# The document checks take under a second, so their result comes first; the tests run either way.
check: ## run the tests, and verify the skill is self-contained, stdlib-only and internally consistent
	@cd $(call shell_quote,$(REPO)) || exit 1; fail=0; tests=; skill=$(call shell_quote,$(SKILL)); \
	PYTHONDONTWRITEBYTECODE=1 $(PYTHON) scripts/ci/check_doc_refs.py || fail=1; \
	PYTHONDONTWRITEBYTECODE=1 $(PYTHON) scripts/ci/check_stdlib_only.py || fail=1; \
	for f in "$$skill"/reference/*.md; do \
	  [ -e "$$f" ] || continue; b=$$(basename "$$f"); \
	  grep -qF "$$b" "$$skill/SKILL.md" || { echo "MISS reference/$$b exists but SKILL.md never names it" >&2; fail=1; }; \
	  head -10 "$$f" | grep -q '\*\*Read when:\*\*' || { echo "MISS reference/$$b has no **Read when:** header" >&2; fail=1; }; \
	done; \
	head -1 "$$skill/SKILL.md" | grep -qx -- '---' || { echo "MISS SKILL.md does not open a frontmatter fence" >&2; fail=1; }; \
	sed -n '2,8p' "$$skill/SKILL.md" | grep -q '^name: $(NAME)$$' || { echo "MISS SKILL.md frontmatter has no 'name: $(NAME)' line" >&2; fail=1; }; \
	d=$$(sed -n 's/^description: //p' "$$skill/SKILL.md" | head -1 | wc -c); \
	[ "$$d" -le 400 ] || { echo "MISS description is $$d chars; listings truncate well before that" >&2; fail=1; }; \
	if grep -nE '`[^`]*\.\./' $(DOCS) >&2; then \
	  echo "MISS a cited path reaches through a parent directory" >&2; fail=1; fi; \
	PYTHONDONTWRITEBYTECODE=1 $(PYTHON) scripts/ci/check_parses.py "$$skill"/scripts/*.py || fail=1; \
	if [ $$fail -eq 0 ]; then echo "document checks ok, running the tests"; \
	else echo "document checks FAILED (see MISS above), running the tests" >&2; fi; \
	$(RUN_TESTS) || { echo "check FAILED: tests" >&2; tests=1; }; \
	[ $$fail -eq 0 ] || echo "check FAILED: document checks (see MISS at the top)" >&2; \
	[ -z "$$tests" ] || fail=1; \
	[ $$fail -eq 0 ] && echo "check ok - $$(ls "$$skill"/reference/*.md | wc -l | tr -d ' ') reference files cited and headed, scripts parse"; \
	exit $$fail
