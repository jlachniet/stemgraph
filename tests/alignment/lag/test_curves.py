import numpy as np
import pytest

from alignment.lag import curves


@pytest.mark.parametrize("count", [1, 7, 128, 129, 1000, (1 << 16) + 1, 3 * (1 << 16) - 5, 1 << 20])
def test_pairwise_pieces_add_up_to_numpys_sum_exactly(count):
    rng = np.random.default_rng(count)
    values = rng.standard_normal(count) * np.exp(rng.uniform(-20, 20, count))  # magnitudes far apart, so order shows
    sums = [values[low:high].sum() for low, high in curves.pairwise_leaves(count)]
    assert curves.pairwise_join(sums, count) == values.sum()


def test_far_sums_match_a_sum_over_each_block(monkeypatch):
    monkeypatch.setattr(curves, "FAR_BLOCK", 3 * (1 << 16) + 11)  # two blocks, the second short
    values = np.random.default_rng(0).standard_normal(5 * (1 << 16))
    offset, nearest, terms = 70_000, 40, 6
    expected = np.zeros(terms)
    for start in range(0, len(values), curves.FAR_BLOCK):
        j = offset - np.arange(start, min(start + curves.FAR_BLOCK, len(values)))
        inverse = np.where(np.abs(j) >= nearest, 1 / np.where(j == 0, 1, j), 0.0)
        term = np.where(j % 2, -1.0, 1.0) * values[start:start + len(j)] * inverse
        for s in range(terms):
            expected[s] += term.sum()
            term *= inverse
    assert curves.far_sums(values, offset, nearest, terms, None).tobytes() == expected.tobytes()


def test_power_sums_match_summing_each_power_of_the_whole():
    rng = np.random.default_rng(0)
    term, ratio = rng.standard_normal(700_001), rng.uniform(0.5, 1.5, 700_001)
    original = term.copy()
    expected, power = [], term.copy()
    for _ in range(5):
        expected.append(power.sum())
        power *= ratio
    assert np.array(curves.power_sums(term, ratio, 5)).tobytes() == np.array(expected).tobytes()
    assert np.array_equal(term, original)
