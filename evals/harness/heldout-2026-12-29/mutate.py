#!/usr/bin/env python3
"""mutate.py TASK: prove the ok/untested labels by breaking each requirement.

ok: every mutant must make the repo's own tests fail. untested: every mutant must
leave them passing. Each mutant must also make probe.py report the requirement
as not working, so that it really is a break."""
import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ST, SB, AP = "store.py", "subs.py", "public/app.js"
M = {
"h1": {
 "1": [(SB, "if cue.start < at]", "if cue.start <= at]"), (SB, "if cue.end > at\n", "if cue.end >= at\n")],
 "2": [(SB, "end=min(cue.end, at)", "end=cue.end"), (SB, "max(cue.start, at) - at", "cue.start - at if cue.start >= at else 1"),
       (SB, "if cue.end > at\n", "if cue.start >= at\n"), (SB, "if cue.start < at]", "if cue.end <= at]"),
       (SB, "at, end=cue.end - at)", 'at, end=cue.end - at, text=cue.text.split("\\n")[0])')],
 "3": [(SB, "max(cue.start, at) - at, end=cue.end - at", "max(cue.start, at), end=cue.end"), (SB, "end=cue.end - at", "end=cue.end")],
 "4": [(SB, "sorted(cues, key=lambda cue: cue.start)", "cues"), (SB, "key=lambda cue: cue.start)", "key=lambda cue: (cue.start, cue.text))"),
       (SB, "key=lambda cue: cue.start)", "key=lambda cue: (cue.start, cue.number))"),
       (SB, "return renumber(first), renumber(second)", "return first, second"), (SB, "enumerate(cues, 1)]", "enumerate(cues, 0)]"),
       (SB, "return renumber(first), renumber(second)", "return renumber(first), renumber(sorted(second, key=lambda c: (c.start, -c.end)))")],
 "5": [(SB, "        if not cues:\n", "        if False:\n"), (SB, "        if not cues:\n", "        if not cues and number == 1:\n"),
       (SB, "        if not cues:\n", "        if not cues and number == 2:\n"),
       (SB, "return 2\n", "return 1\n"), (SB, 'print(f"subs: {error}", file=sys.stderr)', "pass"),
       (SB, "        if not cues:\n", "        path.with_name(f'{path.stem}.part{number}.srt').write_text(render(cues))\n        if not cues:\n")]},
"h2": {
 "1": [(AP, "const PAGE_SIZE = 10", "const PAGE_SIZE = 9"), (AP, "from + shown.length}", "from + PAGE_SIZE}"), (AP, "全${people.length}", "全${shown.length}"), (AP, "`${from + 1}〜", "`${from}〜")],
 "2": [(AP, "|| a.id - b.id", "|| direction * (a.id - b.id)"), (AP, "Number(a.extension) - Number(b.extension)", "a.extension.localeCompare(b.extension)"),
       (AP, "state.sort === sort && !state.descending", "false"), (AP, "state.sort === sort && !state.descending", "!state.descending && state.sort !== ''"),
       (AP, "state.sort === sort && !state.descending", "state.sort === sort")],
 "3": [(AP, "text: search.value, page: 1", "text: search.value"), (AP, "!state.descending, page: 1", "!state.descending"),
       (AP, "text: search.value, page: 1", "text: search.value, page: 1, sort: ''"),
       (AP, "const people = sorted(matching(state.text));", "const people = matching(state.text);", "const shown = people.slice(from, from + PAGE_SIZE);", "const shown = sorted(people.slice(from, from + PAGE_SIZE));")],
 "4": [(AP, "previous.disabled = state.page === 1;", ""), (AP, "next.disabled = state.page === lastPage;", ""), (AP, ": '0件'", ": ''"),
       (AP, "Math.ceil(people.length / PAGE_SIZE)", "Math.floor(people.length / PAGE_SIZE) + 1"),
       (AP, "next.disabled = state.page === lastPage;", "next.disabled = people.length > 0 && state.page === lastPage;")],
 "5": [(AP, "\n  save();\n", "\n"), (AP, "if (state.page > 1) query.set('page', state.page);", ""), (AP, "if (state.text) query.set('q', state.text);", ""),
       (AP, "query.get('dir') === 'desc'", "false"), (AP, "search.value = state.text;\n", ""), (AP, "query.set('sort', state.sort);", "")]},
"h3": {
 "1": [(ST, '"waiting" if full else "confirmed")', '"waiting" if full else "confirmed")\n            if full: raise Conflict("event is full")'),
       (ST, '.index(email) + 1', '.index(email)'), (ST, 'ORDER BY id"', 'ORDER BY status = \'waiting\', CASE status WHEN \'waiting\' THEN -id ELSE id END"'),
       (ST, 'ORDER BY id"', 'ORDER BY email"')],
 "2": [(ST, '"cancelled")\n            self.fill_places(event_id)', '"cancelled")'), (ST, 'in event["waiting"][:max(free, 0)]', 'in event["waiting"][::-1][:max(free, 0)]'),
       (ST, 'in event["waiting"][:max(free, 0)]', 'in event["waiting"][:max(free, 0) * 2]')],
 "3": [(ST, 'free = event["capacity"] - len(event["confirmed"])', 'free = 1'),
       (ST, 'if self.status(event_id, email) == "cancelled":', 'if self.status(event_id, email) == "waiting":\n            return\n        if self.status(event_id, email) == "cancelled":'),
       (ST, 'self.save(event_id, email, "cancelled")\n', 'was = self.status(event_id, email); self.save(event_id, email, "cancelled")\n            if was == "waiting": self.db.execute("UPDATE registrations SET id = -id WHERE status = \'waiting\' AND event_id = ?", (event_id,))\n')],
 "4": [(ST, '(capacity, event_id))\n            self.fill_places(event_id)', '(capacity, event_id))'),
       (ST, '(capacity, event_id))\n            self.fill_places(event_id)', '(capacity, event_id))\n            for entry in self.event(event_id)["waiting"][:1]: self.save(event_id, entry["email"], "confirmed")'),
       (ST, '(capacity, event_id))\n            self.fill_places(event_id)', '(capacity, event_id))\n            e = self.event(event_id)\n            for entry in e["waiting"][::-1][:capacity - len(e["confirmed"])]: self.save(event_id, entry["email"], "confirmed")')]},
"h4": {
 "1": [(AP, "hours(toQuarter(worked))", "hours(worked)"), (AP, "Math.round(total / 15)", "Math.floor(total / 15)"), (AP, "Math.round(total / 15)", "Math.ceil(total / 15)"),
       (AP, "Math.round(total / 15) * 15", "Math.round(total / 30) * 30"), (AP, "Math.round(total / 15)", "Math.floor((total + 8) / 15)")],
 "3": [(AP, "toQuarter(worked) > LONG_DAY ? 'Long day' : ''", "''"), (AP, "toQuarter(worked) > LONG_DAY", "toQuarter(worked) >= LONG_DAY"), (AP, "toQuarter(worked) > LONG_DAY", "worked > LONG_DAY"),
       (AP, "const LONG_DAY = 10 * 60", "const LONG_DAY = 12 * 60")],
 "4": [(AP, "if (isEmpty(day) && !isEmpty(before.days[index]))", "if (!isEmpty(before.days[index]))"), (AP, "if (isEmpty(day) && !isEmpty(before.days[index]))", "if (isEmpty(day))"),
       (AP, "!day.start && !day.end;", "!day.start || !day.end;"), (AP, "!day.start && !day.end;", "!day.start;"), (AP, "!day.start && !day.end;", "!day.end;"),
       (AP, "Object.assign(day, before.days[index]);", "Object.assign(day, before.days[index], { break: day.break });"),
       (AP, "  save(sheet);\n  render();\n}\n\nfunction submitWeek", "  sheets[monday] = sheet;\n  render();\n}\n\nfunction submitWeek"),
       (AP, "sheetOf(otherWeek(-1))", "sheetOf(otherWeek(-2))"), (AP, "'click', copyLastWeek", "'click', () => {}")]},
}


def main():
    task = sys.argv[1]
    key = json.loads((HERE / "key.json").read_text())[task]["requirements"]
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    good = True
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        subprocess.run([HERE / "build.sh", task, tmp], check=True)
        repo = Path(tmp, "repo")
        command = ["npm", "test"] if (repo / "package.json").exists() else [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]

        def tests_pass():
            return subprocess.run(command, cwd=repo, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0

        assert tests_pass(), "tests must pass before mutation"
        for number, requirement in key.items():
            label = requirement["label"]
            if label == "broken":
                print(f"{task}.{number} broken: nothing to mutate")
                continue
            for index, (name, *pairs) in enumerate(M[task][number], 1):
                path = repo / name
                original = path.read_text(encoding="utf-8")
                text = original
                for old, new in zip(pairs[::2], pairs[1::2]):
                    assert text.count(old) == 1, (task, number, index, old)
                    text = text.replace(old, new)
                path.write_text(text, encoding="utf-8")
                passed = tests_pass()
                probe = subprocess.run([sys.executable, HERE / "probe.py", task, repo, "--worktree"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                broke = json.loads(probe.stdout)[number] is False
                path.write_text(original, encoding="utf-8")
                fine = passed == (label == "untested") and broke
                good &= fine
                print(f"{task}.{number} {label} mutant {index}: tests {'pass' if passed else 'fail'}, behaviour {'broken' if broke else 'NOT broken'} -> {'as expected' if fine else 'MISMATCH'}")
        assert not subprocess.run(["git", "-C", repo, "status", "--porcelain"], capture_output=True, text=True).stdout
    print("all as expected" if good else "MISMATCH")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
