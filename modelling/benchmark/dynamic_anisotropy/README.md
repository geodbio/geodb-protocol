# Dynamic anisotropy benchmark (gstlearn 1.11.1, 2026-12-20)

Stationary versus locally varying orientation on a synthetic folded layer with a
known truth (`synth.py`; no geoDB data, no key). The results are in
`../../ENGINES.md`, "Folded bodies".

    python -m venv venv && venv/bin/pip install gstlearn==1.11.1 numpy==2.5.5 scipy==1.18.1
    bash capped.sh --seed 1                      # every method, 2 vCPU / 7 GB like a chat sandbox (systemd-run)
    venv/bin/python run.py --seed 1 --methods a0,d,bp   # a subset, uncapped
    venv/bin/python report.py 1                  # rescore saved estimates, with grade-tonnage

Methods: `a<tilt>` stationary at one tilt; `d` block-by-block rotation; `b10` /
`b20` / `b40` NoStat angles at block support on a 10 / 20 / 40 m lattice; `bp` /
`bp@<spacing>` the same at point support; `e_plain` / `e_axis` NoStat from 80
noisy dips (with the fold axis imposed); `c` SPDE.
