"""sched.py OUT BUILDER PROMPTDIR TASKS CONDITIONS(name=skilldir|none,...) REPS SEED: seeded random order, four at a time.

Run it again with the same arguments to go on: finished trials are kept. A session the provider refused before its first model turn
was never a trial and waits for the next start. One cut off by the provider or the container is set aside as <trial>.infra and run once
more; the second time it stays, and scores as it is. A usage limit stops the queue (exit 4) instead of spending it on refusals."""
import json, os, random, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

S = os.path.dirname(os.path.abspath(__file__))


def outcome(d):
    """'done', 'refused' (no model turn), 'cut' (stopped by provider or container), and whether a usage limit did it."""
    last, worked = None, False
    try:
        for line in open(d + "/stream.jsonl"):
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("type") == "result":
                last = event
            worked |= event.get("type") == "assistant" and any(b["type"] == "tool_use" for b in event["message"]["content"])
        code = open(d + "/exit").read().strip()
    except OSError:
        return "cut", False
    status = (last or {}).get("api_error_status")
    if code == "124" or (last and not status):
        return "done", False
    return ("cut" if worked else "refused"), status == 429


def main():
    out, builder, prompts, tasks, conds, reps, seed = sys.argv[1:8]
    conds = dict(c.split("=") for c in conds.split(","))
    os.makedirs(out, exist_ok=True)
    jobs = [(c, t, r) for t in tasks.split(",") for c in conds for r in range(1, int(reps) + 1)]
    random.Random(int(seed)).shuffle(jobs)
    json.dump(jobs, open(out + "/order.json", "w"))
    limited = threading.Event()

    def one(job):
        c, t, r = job
        name = f"{c}-{t}-{r}"
        d = f"{out}/{name}"
        while not limited.is_set() and not os.path.exists(d + "/end"):
            if os.path.exists(d):
                os.rename(d, f"{d}.stopped-{int(time.time())}")
            subprocess.run([S + "/trial.sh", builder, t, conds[c], d, f"{prompts}/{t}.txt"],
                           stdout=subprocess.DEVNULL, stderr=open(out + "/sched.err", "a"))
            state, limit = outcome(d)
            with open(out + "/log.txt", "a") as log:
                log.write(f'{time.strftime("%H:%M:%S")} {name} {state}{" usage limit" if limit else ""}\n')
            if limit:
                limited.set()
            if state == "refused":
                os.rename(d, f"{d}.refused-{int(time.time())}")
                if not limit:
                    return
            elif state == "cut" and not os.path.exists(d + ".infra"):
                os.rename(d, d + ".infra")

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, jobs))
    left = [f"{c}-{t}-{r}" for c, t, r in jobs if not os.path.exists(f"{out}/{c}-{t}-{r}/end")]
    print(f"{len(jobs) - len(left)} finished, {len(left)} left" + ("; stopped at a usage limit" if limited.is_set() else ""))
    return 4 if limited.is_set() else 1 if left else 0


if __name__ == "__main__":
    sys.exit(main())
