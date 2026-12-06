import math

import numpy as np
import pytest

from alignment.drift import bounds, drift, geometry
from alignment.drift.search import DriftSearch
from alignment.lag import peaks
from drift_helpers import smooth_noise
from dsp import resampler


def test_energy_above_a_cutoff_bounds_the_spectrum_integral():
    rng = np.random.default_rng(40)
    x = smooth_noise(rng, 300)
    spectrum = bounds.Spectrum(x, None, resampler.fast_length(2 * 300 - 1), None)
    omega = np.linspace(0, np.pi, 200001)
    power = np.abs(np.exp(-1j * np.outer(omega, np.arange(300))) @ x) ** 2  # |X(ω)|², per channel
    for cutoff in [0.0, 0.3, 1.0, np.pi * 1000 / 1001, np.pi]:
        inside = omega > cutoff
        integral = np.trapezoid(power[inside], omega[inside], axis=0) / np.pi if inside.sum() > 1 else 0
        bound = spectrum.above(cutoff)
        assert np.all(bound >= integral - 1e-6) and np.all(bound <= integral + 1e-3 * spectrum.energy)
    assert np.allclose(spectrum.slope, peaks.slope_norms(x, None), rtol=1e-9)
    curve = np.sqrt(np.trapezoid(power * omega[:, None] ** 4, omega, axis=0) / np.pi)
    assert np.all(spectrum.curve >= curve * (1 - 1e-6)) and np.allclose(spectrum.curve, curve, rtol=1e-4)


@pytest.mark.parametrize("numerator, denominator", [(1, 1), (3, 40)])
def test_abel_amplitudes_bound_the_signal_outside_its_file(numerator, denominator):
    rng = np.random.default_rng(41)
    x = rng.standard_normal((200, 2))
    first, last = bounds.abel(x, numerator, denominator)
    omega = np.pi * numerator / denominator
    k = np.arange(200)
    for t in [-0.5, -3.25, -40.0, 199.5, 230.75]:
        value = np.sin(omega * (t - k)) / (np.pi * (t - k)) @ x
        distance = -t if t < 0 else t - 199
        amplitude = first if t < 0 else last
        assert np.all(np.abs(value) <= amplitude / (np.pi * distance) + 1e-12)


def test_lag_model_matches_the_direct_sinc_sum():
    rng = np.random.default_rng(42)
    values = rng.standard_normal(5000)
    lags = np.arange(-2000, 3000)
    for centre, reach in [(17, 0.5), (-1990, 3.0), (2500, 16.0)]:
        model = bounds.lag_model(values, -2000, centre, reach, None)
        phi = np.linspace(-reach, reach, 37)
        r, slope = model(phi)
        direct = np.array([values @ np.sinc(centre + p - lags) for p in phi])
        assert np.allclose(r, direct, rtol=0, atol=1e-11)
        h = 1e-6
        numeric = np.array([values @ (np.sinc(centre + p + h - lags) - np.sinc(centre + p - h - lags)) / (2 * h)
                            for p in phi])
        assert np.allclose(slope, numeric, rtol=0, atol=1e-6)


def test_a_coarse_level_bounds_the_full_rate_correlation():
    # |C(ε, τ)| ≤ K·|C_K(ε, τ/K)| + E_K at every whole coarse lag, for audio with plenty above the coarse band.
    rng = np.random.default_rng(43)
    frames = geometry.DRIFT_SHORTEST * 4 + 100
    x = smooth_noise(rng, frames)
    warped = drift.warp(x, 1 + 2e-4, 31.0)
    reference = smooth_noise(rng, len(warped)) + 0.5 * warped
    search = DriftSearch(x, reference, None)
    search.best = math.inf  # so that the level isn't skipped
    level = search._coarse(4)
    assert level is not None and level.scale == 4
    for epsilon in [-1e-3, 0.0, 2e-4, 7.5e-4]:
        coarse = level.slice(epsilon)
        full = search.full.slice(epsilon)
        s = np.arange(len(coarse.values))
        tau = level.scale * (level.lag_first + s + level.offset)
        index = tau + search.first - search.full.lag_first
        inside = (index >= 0) & (index < len(full.values))
        bound = level.scale * np.abs(coarse.values[inside]) + level.error
        assert np.all(np.abs(full.values[index[inside]]) <= bound)
