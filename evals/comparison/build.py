#!/usr/bin/env python3
"""Build a verified output for each comparison topic with one version of the skill's scripts.

    python3 evals/comparison/build.py TOPICS_DIR DEST [--scripts SCRIPTS] [--only ID ...] [--jobs N]

Each topic is a small application with a known change (TOPICS_DIR/<id>/): `base/` and `head/` are the
files of two commits, `tests.cjs` drives a real Chromium through suite.cjs, `record.json` holds what an
assessor merges. The captures go through the recorder exactly as an agent's do, so DEST/<id>/report is a
real output. `record.json` keys ending in `+` are merged only when the scripts accept them, so an earlier
version builds the same topic without the fields it does not know. Needs node, Playwright and ffmpeg.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
SKILL = HERE.parents[1] / "skills" / "feature-verify" / "scripts"


def sh(*args, cwd=None, ok=(0,)):
    done = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, text=True)
    if done.returncode not in ok:
        raise SystemExit(f"{' '.join(map(str, args))}\n{done.stdout}{done.stderr}")
    return done.stdout + done.stderr


def commit(repo, files, message):
    for path in repo.iterdir():
        if path.name != ".git":
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    # Fresh timestamps: git takes a file of the same size and time as unchanged and would leave it out of the commit.
    shutil.copytree(files, repo, dirs_exist_ok=True, copy_function=shutil.copyfile)
    (repo / ".gitignore").write_text("out/\n")
    git = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    sh(*git, "add", "-A")
    sh(*git, "commit", "-q", "--allow-empty", "-m", message)


class Topic:
    def __init__(self, source, dest, scripts):
        self.source, self.scripts = source, scripts
        self.root = dest / source.name
        shutil.rmtree(self.root, ignore_errors=True)
        self.repo, self.base, self.out = self.root / "app", self.root / "base", self.root / "report"
        self.repo.mkdir(parents=True)
        self.spec = json.loads((source / "record.json").read_text())
        self.new = (scripts / "change.py").exists()

    def tool(self, name, *args, ok=(0,)):
        return sh(sys.executable, self.scripts / name, *args, cwd=self.repo, ok=ok)

    def merge(self, fragment):
        path = self.root / "fragment.json"
        path.write_text(json.dumps(self.known(fragment), ensure_ascii=False))
        self.tool("record.py", "merge", self.out, path)

    def known(self, value):
        if isinstance(value, dict):
            return {k.rstrip("+"): self.known(v) for k, v in value.items() if self.new or not k.endswith("+")}
        return [self.known(v) for v in value] if isinstance(value, list) else value

    def run(self, label, options, command, ok=(0,)):
        where = ["--cwd", self.base] if label == "base" else []
        return self.tool("run_capture.py", self.out, "--label", label, *where, *options, "--", *command, ok=ok)

    def build(self):
        sh("git", "init", "-q", "-b", "main", self.repo)
        commit(self.repo, self.source / "base", "base")
        commit(self.repo, self.source / "head", "feature")
        sh("git", "-C", self.repo, "worktree", "add", "-q", "--detach", self.base, "HEAD~1")
        plan = self.spec
        self.tool("record.py", "init", self.out, "--feature", plan["feature"], "--repo", self.repo, "--head", "HEAD",
                  "--base", "HEAD~1", "--assessor", "assessor", *plan.get("init", []))
        planned = [{k: v for k, v in c.items() if k in ("id", "statement", "source", "levels", "expected", "budget")}
                   for c in plan["criteria"]]
        for first in range(0, len(planned), 5):
            self.merge({"criteria": planned[first:first + 5]})
        if "use_cases" in plan:
            self.merge({"use_cases": plan["use_cases"]})
        for probe in plan.get("probes", []):
            for label in probe["labels"]:
                self.run(label, probe["options"], probe["command"], ok=(0, 1, 3))
        if (self.source / "tests.cjs").exists():
            spec = self.root / "tests.cjs"
            probe = self.scripts / "layout_probe.js"
            spec.write_text((self.source / "tests.cjs").read_text() + f"\nmodule.exports.probe = {json.dumps(str(probe))};\n")
            options = ["--level", "e2e", "--junit", "out/junit.xml", "--collect", "out/media"]
            if "use_cases" in plan:
                options += ["--use-case", plan["use_cases"][0]["id"], "--scenario-results", "out/scenario.json"]
            command = ["node", HERE / "suite.cjs", spec]
            for label in ("head", "head", "base"):
                self.run(label, options, command, ok=(0, 1, 3))
            if "use_cases" in plan:
                self.run("head", options[:6] + ["--demo-results", "out/demo.json"], command)
        self.frames()
        judged = [self.evidence(c) for c in plan["criteria"]]
        for first in range(0, len(judged), 5):
            self.merge({"criteria": judged[first:first + 5]})
        self.merge({k: plan[k] for k in ("limitations", "decisions", "next_steps") if k in plan})
        movies = []
        if "use_cases" in plan:
            uid, runs = plan["use_cases"][0]["id"], [r["id"] for r in self.record()["runs"] if r.get("scenario")]
            for run in (runs[0], runs[2]):
                movies.append(self.tool("use_case_video.py", self.out, uid, "--run", run))
            movies.append(self.tool("before_after_video.py", self.out, uid))
            movies.append(self.tool("demo_video.py", self.out))
        self.tool("render.py", self.out)
        gate = self.tool("contract_check.py", self.out, ok=(0, 1))
        return f"{self.source.name}: {gate.strip()}"

    def record(self):
        return json.loads((self.out / "verification.json").read_text())

    def frames(self):
        record = self.record()
        runs = {r["id"]: r["label"] for r in record["runs"]}
        seen = set()
        for art in record["artifacts"]:
            key = (runs.get(art.get("run")), Path(art["path"]).name.split("-", 2)[-1])
            if art["kind"] == "video" and key not in seen:
                seen.add(key)
                self.tool("keyframes.py", self.out, art["id"], "--every", "0.5", "--max", "60", "--no-sheet")

    def artifact(self, obs):
        """The first artifact of the named file in a head or base run; a video name takes its frame at `at`."""
        record = self.record()
        runs = {r["id"]: r["label"] for r in record["runs"]}
        label = "base" if obs.get("state") == "before" else "head"
        name = obs["file"]
        found = next(a for a in record["artifacts"] if runs.get(a.get("run")) == label and a["path"].endswith("-" + name))
        if found["kind"] != "video":
            return found["id"]
        frames = [a for a in record["artifacts"] if a.get("derived_from") == found["id"] and a["kind"] == "keyframe"]
        # A use case's frame must lie inside its checkpoint's interval; elsewhere the last one is the settled state.
        ends = [cp["video"]["end_s"] for r in record["runs"] for cp in (r.get("scenario", {}).get("manifest") or {}).get("checkpoints", [])
                if cp.get("video", {}).get("artifact") == found["id"]]
        return max((a for a in frames if a["at_s"] <= min(ends, default=1e9)), key=lambda a: a["at_s"])["id"]

    def evidence(self, criterion):
        record = self.record()
        heads = {}
        for run in record["runs"]:
            if run["label"] == "head":
                heads.setdefault(run["level"], run["id"])
        out = {k: v for k, v in criterion.items() if k in ("id", "verdict", "rationale", "change+")}
        out["checks"] = [{**{k: v for k, v in check.items()}, "run": heads[check["level"]]} for check in criterion.get("checks", [])]
        out["observations"] = [{**{k: v for k, v in obs.items() if k not in ("file", "at")}, "artifact": self.artifact(obs),
                                "expected": criterion["expected"][("before:" if obs.get("state") == "before" else "") + obs["level"]]}
                               for obs in criterion.get("observations", [])]
        return out


def attempt(source, dest, scripts):
    started = time.monotonic()
    try:
        return f"{Topic(source, dest, scripts).build()} ({time.monotonic() - started:.0f} s)"
    except (Exception, SystemExit) as exc:
        return f"{source.name}: BUILD FAILED {type(exc).__name__}: {exc}"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("topics", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--scripts", type=Path, default=SKILL)
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    dest = args.dest.resolve()
    sources = sorted(p for p in args.topics.resolve().iterdir() if (p / "record.json").exists() and (not args.only or p.name in args.only))
    with ThreadPoolExecutor(args.jobs) as pool:
        for line in pool.map(lambda source: attempt(source, dest, args.scripts.resolve()), sources):
            print(line, flush=True)


if __name__ == "__main__":
    main()
