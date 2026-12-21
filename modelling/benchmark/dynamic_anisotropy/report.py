"""Rescore saved estimates: python report.py 1  -> table + grade-tonnage"""
import sys, glob, os, numpy as np, run, synth as s
seed = int(sys.argv[1]); out = "out"
D = np.load(f"{out}/data_{seed}.npz"); inb = D["inb"]; dip = np.abs(s.dip_deg(D["gx"][inb]))
hinge, limb = dip < 10, dip >= 30
rows = []
for f in sorted(glob.glob(f"{out}/est_*_{seed}.npy")):
    m = os.path.basename(f)[4:-len(f"_{seed}.npy")]
    rows.append((m, run.score(np.load(f), D, hinge, limb)))
order = ["a-30","a-20","a-10","a0","a10","a20","a30","d","b40","b20","b10","bp","e_plain","e_axis","c"]
rows.sort(key=lambda r: order.index(r[0]) if r[0] in order else 99)
print("method  RMSE  r  ME | hinge RMSE | limb RMSE | GT (tonnage frac est/truth ; grade est/truth) at cutoffs", run.CUTOFFS)
for m, r in rows:
    g = "  ".join(f"{r['gt'][str(c)]['ton_est']:.3f}/{r['gt'][str(c)]['ton_truth']:.3f} {r['gt'][str(c)]['grade_est']:.3f}/{r['gt'][str(c)]['grade_truth']:.3f}" for c in run.CUTOFFS)
    print(f"{m:8s} {r['all']['RMSE']:.3f} {r['all']['r']:.3f} {r['all']['ME']:+.3f} | {r['hinge']['RMSE']:.3f} | {r['limb']['RMSE']:.3f} | {g}")
