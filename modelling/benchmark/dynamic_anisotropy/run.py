"""Benchmark: stationary vs non-stationary (locally varying orientation) anisotropy in
gstlearn 1.11.1 on a synthetic folded tabular body with a known truth.

    python run.py --seed 1                    # every method, one child process each (peak RSS measured)
    python run.py --seed 1 --methods a0,b     # a subset
Cap it like the chat sandbox:
    systemd-run --user --wait --pipe -p MemoryMax=7G -p CPUQuota=200% venv/bin/python run.py --seed 1
"""
import argparse, json, multiprocessing, os, queue, resource, time
import numpy as np
import synth as s

HERE = os.path.dirname(os.path.abspath(__file__))
NEIGH = dict(nmaxi=24, radius=150.0, nmini=4)          # same isotropic ball search for every method
DX = (10.0, 10.0, 4.0)
NG = (40, 30, 26)
X0 = (5.0, 5.0, -s.AMP - s.THK / 2 + 2.0)
CUTOFFS = (0.8, 1.0, 1.3)
METHODS = ["a-30", "a-20", "a-10", "a0", "a10", "a20", "a30", "d", "b40", "b20", "b10", "e_plain", "e_axis", "c"]


def setup(seed):
    t = s.Truth(seed)
    h, x, y, z = s.drill(seed)
    r = np.random.default_rng(seed + 7)
    g = t.grade(x, y, z)
    g = g + r.normal(0, 0.05, len(g))                    # sampling noise (variance ~ nugget)
    gz, gy, gx = [a.ravel() for a in np.meshgrid(*[X0[i] + DX[i] * np.arange(NG[i]) for i in (2, 1, 0)], indexing='ij')]   # x fastest = gstlearn grid order
    inb = s.inbody(gx, gy, gz)
    # block truth: mean of 3x3x2 sub-points (block 10 x 10 x 4)
    off = [np.array([-1, 0, 1]) * DX[0] / 3, np.array([-1, 0, 1]) * DX[1] / 3, np.array([-.5, .5]) * DX[2] / 2]
    ox, oy, oz = [a.ravel() for a in np.meshgrid(*off, indexing='ij')]
    tr = np.zeros(inb.sum())
    bx, by, bz = gx[inb], gy[inb], gz[inb]
    for k in range(len(ox)): tr += t.grade(bx + ox[k], by + oy[k], bz + oz[k])
    tr /= len(ox)
    # oriented-core measurements: 80 composites, dip and dip-direction with 4 degree noise
    k = r.choice(len(x), 80, replace=False)
    th = np.radians(s.dip_deg(x[k])) + np.radians(r.normal(0, 4, 80))
    az = np.where(th >= 0, 0.0, 0.0)  # dip direction is +/-x in this cylindrical fold (strike along y)
    nrm = np.c_[-np.sin(th), np.radians(r.normal(0, 4, 80)), np.cos(th)]
    nrm /= np.linalg.norm(nrm, axis=1)[:, None]
    return dict(x=x, y=y, z=z, g=g, hole=h, gx=gx, gy=gy, gz=gz, inb=inb, truth=tr,
                mx=x[k], my=y[k], mz=z[k], mn=nrm)


def angles_from_normal(n):
    """gstlearn angles [a, b, c] (degrees) for a layer whose NORMAL is n (nz > 0), ranges
    [along, along, across]: major axis down-dip (a = azimuth of n's horizontal part, b = dip)."""
    n = n / np.linalg.norm(n, axis=1)[:, None]
    return np.degrees(np.arctan2(n[:, 1], n[:, 0])), np.degrees(np.arccos(np.clip(n[:, 2], -1, 1)))


def true_normals(x):
    th = np.arctan(s.slope(x)); return np.c_[-np.sin(th), 0 * th, np.cos(th)]


def child(method, seed, out):
    import gstlearn as gl
    gl.defineDefaultSpace(gl.ESpaceType.RN, 3)           # FIRST (3D trap)
    D = np.load(os.path.join(out, f"data_{seed}.npz"))
    db = gl.Db.create()
    for n in "xyzg": db[n] = D[n]
    db.setLocators(["x", "y", "z"], gl.ELoc.X); db.setLocator("g", gl.ELoc.Z)
    grid = gl.DbGrid.create(nx=list(NG), dx=list(DX), x0=list(X0))
    grid["sel"] = D["inb"].astype(float); grid.setLocator("sel", gl.ELoc.SEL)
    var = float(D["g"].var())
    PR = s.PRACT_K
    def model(b=0.0, cov=gl.ECov.EXPONENTIAL, **kw):
        m = gl.Model.createFromParam(cov, ranges=[s.R_ALONG, s.R_ALONG, s.R_ACROSS], sill=var * 0.95, angles=[0, b, 0], **kw)
        m.addCovFromParam(gl.ECov.NUGGET, sill=var * 0.05)
        m.setDriftIRF(0)                                  # ordinary kriging
        return m
    def neigh():
        return gl.NeighMoving.create(False, NEIGH["nmaxi"], NEIGH["radius"], NEIGH["nmini"], 1, 0, coeffs=[1, 1, 1], angles=[0, 0, 0])
    opt = gl.KrigOpt(); opt.setOptionCalcul(gl.EKrigOpt.BLOCK, [3, 3, 2])
    def lattice(sp, mode, nrm=None):
        """Orientation lattice Db covering the domain with columns a0,a1,a2 (degrees)."""
        nx = [int(np.ceil((s.LX + 2 * sp[0]) / sp[0])) + 1, int(np.ceil((s.LY + 2 * sp[1]) / sp[1])) + 1, int(np.ceil((2 * s.AMP + 2 * s.THK + 2 * sp[2]) / sp[2])) + 1]
        lat = gl.DbGrid.create(nx, list(sp), [-sp[0], -sp[1], -s.AMP - s.THK - sp[2]])
        npts = lat.getNSample()
        px, py, pz = lat["x1"], lat["x2"], lat["x3"]
        if mode == "true": n = true_normals(px)
        else: n = nrm(np.c_[px, py, pz])
        a, b = angles_from_normal(n)
        lat["a0"], lat["a1"], lat["a2"] = a, b, np.zeros(npts)
        return lat, npts
    def nostat_model(lat):
        m = model(0.0); cv = m.getCovAniso(0); cv.attachNoStatDb(lat)
        cv.makeAngleNoStatDb("a0", 0); cv.makeAngleNoStatDb("a1", 1)   # cova level, angle index 0 = a, 1 = b
        return m
    info = {}
    t0 = time.time()
    if method.startswith("a"):                      # stationary, one orientation: a<b> e.g. a0, a-20, a15
        b = float(method[1:])
        gl.kriging(db, grid, model(b), neigh(), flag_est=True, flag_std=False, krigopt=opt, namconv=gl.NamingConvention("R"))
    elif method in ("b20", "b40", "b10", "bp", "e_plain", "e_axis") or method.startswith("bp@"):   # bp@S = point support, lattice spacing S (z = 0.6 S)
        sp = {"b20": (20, 20, 12), "b40": (40, 40, 24), "b10": (10, 10, 6)}.get(method, (20, 20, 12))
        if method.startswith("bp@"): f = float(method[3:]); sp = (f, f, 0.6 * f)
        if method.startswith("e_"):
            from scipy.interpolate import RBFInterpolator
            P = np.c_[D["mx"], D["my"], D["mz"]]; N = D["mn"]
            rb = RBFInterpolator(P, N, kernel="linear", smoothing=1.0)
            def nrm(q):
                n = rb(q)
                if method == "e_axis": n[:, 1] = 0.0           # fold axis known (along y): normals lie in the x-z plane
                n[:, 2] = np.abs(n[:, 2]) + 1e-9
                return n
            lat, npts = lattice(sp, "interp", nrm)
        else: lat, npts = lattice(sp, "true")
        info["lattice_points"] = int(npts)
        m = nostat_model(lat)
        if method.startswith("bp"): opt = gl.KrigOpt()                # point support (default option)
        gl.kriging(db, grid, m, neigh(), flag_est=True, flag_std=False, krigopt=opt, namconv=gl.NamingConvention("R"))
    elif method == "d":
        # block-by-block rotation: bin the blocks by local dip (2.5 degree bins), one stationary kriging per bin
        gxx, gzz = D["gx"], D["gz"]; inb = D["inb"]
        dip = s.dip_deg(gxx)                              # the orientation field at each block (known)
        bins = np.round(dip / 2.5).astype(int)
        est = np.full(len(inb), np.nan); nb = 0
        for bb in np.unique(bins[inb]):
            sel = inb & (bins == bb)
            grid["sel"] = sel.astype(float)
            gl.kriging(db, grid, model(-bb * 2.5), neigh(), flag_est=True, flag_std=False, krigopt=opt, namconv=gl.NamingConvention("D"))
            est[sel] = grid.getColumn("D.g.estim")[sel]; grid.deleteColumns(["D*"]) if hasattr(grid, "deleteColumns") else None; nb += 1
        info["groups"] = nb
        np.save(os.path.join(out, f"est_{method}_{seed}.npy"), est[inb])
        return dict(time=time.time() - t0, peak_mb=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, **info)
    elif method == "c":
        # SPDE: Matern nu = 0.5 (= exponential in 3D); ECov.EXPONENTIAL fails silently here
        lat, npts = lattice((20, 20, 12), "true"); info["lattice_points"] = int(npts)
        m = gl.Model.createFromParam(gl.ECov.MATERN, ranges=[s.R_ALONG, s.R_ALONG, s.R_ACROSS], sill=var * 0.95, param=0.5)
        m.addCovFromParam(gl.ECov.NUGGET, sill=var * 0.05)
        cv = m.getCovAniso(0); cv.attachNoStatDb(lat); cv.makeAngleNoStatDb("a0", 0); cv.makeAngleNoStatDb("a1", 1)
        err = gl.krigingSPDE(db, grid, m, namconv=gl.NamingConvention("R")); info["err"] = int(err)
    names = [n for n in grid.getAllNames() if n.startswith("R") and n.endswith("estim")]
    info["columns"] = names
    est = grid.getColumn(names[-1]); np.save(os.path.join(out, f"est_{method}_{seed}.npy"), est[D["inb"]])
    return dict(time=time.time() - t0, peak_mb=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, **info)


def _run_child(method, seed, out, q):
    """One method in its OWN process (a spawned interpreter, started by function, never by a
    built command line): its peak memory is its own and a crash costs only its row."""
    try:
        q.put({"ok": child(method, seed, out)})
    except Exception:  # noqa: BLE001 - any failure is this method's FAILED row, reported, never hidden
        import traceback
        q.put({"failed": traceback.format_exc()[-400:]})


def score(est, D, hinge, limb):
    tr = D["truth"]; ok = np.isfinite(est)
    out = {"n_missing": int((~ok).sum())}
    def st(m, tag):
        e = est[m & ok] - tr[m & ok]
        out[tag] = dict(ME=float(e.mean()), RMSE=float(np.sqrt((e ** 2).mean())), r=float(np.corrcoef(est[m & ok], tr[m & ok])[0, 1]))
    allm = np.ones(len(tr), bool); st(allm, "all"); st(hinge, "hinge"); st(limb, "limb")
    gt = {}
    for c in CUTOFFS:
        ton_t = (tr >= c).mean(); mg_t = tr[tr >= c].mean()
        e2 = np.nan_to_num(est, nan=0.0); ton = (e2 >= c).mean(); mg = e2[e2 >= c].mean() if (e2 >= c).any() else float("nan")
        gt[str(c)] = dict(ton_truth=float(ton_t), ton_est=float(ton), grade_truth=float(mg_t), grade_est=float(mg))
    out["gt"] = gt; return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--methods", default=",".join(METHODS)); ap.add_argument("--out", default=os.path.join(HERE, "out"))
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True)
    ctx = multiprocessing.get_context("spawn")
    D = setup(a.seed); np.savez(os.path.join(a.out, f"data_{a.seed}.npz"), **D)
    inb = D["inb"]; dip = np.abs(s.dip_deg(D["gx"][inb]))
    hinge, limb = dip < 10, dip >= 30
    print(f"seed {a.seed}: {len(np.unique(D['hole']))} holes, {len(D['x'])} composites, {inb.sum()} blocks ({hinge.sum()} hinge <10deg, {limb.sum()} limb >=30deg); truth mean {D['truth'].mean():.3f} sd {D['truth'].std():.3f}")
    res = {}
    for m in a.methods.split(","):
        t0 = time.time()
        q = ctx.Queue()
        p = ctx.Process(target=_run_child, args=(m, a.seed, a.out, q)); p.start()
        try: got = q.get(timeout=6 * 3600)              # read before join: a full pipe would block the child
        except queue.Empty: got = {"failed": "no answer"}
        p.join(); wall = time.time() - t0
        pf = os.path.join(a.out, f"est_{m}_{a.seed}.npy")
        if p.exitcode != 0 or "ok" not in got or not os.path.exists(pf):
            why = got.get("failed") or f"exit code {p.exitcode}"
            print(m, "FAILED", why); res[m] = {"failed": why}; continue
        est = np.load(pf); sc = score(est, D, hinge, limb)
        sc["info"] = got["ok"]
        sc["wall_s"] = wall
        sc["peak_rss_mb_running_max"] = sc["info"].get("peak_mb", float("nan"))
        res[m] = sc
        print(f"{m:8s} wall {wall:6.1f}s  all RMSE {sc['all']['RMSE']:.3f} r {sc['all']['r']:.3f} ME {sc['all']['ME']:+.3f} | hinge RMSE {sc['hinge']['RMSE']:.3f} | limb RMSE {sc['limb']['RMSE']:.3f} | peak {sc['peak_rss_mb_running_max']:.0f} MB, krige {sc['info'].get('time',0):.0f}s", flush=True)
    json.dump(res, open(os.path.join(a.out, f"results_{a.seed}.json"), "w"), indent=1)

if __name__ == "__main__": main()
