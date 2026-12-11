"""Searching for the best lag only within a range of lags."""

import numpy as np
import pytest

from alignment.lag.search import best_lag


@pytest.fixture(scope="module")
def echoes() -> tuple[np.ndarray, np.ndarray]:
    """(x, reference): the reference holds x 500 frames late, and a quieter copy 100 frames late, whose peaks
    pull each other a little off their whole lags."""
    x = np.random.default_rng(3).normal(size=(4000, 2))
    reference = np.zeros((5000, 2))
    reference[500:4500] += x
    reference[100:4100] += 0.5 * x
    return x, reference


@pytest.mark.parametrize("phat", [True, False])
@pytest.mark.parametrize("subsample", [True, False])
def test_the_best_lag_in_a_range_leaves_out_better_ones_beyond_it(echoes, phat, subsample):
    x, reference = echoes
    assert best_lag(x, reference, phat, None, subsample)[0] == pytest.approx(500, abs=0.05)
    assert best_lag(x, reference, phat, None, subsample, (50, 150))[0] == pytest.approx(100, abs=0.05)


def test_a_range_with_the_best_lag_in_it_finds_it_as_without(echoes):
    x, reference = echoes
    assert best_lag(x, reference, True, None, True, (400, 600)) == best_lag(x, reference, True, None, True)
