"""Synthetic folded tabular body with a known truth (no customer data)."""
import numpy as np

LAM, AMP, THK = 300.0, 40.0, 24.0       # fold wavelength, amplitude, layer thickness (m)
LX, LY = 400.0, 300.0
PRACT_K = 2.995732                       # exponential practical-range factor (GSTLEARN.md)
R_ALONG, R_ACROSS = 180.0, 24.0           # PRACTICAL ranges: along layer / across layer


def surf(x):  return AMP * np.cos(2 * np.pi * x / LAM)
def slope(x): return -AMP * 2 * np.pi / LAM * np.sin(2 * np.pi * x / LAM)
def arclen(x):
    xs = np.linspace(-10, LX + 10, 8001); ds = np.sqrt(1 + slope(xs) ** 2)
    c = np.concatenate([[0], np.cumsum((ds[1:] + ds[:-1]) / 2 * np.diff(xs))])
    return np.interp(x, xs, c)
def inbody(x, y, z): return (np.abs(z - surf(x)) <= THK / 2) & (x >= 0) & (x <= LX) & (y >= 0) & (y <= LY)
def dip_deg(x): return np.degrees(np.arctan(slope(x)))   # + = layer rises toward +x


class Truth:
    """Gaussian field with an exponential covariance in UNFOLDED coordinates
    (arclength along the fold, y, height above the layer centre), by random
    Fourier features; grade = lognormal transform."""
    def __init__(self, seed, nfeat=4000, sd=0.45):
        r = np.random.default_rng(seed)
        a = np.array([R_ALONG, R_ALONG, R_ACROSS]) / PRACT_K
        z = r.standard_normal((nfeat, 3)); g = np.abs(r.standard_normal((nfeat, 1)))
        self.w = z / g / a                      # multivariate Cauchy = exponential covariance
        self.ph = r.uniform(0, 2 * np.pi, nfeat); self.n = nfeat; self.sd = sd
    def z(self, x, y, zz):
        u = np.c_[arclen(x), y, zz - surf(x)]
        return np.sqrt(2.0 / self.n) * np.cos(u @ self.w.T + self.ph).sum(1)
    def grade(self, x, y, zz): return np.exp(self.sd * self.z(x, y, zz) - self.sd ** 2 / 2) * 1.0


def drill(seed, spacing=40.0, step=2.0):
    """Vertical holes on a jittered grid, 2 m composites through the layer."""
    r = np.random.default_rng(seed + 1000)
    gx, gy = np.meshgrid(np.arange(20, LX, spacing), np.arange(20, LY, spacing))
    hx = gx.ravel() + r.uniform(-8, 8, gx.size); hy = gy.ravel() + r.uniform(-8, 8, gx.size)
    rows = []
    for h, (x, y) in enumerate(zip(hx, hy)):
        top, bot = surf(x) + THK / 2, surf(x) - THK / 2
        zc = np.arange(top - step / 2, bot, -step)
        rows += [(h, x, y, z) for z in zc if z > bot]
    a = np.array(rows); return a[:, 0].astype(int), a[:, 1], a[:, 2], a[:, 3]


def blocks(dx=10.0, dy=10.0, dz=4.0):
    xs = np.arange(dx / 2, LX, dx); ys = np.arange(dy / 2, LY, dy)
    zs = np.arange(-AMP - THK / 2 + dz / 2, AMP + THK / 2, dz)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing='ij')
    X, Y, Z = X.ravel(), Y.ravel(), Z.ravel()
    k = inbody(X, Y, Z); return X[k], Y[k], Z[k]
