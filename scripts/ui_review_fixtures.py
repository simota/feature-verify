#!/usr/bin/env python3
"""Build identical before/after HTML inputs for optional browser verification.

    python3 scripts/ui_review_fixtures.py --base REF --out DIR

Run from a Git checkout. DIR must not exist. The core product remains dependency
free; this development helper uses ffmpeg to make a playable synthetic video.
All data comes from the repository's executed capture fixtures. Added criteria
are explicitly synthetic UI states, never evidence of a real feature or user
outcome. Every renderer receives the same immutable record and evidence bytes.
"""
import argparse
import collections
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from unittest import mock
import zlib


REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "skills" / "feature-verify" / "scripts"
STATES = ("complete", "mixed", "long-many", "empty", "missing-evidence", "all-out-of-scope")
HTML_PAGES = ("dashboard.html", "summary.html", "progress.html", "screen-transitions.html",
              "test-specification.html", "test-procedure.html", "test-report.html")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def synthetic_png(width, height, before=False):
    """A deterministic geometry target, explicitly not a captured product UI."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    colors = ((245, 247, 250), (224, 231, 240), (191, 209, 228), (169, 200, 184))
    if before:
        colors = ((248, 245, 241), (237, 224, 210), (221, 196, 173), (198, 172, 161))
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            color = colors[((x // max(1, width // 4)) + (y // max(1, height // 5))) % len(colors)]
            if x % max(1, width // 4) < 2 or y % max(1, height // 5) < 2:
                color = (61, 74, 91)
            rows.extend(color)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))


def git(*args):
    return subprocess.check_output(["git", "-C", str(REPO), *args])


def baseline_modules(base, destination):
    commit = git("rev-parse", "--verify", "--end-of-options", base + "^{commit}").decode().strip()
    paths = git("ls-tree", "-r", "--name-only", commit, "skills/feature-verify/scripts").decode().splitlines()
    destination.mkdir()
    for path in paths:
        if path.endswith(".py"):
            (destination / Path(path).name).write_bytes(git("show", commit + ":" + path))
    if not (destination / "render.py").is_file():
        raise SystemExit("The base ref does not contain the report renderer")
    return commit


def variant(record, name, lang):
    data = copy.deepcopy(record)
    data["meta"]["lang"] = lang
    data["meta"]["feature"] = "[UI verification fixture] " + name
    if name in ("mixed", "long-many"):
        partial = copy.deepcopy(data["criteria"][0])
        partial.update(id="AC-002", verdict="Partial",
                       statement="[Fixture] The cart total retains a cautious declaration",
                       rationale="Synthetic conservative declaration for UI verification")
        failed = copy.deepcopy(data["criteria"][0])
        failed.update(id="AC-003", verdict="Failed",
                      statement="[Fixture] A mismatch keeps its evidence and recovery information")
        failed["observations"][0].update(matches=False, observed="[Fixture] Total differs from the expectation")
        data["criteria"].extend((partial, failed,
            {"id": "AC-004", "statement": "[Fixture] 未検証の入力保持と再試行 / Preserve input and retry",
             "levels": ["unit", "e2e"], "verdict": "Unverified"},
            {"id": "AC-005", "statement": "[Fixture] 明示的な対象外 / Explicitly out of scope",
             "levels": [], "verdict": "NotApplicable", "rationale": "Synthetic agreed exclusion"}))
        data["decisions"] = ["[Fixture] 日英の表示を同じ記録で照合します。 / Compare both languages."]
        data["limitations"] = ["[Fixture] 実ユーザーテストではありません。 / This is not a user test."]
        data["next_steps"] = ["[Fixture] 未検証の基準を確認し、必要な証拠を追加します。"]
    if name == "long-many":
        long_text = ("長い受け入れ条件を省略せず、状態・理由・次に取れる操作を照合します。 " * 8
                     + "Requirements remain readable: " + "unbroken_token_" * 18
                     + " <script>fixture only</script> & quotes: ' \"")
        data["criteria"][3]["statement"] = "[Fixture] " + long_text
        for index in range(6, 51):
            data["criteria"].append({"id": "AC-%03d" % index,
                                     "statement": "[Fixture %02d] " % index + long_text,
                                     "levels": ["unit", "e2e"], "verdict": "Unverified"})
        data["meta"]["feature"] += " — " + "非常に長い検証対象の名称 / Long feature name " * 5
    if name == "empty":
        for key in ("criteria", "runs", "artifacts", "decisions", "limitations", "next_steps"):
            data[key] = []
    if name == "all-out-of-scope":
        data["criteria"] = [{"id": "AC-%03d" % index, "statement": "[Fixture] Excluded requirement %d" % index,
                             "levels": [], "verdict": "NotApplicable", "rationale": "Synthetic agreed exclusion"}
                            for index in range(1, 4)]
    return data


def prepare_inputs(out):
    sys.path.insert(0, str(REPO / "tests"))
    import test_pipeline as fixtures
    import test_flow_devices as devices
    import test_scenario_capture as captures
    import validation
    import vrecord
    clips = {state: out / ("fixture-video-" + state + ".webm") for state in ("before", "after")}
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("Browser fixtures need ffmpeg for a real, playable synthetic video")
    for state, clip in clips.items():
        filters = ["-vf", "hue=h=45"] if state == "before" else []
        subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc2=size=640x360:rate=10:duration=3", *filters,
                        "-c:v", "libvpx", "-threads", "1", str(clip)], check=True)
    desktop = synthetic_png(1280, 720)
    desktop_before = synthetic_png(1280, 720, True)

    class BrowserPipeline(fixtures.Pipeline):
        def capture_video(self, state="after"):
            # Keep the real recorder path and IDs, but use an intact container.
            # The unit-test fixture appends a label after its tiny video stub;
            # appending that label to an encoded WebM creates a segment warning.
            video = self.scratch / ("clip-" + state + ".webm")
            shutil.copyfile(clips[state], video)
            repo = ["--state", "before", "--repo", str(self.base_worktree())] if state == "before" else []
            code, message = fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", *repo, str(video))
            self.assertEqual(code, 0, message)
            frame = self.scratch / ("frame-" + state + ".png")
            frame.write_bytes(desktop_before if state == "before" else desktop)
            with vrecord.locked(self.out):
                record_ = vrecord.load(self.out)
                source = record_["artifacts"][-1]
                vrecord.register_artifact(self.out, record_, frame, "keyframe", derived_from=source["id"],
                                          commit=source["commit"], at_s=1.0)
                vrecord.save(self.out, record_)

    fixture = BrowserPipeline()
    fixture.setUp()
    with mock.patch.multiple(fixtures, PNG=desktop, PNG_BEFORE=desktop_before):
        fixture.full_run()
    code, message = fixture.merge_criterion()
    if code:
        raise RuntimeError(message)
    record = vrecord.load(fixture.out)
    inputs = out / "inputs"
    inputs.mkdir()
    manifest = {"synthetic": True,
                "provenance": "Executed repository fixtures plus synthetic UI states; not user data or a user test",
                "playback": "Pipeline videos are distinct, intact three-second VP8 WebM containers (before hue=45, after original); no appended labels. This replaces earlier browser-fixture streams, not existing evidence files or unit tests.",
                "video_sha256": {state: sha256(path) for state, path in clips.items()},
                "images": "Synthetic geometric PNG targets, not product screenshots: desktop 1280x720, mobile 390x844; captured and hashed by the production recorder",
                "cases": {}}

    def save_case(name, lang, source, data):
        destination = inputs / (name + "-" + lang)
        destination.mkdir()
        if data["artifacts"]:
            shutil.copytree(source / "evidence", destination / "evidence")
        if name == "missing-evidence":
            missing = next(a for a in data["artifacts"] if a["id"] == "ART-006")
            (destination / missing["path"]).unlink()
        validation.validate_record(data)
        write_json(destination / "verification.json", data)
        evaluation, broken, invalid = vrecord.evaluate_all(destination, data)
        manifest["cases"][destination.name] = {
            "record_sha256": sha256(destination / "verification.json"), "criteria": len(data["criteria"]),
            "artifacts": len(data["artifacts"]), "runs": len(data["runs"]),
            "verdicts": dict(collections.Counter(value["effective"] for value in evaluation.values())),
            "broken": sorted(broken), "invalid_runs": sorted(invalid),
            "evidence_sha256": {a["path"]: sha256(destination / a["path"])
                                for a in data["artifacts"] if (destination / a["path"]).is_file()}}

    for name in STATES:
        if name == "long-many":
            continue
        for lang in ("ja", "en"):
            save_case(name, lang, fixture.out, variant(record, name, lang))

    # Keep actual captured runs, their logs and their provenance in the stress
    # case. Do not fabricate duplicate run IDs or drop columns to make it fit.
    with mock.patch.multiple(fixtures, PNG=desktop, PNG_BEFORE=desktop_before):
        for _ in range(21):
            code, message = fixture.run_suite("unit", "head")
            if code:
                raise RuntimeError(message)
    long_record = vrecord.load(fixture.out)
    for lang in ("ja", "en"):
        save_case("long-many", lang, fixture.out, variant(long_record, "long-many", lang))

    # Exercise real recorded transitions too, rather than declaring the empty
    # standalone diagram page sufficient coverage of its device controls.
    for name in ("flows", "flows-states"):
        flow_fixture = devices.DeviceCapture()
        if name == "flows-states":
            # Record rules in PLAN, before capture pins their digest. Adding
            # them to an existing record afterwards would invalidate evidence.
            plan = copy.deepcopy(captures.plan())
            plan["rules"] = [
                {"id": "RL-001", "description": "Checkout never ends on the error page",
                 "screen": {"system": "shop", "screen": "error"}},
                {"id": "RL-002", "description": "After the admin page, never back to the cart",
                 "after": {"system": "admin", "screen": "order"}, "screen": {"system": "shop", "screen": "cart"}}]
            with mock.patch.object(captures, "plan", return_value=plan):
                flow_fixture.setUp()
        else:
            flow_fixture.setUp()
        base = flow_fixture.tmp / "base"
        fixtures.git(flow_fixture.repo, "worktree", "add", "-q", "--detach", str(base), "HEAD~1")
        for device in ("desktop", "mobile"):
            width, height = (1280, 720) if device == "desktop" else (390, 844)
            with mock.patch.dict(os.environ, {"FLOW_PNG": synthetic_png(width, height).hex()}):
                flow_fixture.capture_device(device)
            with mock.patch.dict(os.environ, {"FLOW_DEVICE": device, "FLOW_PNG": synthetic_png(width, height, True).hex()}):
                code, message = flow_fixture.capture(label="base", cwd=base)
            if code:
                raise RuntimeError(message)
        for lang in ("ja", "en"):
            data = vrecord.load(flow_fixture.out)
            data["meta"].update(lang=lang, feature="[UI verification fixture] Recorded " + name)
            save_case(name, lang, flow_fixture.out, data)
    write_json(inputs / "manifest.json", manifest)
    # Keep the temporary repositories until the enclosing CI job ends. Their
    # locations remain valid when the real renderer checks pinned revisions.
    return manifest


def render_all(out, manifest, baseline):
    # The progress view displays elapsed time and a rendering timestamp. Freeze
    # only the renderer process clock so visual pairs describe the same instant,
    # even though before and after are rendered sequentially. Capture timestamps,
    # source records, evidence bytes and the browser clock remain untouched.
    runner = ("import runpy, sys\nfrom pathlib import Path\nfrom unittest.mock import patch\n"
              "script, report, epoch = sys.argv[1:]\n"
              "sys.path.insert(0, str(Path(script).parent))\n"
              "sys.argv = [script, report]\n"
              "with patch('time.time', return_value=float(epoch)):\n"
              "    runpy.run_path(script, run_name='__main__')\n")
    for label, scripts in (("before", baseline), ("after", SCRIPTS)):
        destination = out / label
        destination.mkdir()
        results = {}
        for name, case in manifest["cases"].items():
            target = destination / name
            shutil.copytree(out / "inputs" / name, target)
            before = (target / "verification.json").read_bytes()
            result = subprocess.run([sys.executable, "-c", runner, str(scripts / "render.py"), str(target),
                                     str(manifest["fixed_render_epoch"])],
                                    text=True, capture_output=True)
            (destination / (name + ".log")).write_text(result.stdout + result.stderr, encoding="utf-8")
            if result.returncode:
                raise RuntimeError("%s %s: %s" % (label, name, result.stderr))
            if (target / "verification.json").read_bytes() != before:
                raise RuntimeError("Renderer changed the source record: " + name)
            if sha256(target / "verification.json") != case["record_sha256"]:
                raise RuntimeError("Input digest differs: " + name)
            for relative, digest in case["evidence_sha256"].items():
                if sha256(target / relative) != digest:
                    raise RuntimeError("Renderer changed evidence: " + relative)
            results[name] = {"record_sha256": case["record_sha256"],
                             "html_sha256": {page: sha256(target / page) for page in HTML_PAGES}}
        write_json(destination / "render-manifest.json", results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Existing commit/ref to compare, usually the pull request base SHA")
    parser.add_argument("--out", type=Path, required=True, help="A new directory outside any fixture checkout")
    args = parser.parse_args()
    out = args.out.resolve()
    if out.exists():
        parser.error("--out already exists; use a fresh directory to preserve comparison evidence")
    out.mkdir(parents=True)
    (out / "scratch").mkdir()
    (out / "state").mkdir()
    os.environ["FEATURE_VERIFY_STATE_DIR"] = str(out / "state")
    os.environ["TMPDIR"] = str(out / "scratch")
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    tempfile.tempdir = str(out / "scratch")
    baseline = out / "baseline-scripts"
    base_sha = baseline_modules(args.base, baseline)
    manifest = prepare_inputs(out)
    manifest["fixed_render_epoch"] = round(time.time(), 6)
    manifest["base_commit"] = base_sha
    manifest["head_commit"] = git("rev-parse", "HEAD").decode().strip()
    manifest["source_worktree_dirty"] = bool(git("status", "--porcelain"))
    write_json(out / "fixture-manifest.json", manifest)
    render_all(out, manifest, baseline)
    print("Prepared and rendered %d identical before/after fixture pairs in %s" % (len(manifest["cases"]), out))


if __name__ == "__main__":
    main()
