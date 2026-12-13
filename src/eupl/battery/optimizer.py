"""Daily battery schedule: maximise arbitrage profit for given prices (formulation in concepts.md).

A small mixed-integer linear program per day, solved with scipy's ``milp`` (HiGHS solver).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp


@dataclass(frozen=True)
class Battery:
    """Battery parameters (Phase 1 set-up in docs/project_brief.md).

    Attributes
    ----------
    power_mw : float
        Maximum charge and discharge power.
    energy_mwh : float
        Storage capacity; also the most energy that may be charged per day (one full cycle).
    round_trip : float
        Round-trip efficiency, split evenly: each direction loses sqrt(round_trip).
    """

    power_mw: float = 1.0
    energy_mwh: float = 2.0
    round_trip: float = 0.9

    @property
    def eta(self) -> float:
        """One-way efficiency (charging and discharging each)."""
        return float(np.sqrt(self.round_trip))


def schedule(prices, battery: Battery = Battery(), step_h: float = 1.0,
             cost_per_mwh: float = 0.0) -> dict:  # fmt: skip
    """Return the profit-maximising schedule for one day of ``prices`` (EUR/MWh).

    Variables per step t: charge power c_t, discharge power d_t (MW, grid side), state of
    charge s_t (MWh, after step t), and a binary u_t (1 = may charge, 0 = may discharge), so
    the battery never charges and discharges in the same step. Without it, a plain LP would
    "burn" energy through the losses at negative prices, which a real battery cannot do.

    Maximise  sum_t p_t (d_t - c_t) dt - cost * sum_t d_t dt
    subject to s_t = s_{t-1} + eta c_t dt - d_t dt / eta,  s_0 = 0,  s_T = 0,
               0 <= s_t <= E,  c_t <= P u_t,  d_t <= P (1 - u_t),
               sum_t eta c_t dt <= E   (at most one full cycle per day).

    Returns a dict with ``charge``, ``discharge``, ``soc`` (arrays, MW and MWh) and
    ``profit`` (EUR, at the given prices and cost).
    """
    p = np.asarray(prices, dtype=float)
    if np.isnan(p).any():
        raise ValueError("prices contain NaN")
    n, P, E, eta, dt = len(p), battery.power_mw, battery.energy_mwh, battery.eta, step_h
    # Variable vector x = [c_0..c_{n-1}, d_0..d_{n-1}, s_0..s_{n-1}, u_0..u_{n-1}]
    ic, id_, is_, iu = 0, n, 2 * n, 3 * n
    nv = 4 * n
    obj = np.zeros(nv)  # milp minimises, so use the negative profit
    obj[ic : ic + n] = p * dt
    obj[id_ : id_ + n] = -(p - cost_per_mwh) * dt

    rows, lo, hi = [], [], []
    for t in range(n):  # energy balance: s_t - s_{t-1} - eta c_t dt + d_t dt / eta = 0
        r = np.zeros(nv)
        r[is_ + t], r[ic + t], r[id_ + t] = 1.0, -eta * dt, dt / eta
        if t > 0:
            r[is_ + t - 1] = -1.0
        rows.append(r)
        lo.append(0.0)
        hi.append(0.0)  # noqa: E702
        r = np.zeros(nv)  # c_t - P u_t <= 0
        r[ic + t], r[iu + t] = 1.0, -P
        rows.append(r)
        lo.append(-np.inf)
        hi.append(0.0)  # noqa: E702
        r = np.zeros(nv)  # d_t + P u_t <= P
        r[id_ + t], r[iu + t] = 1.0, P
        rows.append(r)
        lo.append(-np.inf)
        hi.append(P)  # noqa: E702
    r = np.zeros(nv)  # one cycle: energy put into storage <= E
    r[ic : ic + n] = eta * dt
    rows.append(r)
    lo.append(-np.inf)
    hi.append(E)  # noqa: E702

    lower = np.zeros(nv)
    upper = np.concatenate([np.full(n, P), np.full(n, P), np.full(n, E), np.ones(n)])
    upper[is_ + n - 1] = 0.0  # empty at the end of the day
    integrality = np.concatenate([np.zeros(3 * n), np.ones(n)])
    res = milp(obj, constraints=LinearConstraint(np.array(rows), lo, hi),
               bounds=Bounds(lower, upper), integrality=integrality)  # fmt: skip
    if not res.success:
        raise RuntimeError(f"battery optimisation failed: {res.message}")
    x = res.x
    c, d = x[ic : ic + n], x[id_ : id_ + n]
    c[c < 1e-9], d[d < 1e-9] = 0.0, 0.0  # remove solver noise
    return {"charge": c, "discharge": d, "soc": x[is_:is_ + n],
            "profit": float(-res.fun)}  # fmt: skip


def value(prices, charge, discharge, step_h: float = 1.0, cost_per_mwh: float = 0.0) -> float:
    """Profit (EUR) of a given schedule at ``prices``: what the schedule really earns."""
    p, c, d = (np.asarray(a, dtype=float) for a in (prices, charge, discharge))
    return float(np.sum(p * (d - c) * step_h) - cost_per_mwh * np.sum(d * step_h))
