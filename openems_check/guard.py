#!/usr/bin/env python3
"""Early-warning guard for long openEMS runs (standard library only, Python 3.9+).

    python -m openems_check.guard [--smoke-steps 3000] [--max-minutes N] [--grace-steps 2000]
                            [--stall-minutes 10] [--rise-steps 150000] -- COMMAND...

COMMAND is the normal case command, e.g. `python -I openems_case.py SNAP OUT --cell 0.2 --threads 6`.

1. SMOKE: COMMAND runs with `--nts SMOKE_STEPS` and the outdir OUT replaced by OUT_smoke (deleted afterwards).
   It must exit 0, print a Timestep line, and pass the line checks below. Real runs print their first line
   at about step 650 with energy exactly 0 and reach a nonzero energy at about step 3000, hence the default.
2. WATCH: COMMAND runs for real, its output passes through, and every Timestep line is checked.

Checks (the first failure kills the process tree and exits with its code and a one-line reason):
  3  model cannot work: "Unused primitive ... port_*" warning (at once); NaN/inf; energy 0 past --grace-steps;
     energy more than +6 dB above the highest value seen so far (instability: a blow-up passes its peak;
     a healthy run's sampled energy swings 15 dB or more between lines, so a minimum-based rule fails).
     The trend checks (instability, flat, rising, projection) stay off until 1.2 x the printed "Excitation
     signal length is: N timesteps" (60000 steps if not printed): the source is on, the energy swings.
  4  stalled: no Timestep line for --stall-minutes.
  5  energy flat (10 identical lines past the grace) or still rising --rise-steps after the start (no peak).
Warning only (once): the projected -33 dB step (or the `--end` value in COMMAND) lies beyond 1.5 x the
`--nts` cap (default 600000), or the projected run time exceeds --max-minutes, on 3 successive lines. The
projection is a linear fit of dB against step over the last max(20000 steps, 25 % of the steps so far), after
the peak only; the warning prints the fit and its window.
Exit 0 only when COMMAND exits 0 (and the guard stopped nothing). Under the farm lock:
  emfdtd-farm lock cpu:MACHINE --max-minutes N -- python openems_guard.py -- python -I openems_case.py ...
Real data (docs/lessons.md 14): a healthy run has energy 0.00e+00 at step 653, about 1e-21 at 3265, peaks
near step 50000, then decays; ringing after the decay stays under +4 dB above the minimum.
"""

import argparse
import math
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

LINE = re.compile(
    r"\[@\s*(?:(\d+)h)?(?:(\d+)m)?(\d+)s\]\s*Timestep:\s*(\d+).*?Energy:\s*~?\s*([-+0-9.eEnaifNAIF]+)"
)
EXCITATION = re.compile(r"Excitation signal length is:\s*(\d+)\s*timesteps", re.I)
QUIET_MARGIN, DEFAULT_QUIET = 1.2, 60000  # no trend checks while the source is on (+20 %); default if unknown
PORT_WARN = re.compile(r"Unused primitive.*property:\s*port_", re.I)
BADNUM = re.compile(r"\b[-+]?(nan|inf)\b", re.I)
RISE_DB, FLAT_LINES, WINDOW = 6.0, 10, 2000
CAP_MARGIN, AGREE = 1.5, 3  # warn only when the projection is 1.5x past the cap three lines in a row
DEFAULT_NTS, DEFAULT_END = 600000, 5e-4


def parse_line(line):
    """Return dict(step, energy, seconds) for a Timestep line, else None. A NaN energy gives float nan."""
    m = LINE.search(line)
    if not m:
        return None
    h, mi, s, step, e = m.groups()
    try:
        energy = float(e)
    except ValueError:
        energy = float("nan")
    return {"step": int(step), "energy": energy, "seconds": int(h or 0) * 3600 + int(mi or 0) * 60 + int(s)}


def parse_excitation(line):
    """Excitation length from the console line "Excitation signal length is: N timesteps", or None."""
    m = EXCITATION.search(line)
    return int(m.group(1)) if m else None


def quiet_until(excitation_steps):
    """Step before which the energy trend checks stay off (the source is on and the energy swings freely)."""
    return int(excitation_steps * QUIET_MARGIN) if excitation_steps else DEFAULT_QUIET


def parse_event(line):
    """Return 'port' for an unused-port warning, 'nan' for a NaN/inf on a non-Timestep line, else None."""
    if PORT_WARN.search(line):
        return "port"
    return None


def parse_command(cmd):
    """Return (target_db, nts_cap, smoke_cmd_builder info) read from the command."""
    end, nts = DEFAULT_END, DEFAULT_NTS
    for i, t in enumerate(cmd):
        if t == "--end" and i + 1 < len(cmd):
            end = float(cmd[i + 1])
        if t == "--nts" and i + 1 < len(cmd):
            nts = int(cmd[i + 1])
    return 10 * math.log10(end), nts


def outdir_index(cmd):
    """Index of the second positional argument after the first *.py token (the outdir), or None."""
    py = next((i for i, t in enumerate(cmd) if t.endswith(".py")), None)
    if py is None:
        return None
    flags = {"--post-only", "--setup-only"}
    pos, i = 0, py + 1
    while i < len(cmd):
        t = cmd[i]
        if t.startswith("--"):
            i += 1 if (t in flags or "=" in t) else 2
            continue
        pos += 1
        if pos == 2:
            return i
        i += 1
    return None


def smoke_command(cmd, steps):
    """Return (command with --nts STEPS and OUT_smoke, smoke outdir)."""
    idx = outdir_index(cmd)
    if idx is None:
        raise ValueError("cannot find the outdir argument in the command")
    out = list(cmd)
    smoke_dir = out[idx].rstrip("/\\") + "_smoke"
    out[idx] = smoke_dir
    if "--nts" in out:
        out[out.index("--nts") + 1] = str(steps)
    else:
        out += ["--nts", str(steps)]
    return out, smoke_dir


class State:
    def __init__(self):
        self.hist = []  # (step, energy, seconds)
        self.peak = 0.0
        self.peak_step = None
        self.same = 0
        self.warned = False
        self.over = 0  # successive projections beyond the limit


def project_fit(hist, target_db, window=None):
    """Fit dB (vs the peak) against step over a long window after the peak.

    The window is the last max(20000 steps, 25 % of the steps so far), never reaching before the peak: the
    ring-down oscillates, so a short window gives nonsense. Returns (end_step, slope_db_per_1000, first, last)
    or None when there is no decay to fit."""
    pts = [(s, e) for s, e, _ in hist if e > 0]
    if len(pts) < 10:
        return None
    peak_e = max(e for _, e in pts)
    peak_s = max(s for s, e in pts if e == peak_e)
    last = pts[-1][0]
    window = window or max(20000, last // 4)
    first = max(last - window, peak_s)
    w = [(s, 10 * math.log10(e / peak_e)) for s, e in pts if s >= first]
    if len(w) < 10:
        return None
    n = len(w)
    sx, sy = sum(p[0] for p in w), sum(p[1] for p in w)
    sxx, sxy = sum(p[0] ** 2 for p in w), sum(p[0] * p[1] for p in w)
    den = n * sxx - sx * sx
    if den == 0:
        return None
    slope = (n * sxy - sx * sy) / den
    if slope >= 0:
        return None
    icpt = (sy - slope * sx) / n
    return (target_db - icpt) / slope, slope * 1000, w[0][0], last


def project_end(hist, target_db, window=None):
    """Projected step where the energy reaches target_db dB below its peak, or None (see project_fit)."""
    fit = project_fit(hist, target_db, window)
    return fit[0] if fit else None


def check_state(st, rec, opts):
    """Update the state with one Timestep record. Return (failure or None, warnings).

    failure is (code, reason); opts keys: grace, rise, target_db, nts, max_minutes."""
    step, e, sec = rec["step"], rec["energy"], rec["seconds"]
    warns = []
    if math.isnan(e) or math.isinf(e):
        return (3, "nan or inf energy at step %d" % step), warns
    st.hist.append((step, e, sec))
    prev_peak = st.peak
    if e > st.peak:
        st.peak, st.peak_step = e, step
    if step > opts["grace"] and e <= 0:
        return (3, "energy is 0 at step %d (port never excited?)" % step), warns
    if step <= opts.get("quiet_until", DEFAULT_QUIET):
        return None, warns  # the source is still on: no instability, flat, rise or projection checks
    if prev_peak > 0 and e > prev_peak * 10 ** (RISE_DB / 10):
        return (
            3,
            "instability: energy %.1f dB above the highest value seen so far at step %d"
            % (10 * math.log10(e / prev_peak), step),
        ), warns
    st.same = st.same + 1 if len(st.hist) > 1 and e == st.hist[-2][1] else 0
    if step > opts["grace"] and st.same >= FLAT_LINES:
        return (5, "energy flat at %.3g for %d lines (step %d)" % (e, st.same, step)), warns
    if st.peak_step is not None and step - st.peak_step < WINDOW and step > opts["rise"]:
        return (5, "energy still rising at step %d, no peak yet" % step), warns
    if not st.warned and st.peak_step is not None and step >= st.peak_step + WINDOW and e < st.peak:
        fit = project_fit(st.hist, opts["target_db"])
        msg = None
        if fit is not None:
            tgt, slope, w0, w1 = fit
            if tgt > opts["nts"] * CAP_MARGIN:
                msg = "projected %.1f dB end at step %d is beyond %.1f x the step cap %d" % (
                    opts["target_db"],
                    tgt,
                    CAP_MARGIN,
                    opts["nts"],
                )
            elif opts.get("max_minutes") and len(st.hist) > 5:
                (s0, _, t0), (s1, _, t1) = st.hist[-6], st.hist[-1]
                if t1 > t0 and s1 > s0:
                    total = (t1 + (tgt - s1) * (t1 - t0) / (s1 - s0)) / 60
                    if total > opts["max_minutes"]:
                        msg = "projected run time %.0f min exceeds --max-minutes %g" % (
                            total,
                            opts["max_minutes"],
                        )
            if msg:
                msg += " (fit %.3f dB per 1000 steps over steps %d to %d)" % (slope, w0, w1)
        st.over = st.over + 1 if msg else 0
        if st.over >= AGREE:
            st.warned = True
            warns.append("WARNING: " + msg)
    return None, warns


def kill_tree(proc):
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def run_watched(cmd, opts, out=None):
    """Run cmd, pass its output through, apply the checks. Return (exit code, reason)."""
    out = out or sys.stdout
    kw = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, errors="replace", **kw
    )
    q = queue.Queue()

    def reader():
        for ln in proc.stdout:
            q.put(ln)
        q.put(None)

    threading.Thread(target=reader, daemon=True).start()
    st, last_progress, seen = State(), time.monotonic(), 0
    opts = dict(opts)
    print(
        "guard: no excitation length yet, trend checks (instability, flat, projection) start at step %d"
        " unless it is printed" % opts.get("quiet_until", DEFAULT_QUIET),
        file=out,
        flush=True,
    )
    stall = opts["stall_minutes"] * 60
    while True:
        try:
            ln = q.get(timeout=0.2)
        except queue.Empty:
            if stall and time.monotonic() - last_progress > stall:
                kill_tree(proc)
                return 4, "stalled: no Timestep line for %g minutes" % opts["stall_minutes"]
            continue
        if ln is None:
            break
        out.write(ln)
        out.flush()
        fail = None
        if parse_event(ln) == "port":
            fail = (3, "port primitive unused (port never excited): " + ln.strip())
        elif LINE.search(ln) is None and BADNUM.search(ln) and "Timestep" in ln:
            fail = (3, "nan or inf in console line: " + ln.strip())
        exc = parse_excitation(ln)
        if exc:
            opts["quiet_until"] = quiet_until(exc)
            print(
                "guard: excitation %d steps, trend checks start at step %d" % (exc, opts["quiet_until"]),
                file=out,
                flush=True,
            )
        rec = parse_line(ln)
        if rec:
            seen += 1
            last_progress = time.monotonic()
            if not fail:
                fail, warns = check_state(st, rec, opts)
                for w in warns:
                    print(w, file=out, flush=True)
        if fail:
            kill_tree(proc)
            return fail
    rc = proc.wait()
    if rc != 0:
        return rc, "command exited with %d" % rc
    if opts.get("need_lines") and not seen:
        return 3, "no Timestep line printed"
    return 0, "ok"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--smoke-steps", type=int, default=3000)
    ap.add_argument("--max-minutes", type=float, default=None)
    ap.add_argument("--grace-steps", type=int, default=2000)
    ap.add_argument("--stall-minutes", type=float, default=10.0)
    ap.add_argument("--rise-steps", type=int, default=150000)
    ap.add_argument("command", nargs=argparse.REMAINDER)
    a = ap.parse_args(argv)
    cmd = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not cmd:
        ap.error("COMMAND missing after --")
    target, nts = parse_command(cmd)
    opts = {
        "grace": a.grace_steps,
        "rise": a.rise_steps,
        "target_db": target,
        "nts": nts,
        "max_minutes": a.max_minutes,
        "stall_minutes": a.stall_minutes,
    }
    if a.smoke_steps > 0:
        scmd, sdir = smoke_command(cmd, a.smoke_steps)
        print("guard: smoke run, %d steps, outdir %s" % (a.smoke_steps, sdir), flush=True)
        sopts = dict(opts, nts=a.smoke_steps, rise=10**12, max_minutes=None, need_lines=True)
        try:
            code, why = run_watched(scmd, sopts)
        finally:
            shutil.rmtree(sdir, ignore_errors=True)
        if code != 0:
            print("guard: smoke failed (%d): %s" % (3 if code != 4 else 4, why), flush=True)
            return 3 if code not in (4, 5) else code
        print("guard: smoke passed, starting the real run", flush=True)
    code, why = run_watched(cmd, opts)
    print("guard: %s (exit %d)" % (why, code), flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
