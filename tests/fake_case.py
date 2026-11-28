"""Stand-in for openems_case.py: prints scripted openEMS console lines. usage: fake_case.py KIND OUTDIR"""

import argparse
import os
import time

ap = argparse.ArgumentParser()
ap.add_argument("kind")
ap.add_argument("outdir")
ap.add_argument("--nts", type=int, default=6000)
ap.add_argument("--end", type=float, default=5e-4)
a = ap.parse_args()
os.makedirs(a.outdir, exist_ok=True)
open(os.path.join(a.outdir, "marker"), "w").write("x")


def line(step, e):
    return "[@ 0h00m%02ds] Timestep: %12d || Speed: 1.0 MC/s ( 1.0 TS/s) || Energy: ~%s (-1.00dB)" % (
        step // 1000,
        step,
        e,
    )


def energy(step):
    return "%.2e" % (1e-21 * 10 ** (min(step, 48000) / 8000.0))


k = a.kind
if k == "port":
    print("Warning: Unused primitive (type: Box) detected in property: port_excite_1!", flush=True)
if k == "stall":
    print(line(653, "0.00e+00"), flush=True)
    time.sleep(60)
for step in range(653, a.nts + 1, 653):
    e = energy(step)
    if k in ("zero", "port"):
        e = "0.00e+00"
    if k == "nan" and step > 2500:
        e = "nan"
    print(line(step, e), flush=True)
