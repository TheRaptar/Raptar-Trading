"""
Execution maths: market-impact model and TWAP / VWAP slicing.

Square-root impact law: moving a fraction `part` of a day's volume costs about  coeff * sigma_daily * sqrt(part).
Slicing: with per-bin impact  eta*sigma*sqrt(q_t / V_t)  the total cost is  sum q_t^1.5 * V_t^-0.5 .
Minimising that subject to  sum q_t = Q  gives  q_t proportional to V_t  (Lagrange condition 1.5*q^0.5*V^-0.5 = lambda),
i.e. VWAP-style participation is the cost-optimal schedule when volatility is constant. TWAP is only optimal if volume is flat.
"""
import numpy as np


def _count(x):
    if isinstance(x, bool) or not isinstance(x, (int, np.integer)) or not 0 < x <= 2**53:
        raise ValueError("expected positive whole shares or bin count")
    return int(x)


def _weights(profile):
    w = np.asarray(profile)
    if (w.dtype.kind not in "fiu" or w.ndim != 1 or not np.isfinite(w).all()
            or (w < 0).any() or not 0 < w.sum(dtype=float) < np.inf):
        raise ValueError("invalid volume profile")
    return w / w.sum(dtype=float)


def _parameters(adv, sigma, coeff, spread):
    if (any(isinstance(x, bool) or not isinstance(x, (int, float, np.integer, np.floating))
            or not np.isfinite(x) or x < 0 for x in (adv, sigma, coeff, spread)) or adv == 0):
        raise ValueError("invalid liquidity, volatility or impact assumptions")


def impact_bps(order_value, adv_value, sigma_daily, coeff=0.8, half_spread_bps=3.0) -> float:
    """Expected one-way cost in basis points: half the spread plus square-root market impact."""
    _parameters(adv_value, sigma_daily, coeff, half_spread_bps)
    if isinstance(order_value, bool) or not np.isfinite(order_value) or order_value <= 0:
        raise ValueError("invalid order value")
    cost = half_spread_bps + coeff * sigma_daily * np.sqrt(order_value / adv_value) * 1e4
    if not np.isfinite(cost):
        raise ValueError("non-finite cost")
    return float(cost)


def intraday_profile(n_bins: int = 75) -> np.ndarray:
    """Typical U-shaped intraday volume curve (busy open and close). 75 five-minute bins = 9:15-15:30 NSE."""
    x = np.linspace(-1, 1, _count(n_bins))
    w = 1 + 2.2 * x ** 2
    return w / w.sum()


def twap_schedule(total_shares: int, n_bins: int = 75) -> np.ndarray:
    base, rem = divmod(_count(total_shares), _count(n_bins))
    return np.array([base + (1 if i < rem else 0) for i in range(n_bins)])


def vwap_schedule(total_shares: int, profile=None) -> np.ndarray:
    w = intraday_profile() if profile is None else _weights(profile)
    raw = _count(total_shares) * w
    out = np.floor(raw).astype(int)
    short = int(total_shares - out.sum())
    for k in np.argsort(-(raw - out))[:short]:
        out[k] += 1
    if out.sum() != total_shares or (out[w == 0] > 0).any():
        raise ValueError("invalid allocation")
    return out


def front_loaded_schedule(total_shares: int, bins_used: int = 3, n_bins: int = 75) -> np.ndarray:
    """The naive way: dump everything in the first few bins (e.g. the first 15 minutes)."""
    if _count(bins_used) > _count(n_bins):
        raise ValueError("too many active bins")
    out = np.zeros(n_bins, dtype=int)
    out[:bins_used] = twap_schedule(total_shares, bins_used)
    return out


def schedule_cost_bps(schedule, adv_shares: float, sigma_daily: float, profile=None, coeff=0.8, half_spread_bps=3.0) -> float:
    """Average per-share cost (bps) of a schedule: spread + sum_t q_t * coeff*sigma*sqrt(q_t/V_t) / sum q."""
    _parameters(adv_shares, sigma_daily, coeff, half_spread_bps)
    q = np.asarray(schedule)
    if (q.dtype.kind not in "fiu" or q.ndim != 1 or not np.isfinite(q).all()
            or (q < 0).any() or (np.floor(q) != q).any() or not 0 < q.sum(dtype=float) <= 2**53):
        raise ValueError("invalid share schedule")
    q = q.astype(float)
    w = intraday_profile(len(q)) if profile is None else _weights(profile)
    v = adv_shares * w
    if q.shape != v.shape or ((q > 0) & (v <= 0)).any():
        raise ValueError("missing volume for a scheduled fill")
    part = np.divide(q, v, out=np.zeros_like(q), where=v > 0)
    cost = half_spread_bps + float((q * coeff * sigma_daily * np.sqrt(part)).sum() / q.sum() * 1e4)
    if not np.isfinite(cost):
        raise ValueError("non-finite cost")
    return cost
