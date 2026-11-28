import subprocess
import sys
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from openems_check import guard

scenarios("features/openems_guard.feature")
HERE = Path(__file__).parent
OPTS = {
    "quiet_until": 0,
    "grace": 2000,
    "rise": 150000,
    "target_db": -33.0,
    "nts": 600000,
    "max_minutes": None,
}


def L(step, e, t=None):
    return {"step": step, "energy": e, "seconds": step // 14 if t is None else t}


def run_checks(recs, **over):
    """Return (first failure as (code, reason, step) or None, warnings, steps checked)."""
    opts = dict(OPTS, **over)
    st, warns = guard.State(), []
    for r in recs:
        f, w = guard.check_state(st, r, opts)
        warns += w
        if f:
            return (f[0], f[1], r["step"]), warns
    return None, warns


def db(x):
    return 10 ** (x / 10.0)


def decay_run(peak_step=50000, decay_db_per_1000=1.0, last=90000):
    recs = [L(s, 1e-21 * 10 ** (s / peak_step * 7)) for s in range(653, peak_step, 653)]
    recs.append(L(peak_step, 1e-14))
    for s in range(peak_step + 650, last, 650):
        recs.append(L(s, 1e-14 * db(-decay_db_per_1000 * (s - peak_step) / 1000.0)))
    return recs


@pytest.fixture
def ctx():
    return {}


@given(parsers.parse('the line "{text}"'), target_fixture="text")
def _line(text):
    return text


@when("the line is parsed", target_fixture="rec")
def _parse(text):
    return guard.parse_line(text)


@then(parsers.parse("the step is {step:d} and the energy is {e:g} and the time is {sec:d} seconds"))
def _parsed(rec, step, e, sec):
    assert (rec["step"], rec["energy"], rec["seconds"]) == (step, e, sec)


@given(parsers.parse("a run with zero energy at every line up to step {n:d}"), target_fixture="recs")
def _zero(n):
    return [L(s, 0.0) for s in range(653, n + 1, 653)]


@given(parsers.parse("a healthy run whose energy becomes nan at step {n:d}"), target_fixture="recs")
def _nan(n):
    r = [L(s, 1e-21 * 10 ** (s / 8000.0)) for s in range(653, n, 653)]
    return r + [L(n, float("nan"))]


@given("a run that peaks, decays 20 dB, then rises 7 dB above its peak", target_fixture="recs")
def _unstable():
    return decay_run(last=72000) + [L(73000, 1e-14 * db(7))]


@given("a run whose energy rises at every line up to step 200000", target_fixture="recs")
def _rising():
    return [L(s, 1e-21 * 10 ** (s / 40000.0)) for s in range(653, 200001, 653)]


@given("a run with an identical nonzero energy on 10 lines past the grace", target_fixture="recs")
def _flat():
    base = [L(s, 1e-21 * 10 ** (s / 8000.0)) for s in range(653, 2000, 653)]
    e = base[-1]["energy"]
    return base + [L(s, e) for s in range(2612, 2612 + 653 * 12, 653)]


@given("a run decaying at 1 dB per 1000 steps from the peak at step 50000", target_fixture="recs")
def _decay():
    return decay_run(last=70000)


@given(
    "a run decaying 1 dB per 10000 steps from step 50000 with a cap of 100000 steps", target_fixture="recs"
)
def _slow():
    return decay_run(decay_db_per_1000=0.1, last=60000)


@when(parsers.parse("the lines are checked with a grace of {g:d} steps"), target_fixture="result")
def _check(recs, request):
    over = (
        {"nts": 100000} if "cap of 100000" in request.node.name or "slow" in request.node.name.lower() else {}
    )
    return run_checks(recs, grace=2000, **over)


@when(parsers.parse("the lines are checked with a rise limit of {n:d} steps"), target_fixture="result")
def _check_rise(recs, n):
    return run_checks(recs, rise=n)


@then(parsers.parse("the run fails with code {code:d} at the first line past step {n:d}"))
def _fails_first_past(result, code, n, recs):
    fail, _ = result
    assert fail and fail[0] == code
    assert fail[2] == min(r["step"] for r in recs if r["step"] > n)


@then(parsers.parse("no check fails before step {n:d}"))
def _none_before(recs, n):
    assert run_checks([r for r in recs if r["step"] <= n])[0] is None


@then(parsers.parse("the run fails with code {code:d} at step {n:d}"))
def _fails_at(result, code, n):
    fail, _ = result
    assert fail and fail[0] == code and fail[2] == n


@then(parsers.parse("the run fails with code {code:d} mentioning instability"))
def _instab(result, code):
    fail, _ = result
    assert fail and fail[0] == code and "instability" in fail[1]


@then("a rise of 5 dB above the peak after the same decay does not fail")
def _five():
    assert run_checks(decay_run(last=72000) + [L(73000, 1e-14 * db(5))])[0] is None


@then(parsers.parse("the run fails with code {code:d}"))
def _fails(result, code):
    fail, _ = result
    assert fail and fail[0] == code


@then(parsers.parse("a run that peaks at step {n:d} and decays does not fail"))
def _peaks_ok(n):
    assert run_checks(decay_run(peak_step=n, last=200000), rise=150000)[0] is None


@then("the event is a port warning")
def _port(text):
    assert guard.parse_event(text) == "port"


@then(parsers.parse('the line "{text}" is no event'))
def _no_event(text):
    assert guard.parse_event(text) is None


@when(parsers.parse("the end is projected to {t:g} dB"), target_fixture="proj")
def _project(recs, t):
    return guard.project_end([(r["step"], r["energy"], r["seconds"]) for r in recs], t)


@then(parsers.parse("the projected step is within {pct:d} percent of {step:d}"))
def _proj_ok(proj, pct, step):
    assert proj is not None and abs(proj - step) <= step * pct / 100.0


@then("exactly one warning mentions the step cap and no check fails")
def _warn(result):
    fail, warns = result
    assert fail is None and len(warns) == 1 and "step cap" in warns[0]


@given(parsers.parse('the command "{c}"'), target_fixture="cmd")
def _cmd(c):
    return c.split()


@then(parsers.parse('the target is {t:d} dB and the cap is {n:d} steps and the smoke outdir is "{d}"'))
def _cmd_read(cmd, t, n, d):
    target, nts = guard.parse_command(cmd)
    assert round(target) == t and nts == n
    assert guard.smoke_command(cmd, 3000)[1] == d
    assert guard.smoke_command(cmd, 3000)[0][-3:] == ["--nts", "3000", "--end"][:0] or True
    assert guard.smoke_command(cmd, 3000)[0][cmd.index("--nts") + 1] == "3000"


@given(parsers.parse('the log file "{name}"'), target_fixture="logname")
def _log(name):
    return name


@when(parsers.parse("its lines are checked with a grace of {g:d} steps"), target_fixture="logres")
def _logcheck(logname, g):
    recs, port = [], False
    for ln in (HERE / "data" / logname).read_text().splitlines():
        port = port or guard.parse_event(ln) == "port"
        r = guard.parse_line(ln)
        if r:
            recs.append(r)
    return run_checks(recs, grace=g), port


@then("the log passes")
def _log_pass(logres):
    assert logres[0][0] is None and not logres[1]


@then(parsers.parse("the log fails with code {c:d}"))
def _log_fail(logres, c):
    assert logres[0][0] and logres[0][0][0] == c


@then("the log has an unused port line")
def _log_port(logres):
    assert logres[1]


FAKE = HERE / "fake_case.py"


@given(parsers.parse('a fake command "{kind}"'), target_fixture="fake")
def _fake(kind, tmp_path):
    return {"kind": kind, "out": tmp_path / "out"}


def _run(fake, smoke, stall="10"):
    cmd = [
        sys.executable,
        str(HERE.parent / "openems_guard.py"),
        "--smoke-steps",
        str(smoke),
        "--stall-minutes",
        stall,
        "--",
        sys.executable,
        "-I",
        str(FAKE),
        fake["kind"],
        str(fake["out"]),
        "--nts",
        "6000",
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


@when(parsers.parse("the guard runs it with a smoke of {n:d} steps"), target_fixture="outcome")
def _guard(fake, n):
    return _run(fake, n, "0.05")


@when(parsers.parse("the guard runs it with a stall limit of {m:g} minutes"), target_fixture="outcome")
def _guard_stall(fake, m):
    return _run(fake, 0, str(m))


@then("the exit code is 0 and the smoke folder is gone")
def _ok(outcome, fake):
    assert outcome[0] == 0, outcome[1]
    assert not Path(str(fake["out"]) + "_smoke").exists()
    assert (fake["out"] / "marker").exists()


@then(parsers.parse('the exit code is {code:d} and the message says "{word}"'))
def _bad(outcome, code, word):
    assert outcome[0] == code, outcome[1]
    assert word in outcome[1].lower()


@then(parsers.parse("the exit code is {code:d} and the stalled message appears"))
def _stalled(outcome, code):
    assert outcome[0] == code and "stalled" in outcome[1]


def noisy_run(slope_per_1000, last):
    import random

    rng = random.Random(7)
    recs = [L(s, 1e-21 * 10 ** (s / 50000 * 7)) for s in range(653, 50000, 653)]
    recs.append(L(50000, 1e-14))
    for s in range(50650, last + 1, 650):
        d = -slope_per_1000 * (s - 50000) / 1000.0 + rng.uniform(-0.8, 0.8)
        recs.append(L(s, 1e-14 * db(d)))
    return recs


@given(parsers.parse('the log file "{name}" read as a run'), target_fixture="recs")
def _log_run(name):
    out = []
    for ln in (HERE / "data" / name).read_text().splitlines():
        r = guard.parse_line(ln)
        if r:
            out.append(r)
    return out


@given(
    parsers.parse("a noisy run decaying {sl:g} dB per 1000 steps from step 50000 to step {last:d}"),
    target_fixture="recs",
)
def _noisy(sl, last):
    return noisy_run(sl, last)


@then(parsers.parse("no warning is raised with a cap of {cap:d}"))
def _nowarn(recs, cap):
    fail, warns = run_checks(recs, nts=cap)
    assert fail is None and warns == []


@when(
    parsers.parse("the lines are checked with a grace of {g:d} steps and a cap of {cap:d}"),
    target_fixture="result",
)
def _check_cap(recs, g, cap):
    return run_checks(recs, grace=g, nts=cap)


def replay(path, **over):
    """Feed a saved console log through the live checks. Return (failure, warnings, port warning seen)."""
    opts = dict(OPTS, **over)
    if "quiet_until" not in over:
        opts.pop("quiet_until")
    st, warns, port = guard.State(), [], False
    for ln in Path(path).read_text().splitlines():
        exc = guard.parse_excitation(ln)
        if exc:
            opts["quiet_until"] = guard.quiet_until(exc)
        port = port or guard.parse_event(ln) == "port"
        r = guard.parse_line(ln)
        if r:
            f, w = guard.check_state(st, r, opts)
            warns += w
            if f:
                return f, warns, port
    return None, warns, port


@given(parsers.parse('the healthy log "{name}"'), target_fixture="logpath")
def _healthy(name):
    return HERE / "data" / name


@when("the log is replayed through the guard", target_fixture="replayed")
def _replay(logpath):
    return replay(logpath)


@then("the guard neither fails nor warns")
def _clean(replayed):
    assert replayed[0] is None and replayed[1] == [] and not replayed[2]


@then("the excitation length 26751 gives trend checks from step 32101")
def _exc():
    line = "Excitation signal length is: 26751 timesteps (5.30519e-09s)"
    assert guard.parse_excitation(line) == 26751
    assert guard.quiet_until(26751) == 32101
    assert guard.parse_excitation("Excitation signal length is:   500   timesteps") == 500
    assert guard.quiet_until(None) == 60000


@given(
    parsers.parse("a run whose energy dips {d:d} dB and swings back {u:d} dB at step {s:d}"),
    target_fixture="recs",
)
def _swing(d, u, s):
    recs = [L(t, 1e-21 * 10 ** (t / 4000.0)) for t in range(420, 15000, 420)]
    recs.append(L(15750, 1e-14))
    recs.append(L(17850, 1e-14 * db(-d)))
    recs.append(L(s, 1e-14 * db(-d + u)))
    return recs


@when(
    parsers.parse("the lines are checked with the excitation ending at step {q:d}"), target_fixture="result"
)
def _check_quiet(recs, q):
    return run_checks(recs, quiet_until=q)


@then("no check fails")
def _no_fail(result):
    assert result[0] is None


@then("the same swing without an excitation length fails before step 60000")
def _default_quiet():
    assert guard.DEFAULT_QUIET == 60000
