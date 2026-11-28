# openEMS-check

Tools around openEMS runs: the case builder (`openems_check/case.py`, shim `openems_case.py`) and an
early-warning guard (`openems_check/guard.py`, shim `openems_guard.py`). Standard library only for the guard
(Python 3.9+, macOS and Windows); the case builder needs numpy and the openEMS Python bindings (CSXCAD, openEMS).
openEMS is GPL and is only run as a black box.

## Why

On 2026-11-27 a Windows openEMS run went 2 h 40 min with the port never excited: `thin()` had dropped the
port's mesh line, every console energy line was exactly 0, and the log said `Unused primitive (type: Box)
detected in property: port_excite_1`. Nobody read the log. The guard stops such a run in its first minutes.

## Input

The case builder reads a board snapshot (JSON) from the kicad-em-fdtd project (its `docs/snapshot.md`): outline,
stackup, copper polygons, vias, ports (metres). A tiny example is `tests/data/tiny_snapshot.json`. Nothing is
imported from that project.

    python -I openems_case.py SNAPSHOT.json OUTDIR [--cell 0.2] [--zstep 0.16] [--nts N] [--end 5e-4] [--threads 6]

## Guard

    python openems_guard.py [--smoke-steps 3000] [--max-minutes N] [--grace-steps 2000]
                            [--stall-minutes 10] [--rise-steps 150000] -- COMMAND...

Under the farm lock:

    emfdtd-farm lock cpu:MACHINE --max-minutes N -- python openems_guard.py -- python -I openems_case.py SNAP OUT ...

1. Smoke: COMMAND with `--nts 3000` and the outdir `OUT_smoke` (deleted afterwards). Real runs print energy 0 at
   step 653 and about 1e-21 at step 3265, so 400 steps cannot show a nonzero energy; 3000 is the shortest that
   can with the first checks at 2000.
2. Watch: the real run, output passed through, every `Timestep` line checked.

Exit codes: 0 command finished; 3 model cannot work (unused `port_*` primitive warning, NaN/inf, energy 0 past
2000 steps, or energy more than 6 dB above its minimum after it fell 10 dB from the peak); 4 no Timestep line
for 10 minutes; 5 energy flat (10 identical lines past the grace) or no peak 150000 steps in. A failed check
kills the whole process tree. A warning (never a kill) is printed once when the projected -33 dB step (or the
`--end` value in COMMAND) lies beyond 1.5 x `--nts` (default 600000) or the projected time exceeds `--max-minutes`, on 3 successive lines.
The projection is a linear fit of dB against step over the last max(20000 steps, 25 % of the steps so far),
after the peak only (the ring-down oscillates; a 2000-step window gave 3.4M steps on a run that ends near 310000).
The warning prints the fit and its window.

## Where the thresholds come from

They are not universal. They were first fitted to one log (a 21 M cell run, c05, whose excitation had ended
long before the checks started) and corrected after a live false kill on 2026-11-27: a 1 M cell run (`tests/data/z08_windows.log`) swings its sampled
energy by 15 to 20 dB between lines while the source is on (26751 steps, printed by openEMS), and still finished
normally. So the trend checks wait for 1.2 x the printed excitation length (60000 steps if absent), and
instability means energy above the highest value seen, not a rise above a minimum. Every healthy log we have is
replayed in the tests and must not alarm; add a new healthy log to `tests/data` and the test table whenever a
run shows a false alarm.

## Tests

    python -m pytest          # pytest, pytest-bdd; ruff format . && ruff check .

`tests/data` holds small logs written from the console format. The setup-only mesh scenario skips unless a Python
with CSXCAD and openEMS is found (`OPENEMS_PYTHON`, or the current interpreter).

## License

MIT, see `LICENSE`. openEMS itself is GPL: this repository only runs it as a separate program and reads its console
output; it contains no openEMS code.
