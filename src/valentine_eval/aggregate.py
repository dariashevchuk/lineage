"""Step 2b: aggregate Valentine column scores into relation-level lineage scores and probabilities.

Setup (as defined at the supervisor meeting): for a target relation T and a candidate source
relation S, take the vector v of best match scores of **T's attributes only** against S
(an attribute of T with no match in S scores 0, not null), and apply an aggregation function.
Using only T's attributes restricts the hypothesis set; a formal algorithm would use the
union of the attributes of both relations.

Candidates are the same as in rules.py: every ordered pair S -> T where T is a derived
relation (not a Northwind base relation) and S is any other relation of the scenario.

Aggregation functions (n = number of T's attributes, s_c = score of attribute c):
    sum            sum s_c                            the board's "most common choice"
    mean           sum s_c / n                        the sum normalized by |T|
    count_t{tau}   sum [s_c > tau]                    thresholded sum (count of matched attributes)
    softprod_t{tau} prod (1 if s_c > tau else 0.5)    soft product, a miss halves the score
    sigmoid        1 / (1 + e^-(sum s_c / n + b))     the board's logistic, w = 1/n, b = -0.5
    max, noisy_or (1 - prod(1 - s_c)), geomean (eps 0.01), top2_mean    extra candidates
    rules_r1, rules_r12, rules_r123                   rules.py scores (keys=name only)

More functions, from asking an LLM (Claude) for aggregations of a list of scores:
    median, min                                       robust centre / fuzzy AND (weakest attribute)
    harmonic       n / sum 1/(s_c + eps)              punishes weak attributes harder than geomean
    power_mean_p2  sqrt(sum s_c^2 / n)                rewards strong attributes more than the mean
    lse_b5         (1/5) log(sum e^(5 s_c) / n)       soft maximum (log-sum-exp, temperature 1/5)
    logodds        sum logit(s_c) / n, s_c clipped to [0.01, 0.99]
                                                      naive-Bayes evidence: attributes as independent
    cov_mean       mean x (share of attributes with s_c > 0.5)   strength x coverage
    attr_share     mean_c s_c(S) / sum_S' s_c(S')     each attribute's evidence is split among all
                   candidates S' of T: an attribute that matches every candidate equally (a shared
                   foreign key, say) counts for little. The only function that looks across
                   candidates, not at one vector.

Attribute filter (--keys), for the foreign key question:
    all     every attribute of T
    name    leave out attributes whose name ends in "ID" (rules.py behaviour)
    schema  leave out attributes whose name is a primary or foreign key column of Northwind
If the filter leaves nothing, all attributes are used (as in rules.py).

Probability: every score is turned into P(S is a source of T) by a logistic regression fitted
per (matcher, keys, function) with 5-fold cross-validation grouped by scenario, so no scenario
is scored by a model that saw it. Its inputs (--calibration target, the default):
    the score,
    the score minus the best score among T's candidates,
    the rank of S among T's candidates,
    log(number of T's candidates).
The last three use only the other candidates of the same target, never the family name, so
the same model works on a database whose scenario family is unknown. They matter because a
source of a join or a union explains only part of T's attributes and so scores lower than the
single source of a selection: with the score alone (--calibration score, Platt scaling), the
probabilities are right on average over all scenarios but too low for join/uni families and
too high for sel families. With the score alone on `mean`, this is the board's sigmoid with w
and b tuned.

Output: results/valentine/relation_scores.csv, one row per (scenario, matcher, keys, S, T),
with a score column per function and a p_<function> column per function.

Pipeline: run_matchers.py -> rules.py -> aggregate.py -> evaluate.py -> fk_analysis.py -> report.py
    python src/valentine_eval/aggregate.py
    python src/valentine_eval/aggregate.py --keys name --matchers coma
"""
import argparse
import json
import math
import statistics
import sys
from itertools import groupby
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rules import (
    DATA_ROOT,
    RESULTS,
    SCORES_DIR,
    best_matches,
    is_id,
    scenario_tables,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
NORTHWIND_SCHEMA = REPO_ROOT / "datasets" / "valentine_schemas" / "northwind.json"
OUT = RESULTS / "relation_scores.csv"

KEY_MODES = ["all", "name", "schema"]
BOARD_B = -0.5
GEO_EPS = 0.01
CLIP = 0.01
LSE_BETA = 5.0
FOLDS = 5


def _sigmoid(x):
    return 1.0 / (1.0 + math.exp(-x))


def _logit(s):
    s = min(max(s, CLIP), 1 - CLIP)
    return math.log(s / (1 - s))


# name -> function of the score vector (a list of floats in [0, 1], never empty)
FUNCTIONS = {
    "sum": lambda v: sum(v),
    "mean": lambda v: sum(v) / len(v),
    **{f"count_t{t}": (lambda v, t=t: float(sum(s > t for s in v))) for t in (0.3, 0.5, 0.7, 0.9)},
    **{f"softprod_t{t}": (lambda v, t=t: math.prod(1.0 if s > t else 0.5 for s in v))
       for t in (0.5, 0.8)},
    "sigmoid": lambda v: _sigmoid(sum(v) / len(v) + BOARD_B),
    "max": lambda v: max(v),
    "noisy_or": lambda v: 1.0 - math.prod(1.0 - min(s, 1.0) for s in v),
    "geomean": lambda v: math.exp(sum(math.log(s + GEO_EPS) for s in v) / len(v)),
    "top2_mean": lambda v: sum(sorted(v, reverse=True)[:2]) / min(2, len(v)),
    # from the LLM brainstorm
    "median": lambda v: statistics.median(v),
    "min": lambda v: min(v),
    "harmonic": lambda v: len(v) / sum(1.0 / (s + GEO_EPS) for s in v),
    "power_mean_p2": lambda v: math.sqrt(sum(s * s for s in v) / len(v)),
    "lse_b5": lambda v: math.log(sum(math.exp(LSE_BETA * s) for s in v) / len(v)) / LSE_BETA,
    "logodds": lambda v: sum(_logit(s) for s in v) / len(v),
    "cov_mean": lambda v: (sum(v) / len(v)) * (sum(s > 0.5 for s in v) / len(v)),
}
# name -> function of {source: vector} for all candidates of one target -> {source: score}
CONTEXT_FUNCTIONS = {
    "attr_share": lambda vectors: attribute_share(vectors),
}
RULE_FUNCTIONS = {"rules_r1": "score_r1", "rules_r12": "score_r12", "rules_r123": "score_r123"}


def aggregate(vector):
    """{function name: score} for one score vector."""
    return {name: f(vector) for name, f in FUNCTIONS.items()}


def attribute_share(vectors):
    """{source: mean over T's attributes of the share of that attribute's score going to source}."""
    totals = [sum(col) for col in zip(*vectors.values())]
    return {src: sum(s / t if t > 0 else 0.0 for s, t in zip(v, totals)) / len(v)
            for src, v in vectors.items()}


def aggregate_target(vectors):
    """{source: {function name: score}} for all candidate sources of one target."""
    out = {src: aggregate(v) for src, v in vectors.items()}
    for name, f in CONTEXT_FUNCTIONS.items():
        for src, score in f(vectors).items():
            out[src][name] = score
    return out


def schema_key_columns(path=NORTHWIND_SCHEMA):
    """Lower-cased names of every primary and foreign key column in Northwind."""
    keys = set()
    for obj in json.loads(Path(path).read_text(encoding="utf-8")):
        keys.update(c.lower() for c in obj.get("primary_key") or [])
        for fk in obj.get("foreign_keys") or []:
            keys.add(fk["column"].lower())
            keys.add(fk["references"].split(".")[-1].lower())
    return keys


def attribute_filter(mode, schema_keys):
    if mode == "all":
        return lambda c: True
    if mode == "name":
        return lambda c: not is_id(c)
    if mode == "schema":
        return lambda c: str(c).strip().lower() not in schema_keys
    raise ValueError(mode)


def score_vectors(tables, scores, keep):
    """Yield (S, T, vector) for every candidate S -> T, with T's attributes filtered by keep."""
    best = best_matches(scores)
    for target, (kind, _, cols) in tables.items():
        if kind == "base":
            continue
        attrs = [c for c in cols if keep(c)] or cols
        for source in tables:
            if source != target:
                yield source, target, [best.get((target, c, source), 0.0) for c in attrs]


def load_truth(index):
    frames = []
    for r in index.itertuples():
        g = pd.read_csv(DATA_ROOT / r.family / f"scenario{r.scenario}" / "ground_truth.csv")
        g["family"], g["scenario"] = r.family, r.scenario
        frames.append(g[["family", "scenario", "source", "target"]])
    truth = pd.concat(frames, ignore_index=True).drop_duplicates()
    truth["label"] = 1
    return truth


def calibration_feature(function, x):
    # softprod is 0.5^(misses): log2 gives -misses, a linear feature for the logistic fit.
    return np.log2(x) if function.startswith("softprod") else x


def target_features(part, x):
    """Calibration inputs: the score and how it compares with the other candidates of its target."""
    s = pd.Series(x, index=part.index)
    by_target = s.groupby([part["family"], part["scenario"], part["target"]])
    return np.column_stack([
        s,
        s - by_target.transform("max"),
        by_target.rank(ascending=False, method="average"),
        np.log(by_target.transform("size")),
    ])


def platt_cv(x, y, groups, folds=FOLDS):
    """Cross-validated P(label = 1 | x) with a logistic regression on the columns of x."""
    x = np.asarray(x, dtype=float)
    x = x.reshape(-1, 1) if x.ndim == 1 else x
    y = np.asarray(y)
    out = np.full(len(y), np.nan)
    n_groups = len(np.unique(groups))
    if n_groups < 2 or len(np.unique(y)) < 2:
        return out
    for train, test in GroupKFold(n_splits=min(folds, n_groups)).split(x, y, groups):
        if len(np.unique(y[train])) < 2:
            out[test] = y[train].mean()
            continue
        model = make_pipeline(StandardScaler(),     # the inputs have different scales
                              LogisticRegression(C=1e4, max_iter=1000))  # ~unregularized
        out[test] = model.fit(x[train], y[train]).predict_proba(x[test])[:, 1]
    return out


def add_probabilities(df, functions, calibration="target"):
    df = df.reset_index(drop=True)
    groups = df["family"] + "/" + df["scenario"].astype(str)
    probs = {}
    for fn in functions:
        p = pd.Series(np.nan, index=df.index)
        for _, part in df[df[fn].notna()].groupby(["matcher", "keys"]):
            x = calibration_feature(fn, part[fn].to_numpy())
            if calibration == "target":
                x = target_features(part, x)
            p.loc[part.index] = platt_cv(x, part["label"], groups.loc[part.index].to_numpy())
        probs[f"p_{fn}"] = p
    return pd.concat([df, pd.DataFrame(probs)], axis=1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keys", nargs="+", default=KEY_MODES, choices=KEY_MODES)
    ap.add_argument("--matchers", nargs="*", help="default: every matcher with score files")
    ap.add_argument("--calibration", default="target", choices=["target", "score"],
                    help="probability inputs: score + comparison with T's other candidates, "
                         "or the score alone (Platt scaling)")
    args = ap.parse_args()

    index = pd.read_csv(DATA_ROOT / "index.csv")
    matchers = args.matchers or sorted({p.stem.split("__")[2] for p in SCORES_DIR.glob("*.csv")})
    schema_keys = schema_key_columns()
    filters = {mode: attribute_filter(mode, schema_keys) for mode in args.keys}

    rows, missing = [], 0
    for r in index.itertuples():
        tables = scenario_tables(r.family, r.scenario)
        for matcher in matchers:
            path = SCORES_DIR / f"{r.family}__scenario{r.scenario}__{matcher}.csv"
            if not path.exists():
                missing += 1
                continue
            scores = pd.read_csv(path)
            for mode, keep in filters.items():
                by_target = groupby(score_vectors(tables, scores, keep), key=lambda x: x[1])
                for target, items in by_target:
                    vectors = {source: vector for source, _, vector in items}
                    for source, agg in aggregate_target(vectors).items():
                        rows.append({"family": r.family, "scenario": r.scenario, "matcher": matcher,
                                     "keys": mode, "source": source, "target": target,
                                     "n_attrs": len(vectors[source]), **agg})
    df = pd.DataFrame(rows)

    # rules.py scores, for comparison (they use the name filter).
    functions = list(FUNCTIONS) + list(CONTEXT_FUNCTIONS)
    pred_path = RESULTS / "predictions.csv"
    if pred_path.exists() and "name" in args.keys:
        rules = pd.read_csv(pred_path).rename(columns={v: k for k, v in RULE_FUNCTIONS.items()})
        rules["keys"] = "name"
        df = df.merge(rules, on=["family", "scenario", "matcher", "keys", "source", "target"], how="left")
        functions += list(RULE_FUNCTIONS)

    truth = load_truth(index)
    df = df.merge(truth, on=["family", "scenario", "source", "target"], how="left")
    df["label"] = df["label"].fillna(0).astype(int)
    df = add_probabilities(df, functions, args.calibration)

    df.round(6).to_csv(OUT, index=False)   # 4 decimals would create ties and change ranks
    print(f"{len(df)} candidate rows ({df['matcher'].nunique()} matchers x {len(args.keys)} key modes), "
          f"{df['label'].sum()} true, {missing} score files missing -> {OUT.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
