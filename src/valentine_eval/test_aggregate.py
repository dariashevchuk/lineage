"""The whiteboard example from the supervisor meeting (todo.md section 5).

    python -m pytest src/valentine_eval/test_aggregate.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aggregate import (
    aggregate,
    aggregate_target,
    attribute_filter,
    schema_key_columns,
    score_vectors,
    target_features,
)

SR1 = [0.0, 1.0, 0.9]   # TR's attributes C1, C2, C3 against SR1 (C1 has no match: 0)
SR2 = [1.0, 0.2, 0.1]

BOARD = {   # function: (SR1, SR2), the table in todo.md
    "sum": (1.9, 1.3),
    "count_t0.5": (2, 1),
    "softprod_t0.5": (0.5, 0.25),
    "softprod_t0.8": (0.5, 0.25),
    "sigmoid": (0.533, 0.483),
}


@pytest.mark.parametrize("function", BOARD)
def test_board_example(function):
    sr1, sr2 = aggregate(SR1)[function], aggregate(SR2)[function]
    assert sr1 == pytest.approx(BOARD[function][0], abs=1e-3)
    assert sr2 == pytest.approx(BOARD[function][1], abs=1e-3)
    assert sr1 > sr2   # every board function picks SR1


def test_extra_functions():
    a = aggregate(SR1)
    assert a["mean"] == pytest.approx(1.9 / 3)
    assert a["max"] == 1.0
    assert a["noisy_or"] == pytest.approx(1.0)
    assert a["top2_mean"] == pytest.approx(0.95)
    assert 0 < a["geomean"] < a["mean"]
    assert a["median"] == 0.9 and a["min"] == 0.0
    assert a["harmonic"] < a["geomean"] < a["mean"] < a["power_mean_p2"] < a["lse_b5"] < a["max"]
    assert a["cov_mean"] == pytest.approx(1.9 / 3 * 2 / 3)
    assert aggregate([0.5, 0.5])["logodds"] == pytest.approx(0.0)


def test_attribute_share_on_board():
    # C1: 0/1 vs 1/1, C2: 1/1.2 vs 0.2/1.2, C3: 0.9/1 vs 0.1/1
    out = aggregate_target({"SR1": SR1, "SR2": SR2})
    assert out["SR1"]["attr_share"] == pytest.approx((0 + 1 / 1.2 + 0.9) / 3)
    assert out["SR2"]["attr_share"] == pytest.approx((1 + 0.2 / 1.2 + 0.1) / 3)
    # an attribute that matches every candidate equally carries no preference
    eq = aggregate_target({"A": [1.0, 1.0], "B": [1.0, 0.0]})
    assert eq["A"]["attr_share"] == pytest.approx(0.75) and eq["B"]["attr_share"] == pytest.approx(0.25)


def test_vector_uses_target_attributes_and_zero_for_no_match():
    tables = {"TR": ("table", 5, ["C1", "C2", "C3"]),
              "SR1": ("base", 9, ["A", "B"]),
              "SR2": ("base", 9, ["X"])}
    scores = pd.DataFrame([("TR", "C2", "SR1", "A", 1.0), ("TR", "C3", "SR1", "B", 0.9),
                           ("SR2", "X", "TR", "C1", 1.0), ("TR", "C2", "SR2", "X", 0.2),
                           ("TR", "C3", "SR2", "X", 0.1)],
                          columns=["table_1", "column_1", "table_2", "column_2", "score"])
    vectors = {(s, t): v for s, t, v in score_vectors(tables, scores, lambda c: True)}
    assert set(vectors) == {("SR1", "TR"), ("SR2", "TR")}   # base relations are never targets
    assert vectors[("SR1", "TR")] == SR1
    assert vectors[("SR2", "TR")] == SR2


def test_key_filters():
    keys = schema_key_columns()
    assert {"customerid", "regionid", "reportsto"} <= keys
    assert attribute_filter("name", keys)("ReportsTo")          # missed by the name rule
    assert not attribute_filter("schema", keys)("ReportsTo")
    assert not attribute_filter("name", keys)("RegionID")


def test_target_features_compare_within_each_target():
    part = pd.DataFrame({"family": ["f"] * 5, "scenario": [1] * 5,
                         "target": ["T1", "T1", "T1", "T2", "T2"]}, index=[10, 11, 12, 13, 14])
    x = [0.2, 0.8, 0.5, 0.3, 0.3]
    f = target_features(part, x)
    assert f[:, 0].tolist() == x
    assert f[:, 1] == pytest.approx([-0.6, 0.0, -0.3, 0.0, 0.0])   # minus the best of the same target
    assert f[:, 2].tolist() == [3.0, 1.0, 2.0, 1.5, 1.5]           # rank, ties averaged
    assert f[:, 3] == pytest.approx(np.log([3, 3, 3, 2, 2]))       # log(number of candidates)
