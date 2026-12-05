"""The metric functions used by scripts/eval.py (step 11)."""
import math

import pytest

from app.evaluation import Counts, jaccard, ndcg_at_k, precision_at_k, random_baseline


def test_counts_precision_recall_f1():
    c = Counts()
    extra, missed = c.add(["Python", "Docker", "Excel"], ["Python", "Docker", "SQL", "AWS"])
    assert extra == {"Excel"} and missed == {"SQL", "AWS"}
    assert (c.tp, c.fp, c.fn) == (2, 1, 2)
    assert c.precision == pytest.approx(2 / 3)
    assert c.recall == pytest.approx(2 / 4)
    assert c.f1 == pytest.approx(2 * (2 / 3) * 0.5 / (2 / 3 + 0.5))


def test_counts_with_nothing_predicted_or_expected():
    c = Counts()
    c.add([], [])
    assert c.precision == 1.0 and c.recall == 1.0


def test_precision_at_k_counts_only_grade_2():
    assert precision_at_k([2, 1, 2, 0], 3) == pytest.approx(2 / 3)
    assert precision_at_k([2, 1, 2, 0], 3, min_grade=1) == 1.0


def test_ndcg_is_1_for_perfect_order_and_lower_otherwise():
    assert ndcg_at_k([2, 2, 1, 0, 0], 10) == 1.0
    worse = ndcg_at_k([0, 1, 2, 2, 0], 10)
    assert 0 < worse < 1


def test_ndcg_hand_computed():
    # DCG of [1, 2] = (2^1-1)/log2(2) + (2^2-1)/log2(3); ideal [2, 1] = 3/1 + 1/log2(3)
    expected = (1 + 3 / math.log2(3)) / (3 + 1 / math.log2(3))
    assert ndcg_at_k([1, 2], 10) == pytest.approx(expected)


def test_ndcg_with_no_relevant_items_is_0():
    assert ndcg_at_k([0, 0, 0], 10) == 0.0


def test_random_baseline_is_near_the_share_of_relevant_items():
    p3, nd = random_baseline([2] * 10 + [0] * 90, k=10, rounds=2000)
    assert p3 == pytest.approx(0.10, abs=0.02)
    assert 0 < nd < 0.3


def test_jaccard():
    assert jaccard({"a", "b"}, {"b", "c"}) == pytest.approx(1 / 3)
    assert jaccard(set(), set()) == 0.0
