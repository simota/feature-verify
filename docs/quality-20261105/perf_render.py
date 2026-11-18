"""Median wall time of render.main + contract_check.main over a copied output directory (N runs), and page bytes."""
import sys, time, shutil, statistics, pathlib, io, contextlib
sys.path.insert(0, "skills/feature-verify/scripts"); import render, contract_check
src, work = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]); n = int(sys.argv[3])
if work.exists(): shutil.rmtree(work)
shutil.copytree(src, work)
r, g = [], []
for _ in range(n):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        t = time.perf_counter(); render.main([str(work)]); r.append(time.perf_counter() - t)
        t = time.perf_counter(); contract_check.main([str(work)]); g.append(time.perf_counter() - t)
q = lambda a: sorted(a)[int(len(a) * .95) - 1]
print(f"render median {statistics.median(r)*1000:.1f}ms p95 {q(r)*1000:.1f}ms | gate median {statistics.median(g)*1000:.1f}ms p95 {q(g)*1000:.1f}ms | dashboard {(work/'dashboard.html').stat().st_size}B summary {(work/'summary.html').stat().st_size}B")
