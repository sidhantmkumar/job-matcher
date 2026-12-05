"""Small, pure metric functions for the offline evaluation (scripts/eval.py).

Kept in the app package so the unit tests can check them like any other code.

Words used here:
    tp / fp / fn   true positive (found and correct), false positive (found but wrong),
                   false negative (correct but missed)
    precision      of what we found, how much was right      = tp / (tp + fp)
    recall         of what was there, how much we found      = tp / (tp + fn)
    F1             one number combining both (harmonic mean)
    grade          how relevant a job is to a candidate: 2 = right job, 1 = related, 0 = no
"""
import math
import random
from dataclasses import dataclass


@dataclass
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def add(self, predicted, truth) -> tuple[set, set]:
        """Compare two collections of items (e.g. skill names). Returns (extra, missed)."""
        p, t = set(predicted), set(truth)
        self.tp += len(p & t)
        self.fp += len(p - t)
        self.fn += len(t - p)
        return p - t, t - p

    @property
    def precision(self) -> float:
        # Nothing predicted -> nothing wrong: precision 1.0 by convention.
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0


def precision_at_k(ranked_grades: list[int], k: int, min_grade: int = 2) -> float:
    """Share of the top k results that are relevant (grade >= min_grade)."""
    top = ranked_grades[:k]
    return sum(g >= min_grade for g in top) / k if k else 0.0


def dcg_at_k(ranked_grades: list[int], k: int) -> float:
    """Discounted cumulative gain: a relevant result counts less the lower it is ranked.
    Gain 2^grade - 1 (grade 2 -> 3, grade 1 -> 1), divided by log2(position + 1)."""
    return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(ranked_grades[:k]))


def ndcg_at_k(ranked_grades: list[int], k: int) -> float:
    """DCG divided by the best possible DCG (all grades sorted high to low): 1.0 = perfect order."""
    ideal = dcg_at_k(sorted(ranked_grades, reverse=True), k)
    return dcg_at_k(ranked_grades, k) / ideal if ideal else 0.0


def random_baseline(grades: list[int], k: int, rounds: int = 500, seed: int = 0) -> tuple[float, float]:
    """Average (Precision@3, NDCG@k) of random orderings - what "no ranking skill at all" scores."""
    rng = random.Random(seed)
    order = list(grades)
    p3 = nd = 0.0
    for _ in range(rounds):
        rng.shuffle(order)
        p3 += precision_at_k(order, 3)
        nd += ndcg_at_k(order, k)
    return p3 / rounds, nd / rounds


def jaccard(a, b) -> float:
    """Overlap of two sets: |A and B| / |A or B|. Used as a simple skills-only baseline."""
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 0.0
