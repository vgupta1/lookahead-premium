#!/usr/bin/env python3
"""The Look-Ahead Premium on PyEPO's knapsack and TSP benchmarks.

Computes the premium directly from PyEPO's generative models, at the settings of
the PyEPO paper's own experiments.  No model of any kind is fitted: the premium is
a property of the data-generating process, not of the policy.

USAGE
    python3 pyepo_premium.py --reps 200 --test 2000     # the real run (resumable)
    python3 pyepo_premium.py --from-cache               # rebuild the table only
    python3 pyepo_premium.py --selftest                 # recompute cached cells

Needs gurobipy (any recent version; the published run's version is in the meta
file).  Gurobi's free pip license covers these problem sizes.

SETTINGS, from Tang & Khalil, "PyEPO" (arXiv:2206.14234v3, Sec. 6 and Table 4):
    knapsack  2 resources, 32 items, capacity 20 per resource, p = 5 features
    TSP       20 nodes, p = 10 features
    both      deg in {1, 2, 4, 6}, noise half-width 0.5
Shortest path is not run here.  PyEPO's shortest-path generator is Elmachtoub &
Grigas's divided by 3.5^deg, and eta is scale-invariant, so its premium at PyEPO's
settings (5x5 grid, p = 5, noise 0.5) is the one shortest_path_autopsy.py computes.

GENERATORS.  copied from PyEPO 1.3.7 (pyepo/data/knapsack.py, pyepo/data/tsp.py),
draw for draw, rather than imported: installing PyEPO pulls in PyTorch, which
nothing else here needs.  The one change is that each also returns the noise-free
values the conditional mean is built from.  tests/test_reproduction.py checks the
copies against PyEPO bit for bit whenever PyEPO is installed.  Where the PyEPO
paper and its code disagree (the paper says knapsack weights have one decimal
place; the code draws two), we follow the code, since the code is what their
experiments ran.

    knapsack  v   = 5 ((B x)/sqrt(p) + 3)^deg + 1) / 3.5^deg,   B ~ Bern(0.5)^{m x p}
              c   = ceil(v * eps),   eps ~ U[1 - w, 1 + w]  iid
    TSP       c   = round(dist + g(x) * eps, 4),
              g   = ((B x)/sqrt(p) + 3)^deg / 3^(deg - 1),  B ~ Bern(0.5) * U[-2, 2]
              dist: Euclidean distances between fixed random node coordinates

THE CONDITIONAL MEAN f*(x) = E[c | x].
  TSP: dist + g(x).  We ignore PyEPO's rounding to four decimals and its float32
  storage, which move each cost by at most about 5e-5.
  Knapsack: NOT ceil(v).  The ceiling is applied after the noise and is not
  linear, so E[ceil(v eps)] != ceil(v), and the zero-noise draw is not the
  conditional mean.  v eps is uniform on [a, b] = [v(1-w), v(1+w)], and for
  U ~ U[a, b], 0 <= a < b,
        E[ceil U] = (G(b) - G(a)) / (b - a),   G(t) = n(n+1)/2 + (n+1)(t - n),  n = floor t,
  where G(t) is the integral of ceil from 0 to t.

ESTIMATORS, per cell, on n test points (minimization throughout: knapsack's
maximization is negated, so its V is negative):
    WS       = mean_i V(y_i)                 the look-ahead oracle
    V_fstar  = mean_i V(f*(x_i))             the OPTIMAL VALUE of the f* problem
    LAP      = V_fstar - WS,      eta = LAP / |WS|
    RP       = V(mean_i y_i)                 the best decision that ignores x
    VoC      = RP - V_fstar                  what the covariates are worth
    neg_cov_bound = <ybar, zbar> - WS,  zbar = mean_i z*(y_i)  (an upper bound on LAP)
Each row is one instance (one draw of B and, for knapsack, the weights; for TSP,
the coordinates), so LAP and eta in a row estimate that instance's premium.
LAP_se and eta_se are their Monte Carlo standard errors over the n test points:
with d_i = V(f*(x_i)) - V(y_i) and w_i = |V(y_i)|,
    LAP_se = sd(d) / sqrt(n),    eta_se = sd(d - eta w) / (sqrt(n) |WS|)   (delta method).
V_fstar is the optimal value, not <y_i, z_i> evaluated at a solution z_i of the f*
problem.  The two agree in expectation only if z_i depends on x_i alone.  When the
f* problem has several optimal solutions, a solver warm-started from the WS solve
picks the one nearest z*(y_i), which leaks the realization and biases LAP down.
The optimal value is the same whichever solution the solver returns.  All MIPs
are solved to proven optimality (MIPGap = 0).

SEEDS.  Replication r of every cell calls the generator with seed BASE_SEED + r,
so the instance (B, the knapsack weights, the TSP coordinates) and the draws are
shared across degrees within a replication -- common random numbers, as in PyEPO's
own interface.  A cell's value does not depend on how many workers ran or in what
order, and any single cell can be recomputed on its own.  PyEPO redraws the
instance in every trial, so eta varies across replications; the table reports its
mean and standard error over replications.  That variation across instances is
much larger than the Monte Carlo error within one (for knapsack at deg 1, a
standard deviation of about 3.5 points), so the default run spends its budget on
replications (200) rather than on test points (2,000).

Ported from Shammas Ahmed's LAP_benchmarks (2026-08-31), with three changes:
PyEPO's paper settings in place of a wider sweep, the optimal-value estimator for
V_fstar, and MIPGap = 0.
"""

import argparse
import csv
import itertools
import json
import os
import platform
import sys
import time
from multiprocessing import Pool

import numpy as np
import pandas as pd
from scipy.spatial import distance

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("LAP_ROOT", os.path.join(HERE, ".."))
DATA = os.path.join(ROOT, "data")
OUTDIR = os.environ.get("LAP_OUT", os.path.join(ROOT, "outputs"))
CACHE = os.path.join(DATA, "cache", "pyepo_premium.csv")
META = os.path.join(DATA, "cache", "pyepo_premium_meta.json")
OUT = os.path.join(OUTDIR, "tab_pyepo.tex")

PYEPO_VERSION = "1.3.7"          # the version the generators were copied from
BASE_SEED = 20261208
PROBLEMS = ["knapsack", "tsp"]
DEGREES = [1, 2, 4, 6]
NOISE = 0.5
KNAPSACK = dict(num_items=32, dim=2, capacity=20.0, num_features=5)
TSP = dict(num_nodes=20, num_features=10)
CACHE_COLS = ["problem", "deg", "noise_width", "rep", "seed", "n_test", "WS",
              "V_fstar", "LAP", "LAP_se", "eta", "eta_se", "RP", "VoC",
              "neg_cov_bound", "seconds"]


# ---------------------------------------------------------------- generators
# Copied from PyEPO 1.3.7.  Keep every random draw, in order, exactly as there.

def knapsack_genData(num_data, num_features, num_items, dim=1, deg=1,
                     noise_width=0, seed=135):
    """pyepo.data.knapsack.genData, also returning v, the value before noise and ceiling.

    Returns weights (dim, m), x (n, p), c (n, m) float32 as PyEPO does, and v (n, m).
    """
    if not isinstance(deg, int):
        raise ValueError(f"deg = {deg} should be int.")
    if deg <= 0:
        raise ValueError(f"deg = {deg} should be positive.")
    rnd = np.random.RandomState(seed)
    n, p, d, m = num_data, num_features, dim, num_items
    weights = rnd.choice(range(300, 800), size=(d, m)) / 100
    B = rnd.binomial(1, 0.5, (m, p))
    x = rnd.normal(0, 1, (n, p))
    c = (x @ B.T / np.sqrt(p) + 3) ** deg + 1
    c *= 5
    c /= 3.5**deg
    v = c.copy()                                          # added: before noise and ceiling
    epsilon = rnd.uniform(1 - noise_width, 1 + noise_width, (n, m))
    c *= epsilon
    c = np.ceil(c).astype(np.float32)
    return weights, x, c, v


def tsp_genData(num_data, num_features, num_nodes, deg=1, noise_width=0, seed=135):
    """pyepo.data.tsp.genData, also returning the conditional mean dist + g(x).

    Returns x (n, p), c (n, E) float32 as PyEPO does, and the mean (n, E) float64.
    Edges are in scipy's pdist order: (0,1), (0,2), ..., (1,2), ...
    """
    if not isinstance(deg, int):
        raise ValueError(f"deg = {deg} should be int.")
    if deg <= 0:
        raise ValueError(f"deg = {deg} should be positive.")
    rnd = np.random.RandomState(seed)
    n, p, m = num_data, num_features, num_nodes
    coords = np.concatenate((rnd.uniform(-2, 2, (m // 2, 2)),
                             rnd.normal(0, 1, (m - m // 2, 2))))
    dist_upper = distance.pdist(coords, "euclidean")
    B = (rnd.binomial(1, 0.5, (m * (m - 1) // 2, p))
         * rnd.uniform(-2, 2, (m * (m - 1) // 2, p)))
    x = rnd.normal(0, 1, (n, p))
    feature_cost = ((x @ B.T / np.sqrt(p) + 3) ** deg) / 3 ** (deg - 1)
    mean = dist_upper + feature_cost                      # added: E[c | x], before rounding
    noise = rnd.uniform(1 - noise_width, 1 + noise_width, (n, m * (m - 1) // 2))
    c = dist_upper + feature_cost * noise
    c = np.around(c, decimals=4).astype(np.float32)
    return x, c, mean


def expected_ceiling_uniform(a, b):
    """E[ceil U] for U ~ U[a, b], elementwise, 0 <= a <= b; ceil(a) where a == b."""
    def G(t):                                             # integral of ceil over [0, t]
        n = np.floor(t)
        return n * (n + 1) / 2 + (n + 1) * (t - n)
    wide = b > a
    return np.where(wide, (G(b) - G(a)) / np.where(wide, b - a, 1.0), np.ceil(a))


def instance(problem, deg, noise_width, seed, n_test):
    """(y, fstar, solver) for one cell; y and fstar are (n, d), in minimization form."""
    if problem == "knapsack":
        k = KNAPSACK
        weights, _, c, v = knapsack_genData(n_test, k["num_features"], k["num_items"],
                                            k["dim"], deg, noise_width, seed)
        fstar = expected_ceiling_uniform(v * (1 - noise_width), v * (1 + noise_width))
        return -c.astype(np.float64), -fstar, Knapsack(weights, k["capacity"])
    if problem == "tsp":
        t = TSP
        _, c, mean = tsp_genData(n_test, t["num_features"], t["num_nodes"],
                                 deg, noise_width, seed)
        return c.astype(np.float64), mean, tsp_solver(t["num_nodes"])
    raise ValueError(problem)


# ---------------------------------------------------------------- solvers

_ENV = None


def gurobi_env():
    """One silent Gurobi environment per process."""
    global _ENV
    if _ENV is None:
        import gurobipy as gp
        _ENV = gp.Env(empty=True)
        _ENV.setParam("OutputFlag", 0)
        _ENV.start()
    return _ENV


def _optimize(model):
    import gurobipy as gp
    model.optimize()
    if model.Status != gp.GRB.OPTIMAL:
        raise RuntimeError(f"Gurobi status {model.Status}, not OPTIMAL")


class Knapsack:
    """min <c, z>  s.t.  W z <= capacity (each resource),  z binary.

    PyEPO maximizes value; here c is the negated value, so V is negative.
    """

    def __init__(self, weights, capacity):
        import gurobipy as gp
        self.m = gp.Model(env=gurobi_env())
        self.m.Params.MIPGap = 0.0
        self.m.Params.Threads = 1
        self.z = self.m.addMVar(weights.shape[1], vtype=gp.GRB.BINARY)
        self.m.addConstr(weights @ self.z <= capacity)
        self.m.ModelSense = gp.GRB.MINIMIZE

    def solve(self, c):
        self.z.Obj = c
        _optimize(self.m)
        return np.rint(self.z.X), self.m.ObjVal


class TSP_DFJ:
    """min <c, z> over Hamiltonian cycles; DFJ formulation, subtour cuts added lazily.

    The same formulation as PyEPO's tspDFJModel.  Cuts found in one solve are not
    kept for the next: a growing pool of dense cuts slows every later LP (by about
    14x over a 10,000-point cell) without changing any value.
    """

    def __init__(self, n):
        import gurobipy as gp
        self.n = n
        self.edges = list(itertools.combinations(range(n), 2))     # pdist order
        m = gp.Model(env=gurobi_env())
        m.Params.MIPGap = 0.0
        m.Params.Threads = 1
        m.Params.LazyConstraints = 1
        self.x = m.addVars(len(self.edges), vtype=gp.GRB.BINARY)
        for v in range(n):
            m.addConstr(gp.quicksum(self.x[k] for k, e in enumerate(self.edges)
                                    if v in e) == 2)
        m.ModelSense = gp.GRB.MINIMIZE
        self.vars = [self.x[k] for k in range(len(self.edges))]
        self.m = m

    def _subtours(self, vals):
        adj = {v: [] for v in range(self.n)}
        for k, (i, j) in enumerate(self.edges):
            if vals[k] > 0.5:
                adj[i].append(j)
                adj[j].append(i)
        seen, comps = set(), []
        for s in range(self.n):
            if s in seen:
                continue
            comp, stack = [], [s]
            seen.add(s)
            while stack:
                u = stack.pop()
                comp.append(u)
                for w in adj[u]:
                    if w not in seen:
                        seen.add(w)
                        stack.append(w)
            comps.append(frozenset(comp))
        return comps if len(comps) > 1 else []

    def _cut(self, S):
        import gurobipy as gp
        return gp.quicksum(self.x[k] for k, (i, j) in enumerate(self.edges)
                           if i in S and j in S), len(S) - 1

    def _callback(self, model, where):
        import gurobipy as gp
        if where == gp.GRB.Callback.MIPSOL:
            for S in self._subtours(model.cbGetSolution(self.vars)):
                lhs, rhs = self._cut(S)
                model.cbLazy(lhs <= rhs)

    def solve(self, c):
        import gurobipy as gp
        self.m.setAttr("Obj", self.vars, [float(ck) for ck in c])
        self.m.optimize(self._callback)
        if self.m.Status != gp.GRB.OPTIMAL:
            raise RuntimeError(f"Gurobi status {self.m.Status}, not OPTIMAL")
        z = np.rint(self.m.getAttr("X", self.vars))
        assert not self._subtours(z), "solution contains a subtour"
        return z, self.m.ObjVal


_TSP = {}


def tsp_solver(n):
    """One TSP model per process and node count, built once and reused."""
    if n not in _TSP:
        _TSP[n] = TSP_DFJ(n)
    return _TSP[n]


# ---------------------------------------------------------------- one cell

def one_cell(task):
    """One (problem, deg, noise_width, rep, n_test).  Seeded from the cell alone."""
    problem, deg, noise_width, rep, n_test = task
    t0 = time.time()
    seed = BASE_SEED + rep
    y, fstar, solver = instance(problem, deg, noise_width, seed, n_test)

    v_y = np.empty(n_test)
    v_f = np.empty(n_test)
    zsum = np.zeros(y.shape[1])
    for i in range(n_test):
        z, v_y[i] = solver.solve(y[i])
        zsum += z
        _, v_f[i] = solver.solve(fstar[i])      # optimal value only: no tie-breaking
    ybar = y.mean(axis=0)
    _, RP = solver.solve(ybar)

    WS, V_fstar = float(v_y.mean()), float(v_f.mean())
    LAP = V_fstar - WS
    eta = LAP / abs(WS)
    d = v_f - v_y                                   # per test point; mean is LAP
    w = np.sign(WS) * v_y                           # |V(y_i)| in WS's sign; mean is |WS|
    return dict(problem=problem, deg=deg, noise_width=noise_width, rep=rep,
                seed=seed, n_test=n_test, WS=WS, V_fstar=V_fstar, LAP=LAP,
                LAP_se=float(d.std(ddof=1) / np.sqrt(n_test)), eta=eta,
                eta_se=float((d - eta * w).std(ddof=1) / (np.sqrt(n_test) * abs(WS))),
                RP=float(RP), VoC=float(RP) - V_fstar,
                neg_cov_bound=float(ybar @ (zsum / n_test)) - WS,
                seconds=round(time.time() - t0, 2))


# ---------------------------------------------------------------- cache

def read_cache(path=CACHE):
    if not os.path.exists(path):
        return pd.DataFrame(columns=CACHE_COLS)
    return pd.read_csv(path)


def append_cache(row, path=CACHE):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    new = not os.path.exists(path)
    with open(path, "a", newline="") as fh:
        wtr = csv.DictWriter(fh, fieldnames=CACHE_COLS)
        if new:
            wtr.writeheader()
        wtr.writerow({k: row[k] for k in CACHE_COLS})


def write_meta(reps, n_test, elapsed, procs, path=META):
    import gurobipy as gp
    json.dump({
        "base_seed": BASE_SEED, "replications": reps, "test_points": n_test,
        "problems": PROBLEMS, "degrees": DEGREES, "noise_width": NOISE,
        "knapsack": KNAPSACK, "tsp": TSP,
        "generators": f"copied from PyEPO {PYEPO_VERSION}",
        "estimator": "V_fstar = mean optimal value of the f* problem; MIPGap = 0",
        "finished": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_seconds": round(elapsed, 1), "processes": procs,
        "python": sys.version.split()[0], "platform": platform.platform(),
        "numpy": np.__version__, "gurobi": ".".join(map(str, gp.gurobi.version())),
    }, open(path, "w"), indent=2)


def eta_table(cache, n_test=None):
    """(mean, standard error, sd, count) of eta per (problem, deg), over replications.

    Only noise_width = NOISE rows, and only the finest resolution in the cache
    unless told otherwise, so runs at different sizes are never mixed.
    """
    cache = cache[cache.noise_width == NOISE]
    if len(cache) == 0:
        return {}
    n_test = int(cache["n_test"].max()) if n_test is None else n_test
    cache = cache[cache.n_test == n_test]
    out = {}
    for problem in PROBLEMS:
        for deg in DEGREES:
            e = cache[(cache.problem == problem) & (cache.deg == deg)]["eta"].to_numpy()
            if len(e) == 0:
                continue
            sd = e.std(ddof=1) if len(e) > 1 else float("nan")
            out[(problem, deg)] = (e.mean(), sd / np.sqrt(len(e)), sd, len(e))
    return out


# ---------------------------------------------------------------- output

LABELS = {"knapsack": "Knapsack (2 res., 32 items)", "tsp": "TSP (20 nodes)"}


def write_table(eta, n_test, path=OUT):
    reps = max(v[3] for v in eta.values())
    lines = [
        "% GENERATED by code/pyepo_premium.py.  Do not hand-edit; edit the script and",
        "% regenerate, or rebuild from the cache with --from-cache.  The float, caption and",
        "% label live in the paper's .tex; this file is the tabular only.",
        f"% {reps} replications x {n_test} test points per cell; cache in data/cache/pyepo_premium.csv.",
        "\\begin{tabular}{@{}l" + "r" * len(DEGREES) + "@{}}",
        "\\toprule",
        "& " + " & ".join(f"\\(\\mathrm{{deg}} = {d}\\)" for d in DEGREES) + " \\\\",
        "\\midrule",
    ]
    for problem in PROBLEMS:
        cells = [f"{100*eta[(problem, d)][0]:.2f} ({100*eta[(problem, d)][1]:.2f})"
                 if (problem, d) in eta else "--" for d in DEGREES]
        lines.append(f"{LABELS[problem]} & " + " & ".join(cells) + " \\\\")
    lines += ["\\bottomrule", "\\end{tabular}", ""]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write("\n".join(lines))
    print("wrote", os.path.normpath(path), flush=True)


def report(cache, eta):
    n_test = int(cache[cache.noise_width == NOISE]["n_test"].max())
    cache = cache[(cache.noise_width == NOISE) & (cache.n_test == n_test)]
    print(f"\n  eta = LAP / |WS|, percent: mean (s.e.) [sd across instances]; "
          f"per-instance s.e. = mean Monte Carlo s.e. of one instance's eta, "
          f"noise {NOISE}, {n_test} test points", flush=True)
    for (problem, deg), (m, se, sd, n) in eta.items():
        sub = cache[(cache.problem == problem) & (cache.deg == deg)]
        lap_voc = (sub.LAP / sub.VoC).mean()
        within = sub.eta_se.mean()
        viol = int((sub.LAP > sub.neg_cov_bound).sum())
        print(f"   {problem:8s} deg={deg}  eta={100*m:6.2f} ({100*se:.2f}) [{100*sd:.2f}]"
              f"  n={n:3d}   per-instance s.e. {100*within:.2f}"
              f"   LAP/VoC={lap_voc:6.2f}   cov-bound violations={viol}",
              flush=True)
    try:
        sys.path.insert(0, HERE)
        import shortest_path_autopsy as sp
        print("   shortest path, from shortest_path_autopsy.py (E&G generator; "
              "eta is scale-invariant): "
              + ", ".join(f"deg {d}: {sp.ETA[d]:.2f}" for d in DEGREES), flush=True)
    except Exception:
        pass


# ---------------------------------------------------------------- selftest

def selftest(cache, k=2, tol=1e-8):
    """Recompute a few cached cells from their seeds and check they agree.

    Every quantity is an optimal value solved to proven optimality, so two runs
    agree to solver tolerance whatever the solver build.
    """
    if len(cache) == 0:
        print("selftest: cache is empty", flush=True)
        return False
    sample = cache.sample(min(k, len(cache)), random_state=0)
    ok = True
    for _, row in sample.iterrows():
        got = one_cell((row.problem, int(row.deg), float(row.noise_width),
                        int(row.rep), int(row.n_test)))
        d = abs(got["eta"] - row.eta)
        ok &= d < tol
        print(f"  {row.problem} deg={int(row.deg)} rep={int(row.rep)}: cached "
              f"{row.eta:.10f}  recomputed {got['eta']:.10f}  delta {d:.1e}  "
              f"{'ok' if d < tol else 'MISMATCH'}", flush=True)
    return ok


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=200)
    ap.add_argument("--test", type=int, default=2000)
    ap.add_argument("--procs", type=int, default=os.cpu_count())
    ap.add_argument("--problems", nargs="+", default=PROBLEMS, choices=PROBLEMS)
    ap.add_argument("--from-cache", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--max-seconds", type=float, default=0.0,
                    help="stop dispatching new cells after this long and exit cleanly; "
                         "re-run to resume.  0 means run to completion.")
    a = ap.parse_args()

    if a.selftest:
        sys.exit(0 if selftest(read_cache()) else 1)

    if not a.from_cache:
        cache = read_cache()
        done = (set(zip(cache.problem, cache.deg, cache.noise_width, cache.rep,
                        cache.n_test)) if len(cache) else set())
        # Replication by replication, so a run stopped early covers every cell evenly.
        tasks = [(pr, d, NOISE, r, a.test) for r in range(a.reps)
                 for pr in a.problems for d in DEGREES
                 if (pr, d, NOISE, r, a.test) not in done]
        print(f"{len(tasks)} cells to compute ({len(done)} already cached), "
              f"{a.test} test points, {a.procs} processes", flush=True)
        t0 = time.time()
        if tasks:
            with Pool(a.procs) as pool:
                for i, row in enumerate(pool.imap_unordered(one_cell, tasks), 1):
                    append_cache(row)
                    el = time.time() - t0
                    print(f"  {i}/{len(tasks)}  {row['problem']} deg={row['deg']} "
                          f"rep={row['rep']}  eta={100*row['eta']:.2f}%  "
                          f"({row['seconds']:.0f}s; {el/60:.1f} min elapsed, "
                          f"~{el/i*(len(tasks)-i)/60:.0f} min left)", flush=True)
                    if a.max_seconds and el > a.max_seconds and i < len(tasks):
                        print("  time budget reached; exiting cleanly, re-run to resume",
                              flush=True)
                        pool.terminate()
                        return
            write_meta(a.reps, a.test, time.time() - t0, a.procs)

    cache = read_cache()
    eta = eta_table(cache)
    if not eta:
        print("cache is empty; nothing to tabulate", flush=True)
        return
    report(cache, eta)
    write_table(eta, int(cache[cache.noise_width == NOISE]["n_test"].max()))


if __name__ == "__main__":
    main()
