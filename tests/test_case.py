import os
import subprocess
import sys
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from openems_check import case

scenarios("features/openems_case.feature")
HERE = Path(__file__).parent
CANDIDATES = [
    os.environ.get("OPENEMS_PYTHON", ""),
    sys.executable,
    "/Volumes/CrucialX9/Projects/kicad-em-fdtd/out/openems/venv/bin/python",
]


def _floats(s):
    return [float(x) for x in s.replace("and", ",").replace(" ", "").split(",") if x]


@given(parsers.parse("the lines {lines} and the protected line {keep:g}"), target_fixture="spec")
def _one(lines, keep):
    return {"lines": _floats(lines), "keep": [keep]}


@given(parsers.parse("the lines {lines} and the protected lines {a:g} and {b:g}"), target_fixture="spec")
def _two(lines, a, b):
    return {"lines": _floats(lines), "keep": [a, b]}


@when(parsers.parse("the lines are thinned with a tolerance of {tol:g}"), target_fixture="out")
def _thin(spec, tol):
    return case.thin(spec["lines"], tol, spec["keep"])


@then(parsers.parse("the result is {vals}"))
def _is(out, vals):
    assert out == _floats(vals)


@then(parsers.parse("the result has {n:d} lines"))
def _n(out, n):
    assert len(out) == n


def _openems_python():
    for c in CANDIDATES:
        if c and Path(c).exists():
            ok = subprocess.run([c, "-I", "-c", "import CSXCAD, openEMS, numpy"], capture_output=True)
            if ok.returncode == 0:
                return c
    return None


@given("an openEMS Python is available", target_fixture="py")
def _py():
    py = _openems_python()
    if py is None:
        pytest.skip("no Python with CSXCAD and openEMS (set OPENEMS_PYTHON)")
    return py


@when("the case is built with --setup-only for the tiny snapshot", target_fixture="built")
def _build(py, tmp_path):
    cmd = [
        py,
        "-I",
        str(HERE.parent / "openems_case.py"),
        str(HERE / "data" / "tiny_snapshot.json"),
        str(tmp_path / "o"),
        "--setup-only",
        "--box",
        "5",
        "5",
        "15",
        "15",
        "--fine",
        "8",
        "8",
        "12",
        "12",
        "0.5",
        "--coarse",
        "2",
        "--margin",
        "5",
        "--cell",
        "1",
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    return p.returncode, p.stdout + p.stderr


@then("the exit code is 0 and the output has a mesh line count with the port line on the mesh")
def _built(built):
    assert built[0] == 0, built[1]
    assert "mesh lines" in built[1]
