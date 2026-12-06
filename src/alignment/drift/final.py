"""For the drift search: its final stage, at the full rate, over the ranges of speeds the coarse levels left."""

import math

import numpy as np

from alignment.drift.bounds import lag_clusters
from alignment.drift.geometry import RHO
from dsp.audio import Cancelled

DRIFT_MERGE = 6.0    # ranges left that fit in this many frames of drift share one final model, gaps and all
DRIFT_NODES = 40     # the most nodes a final model may take
FINAL_ROUNDS = 120   # the most halvings in the final search
POLISH_STEPS = 12    # Newton steps that polish the final maximum
BANDS = 32           # bands whose energies bound the energy of a high derivative


class FinalSearch:
    """For DriftSearch: its final stage, at the full rate, over the ranges of speeds the coarse levels left."""

    def _derivative_norms(self) -> np.ndarray:
        """Upper bounds of ‖x^(q)‖ per channel for q = 0 … DRIFT_NODES: Σ over bands of the band's energy times its
        top frequency^2q, summed by parts as Σ_i E_{>ω_i}·(ω_{i+1}^2q − ω_i^2q) with ω_i = πi/BANDS."""
        if self._derivatives is None:
            above = np.array([self.xs.above(np.pi * i / BANDS) for i in range(BANDS)])  # (BANDS, channels)
            omega = np.pi * np.arange(BANDS + 1) / BANDS
            q = np.arange(DRIFT_NODES + 1)[:, None]
            steps = omega[None, 1:] ** (2 * q) - omega[None, :-1] ** (2 * q)  # (q, BANDS); 0**0 = 1 makes q = 0 right
            self._derivatives = np.sqrt(steps @ above)
        return self._derivatives

    def _nodes(self, h: float, norm: float):
        """(nodes, error bound of C, error bound of ‖w‖²) for Chebyshev models in ε over a width h, or None if
        even DRIFT_NODES aren't enough. Interpolating at Q Chebyshev nodes misses f by at most
        2·(h/4)^Q·max|f^(Q)|/Q!. ∂^Q w/∂ε^Q [m] = (m − p)^Q·x^(Q)(t_m), whose norm is at most M^Q·(2/σ)^½·‖x^(Q)‖, and
        ‖w‖² has the Q-th derivative Σ_j (Q choose j)·⟨∂^j w, ∂^(Q−j) w⟩."""
        derivatives = self._derivative_norms()
        edge = self.full.edge
        for nodes in range(4, DRIFT_NODES + 1):
            factor = 2 * (edge * h / 4) ** nodes / math.factorial(nodes)
            c_error = factor * math.sqrt(2 / (1 - RHO)) * float(self.b_norm @ derivatives[nodes])
            pairs = sum(math.comb(nodes, j) * float(derivatives[j] @ derivatives[nodes - j]) for j in range(nodes + 1))
            n_error = factor * 2 / (1 - RHO) * pairs
            if (c_error <= self.tol * norm / 16 and n_error <= self.tol * norm ** 2 / (16 * max(self.best, 1e-300))
                    or nodes == DRIFT_NODES and edge * h < 1e-6):
                # The nodes' own rounding, through the interpolation's Lebesgue constant (below 4 for 40 nodes):
                return nodes, c_error + 4 * self.full.round, n_error + 4 * self.full.round_energy
        return None

    def _final(self, regions: list):
        """Chebyshev models over what's left, in groups at most DRIFT_MERGE frames of drift wide (wider than the
        nodes allow, a group is halved)."""
        regions.sort(key=lambda region: region[0])
        groups = []
        for low, high, units in regions:
            if groups and (high - groups[-1][0]) * self.full.edge <= DRIFT_MERGE:
                groups[-1] = (groups[-1][0], high, np.union1d(groups[-1][2], units))
            else:
                groups.append((low, high, units))
        for low, high, units in groups:
            self._final_group(low, high, units)

    def _final_group(self, low: float, high: float, units: np.ndarray):
        """Branch and bound over boxes of speeds × lags, on Chebyshev models in ε through exact slices (each with
        local models in the lag), then Newton's method on the model at the best point."""
        level, h = self.full, high - low
        norm = self.norm_low(low, high)
        if norm <= 0:
            return
        found = self._nodes(h, norm)
        if found is None:
            middle = (low + high) / 2
            self._final_group(low, middle, units)
            self._final_group(middle, high, units)
            return
        count, c_error, n_error = found
        theta = np.pi * (2 * np.arange(count) + 1) / (2 * count)
        epsilons = (low + high) / 2 + h / 2 * np.cos(theta)
        transform = 2 / count * np.cos(np.arange(count)[:, None] * theta[None, :])  # node values → coefficients
        transform[0] /= 2
        lag_first = level.lag_first
        clusters = []
        for lo, last in lag_clusters(units.tolist()):
            low_lag, high_lag = lag_first + lo, lag_first + last + 1
            clusters.append((lo, last, (low_lag + high_lag) // 2))
        models = [[None] * len(clusters) for _ in range(count)]
        norms = np.empty(count)
        for q, node in enumerate(level.slices([float(epsilon) for epsilon in epsilons])):
            norms[q] = node.norm2
            for k, (lo, last, centre) in enumerate(clusters):
                reach = max(centre - (lag_first + lo), lag_first + last + 1 - centre)
                models[q][k] = node.model(centre, reach)
        norm_coefficients = transform @ norms
        k_sigma, k_tau = level.k_sigma, level.k_tau
        # |d²‖w‖²/dε²| = 2|‖∂w/∂ε‖² + ⟨w, ∂²w/∂ε²⟩| ≤ 2·(2/(1 − ρ))·M²·(‖x′‖² + ‖x‖·‖x″‖)
        derivatives = self._derivative_norms()
        pairs = float(derivatives[1] @ derivatives[1] + derivatives[0] @ derivatives[2])
        bend = 4 / (1 - RHO) * level.edge ** 2 * pairs

        def scaled(epsilon):
            return np.clip((2 * np.asarray(epsilon) - (low + high)) / h, -1.0, 1.0)

        def at_nodes(k, phi):
            unique, inverse = np.unique(phi, return_inverse=True)  # boxes share their lags' ends
            values, slopes = np.empty((count, len(unique))), np.empty((count, len(unique)))
            for q in range(count):
                values[q], slopes[q] = models[q][k](unique)
            return (transform @ values)[:, inverse], (transform @ slopes)[:, inverse]

        def offer(k, epsilon, phi, value, energy):
            lower = (abs(value) - c_error) / math.sqrt(energy + n_error)
            if lower > self.best:
                self.best, self.point = lower, (float(epsilon), clusters[k][2] + float(phi) - self.first, float(value))

        for k, (lo, last, centre) in enumerate(clusters):
            p1 = (np.arange(lo, last + 1) + lag_first - centre).astype(np.float64)
            p2 = p1 + 1
            pieces = 4
            e1 = np.repeat(low + h * np.arange(pieces) / pieces, len(p1))
            e2 = np.repeat(low + h * (np.arange(pieces) + 1) / pieces, len(p1))
            e2[-len(p1):] = high
            p1, p2 = np.tile(p1, pieces), np.tile(p2, pieces)
            best_box = None
            for _ in range(FINAL_ROUNDS):
                if not len(e1):
                    break

                if self.cancelled and self.cancelled():
                    raise Cancelled
                t1, t2 = scaled(e1), scaled(e2)
                c1, _ = at_nodes(k, p1)
                c2, _ = at_nodes(k, p2)
                corners = np.array([np.polynomial.chebyshev.chebval(t, c, tensor=False)
                                    for t, c in ((t1, c1), (t2, c1), (t1, c2), (t2, c2))])
                n1 = np.polynomial.chebyshev.chebval(t1, norm_coefficients)
                n2 = np.polynomial.chebyshev.chebval(t2, norm_coefficients)
                energies = np.array([n1, n2, n1, n2])
                lower = (np.abs(corners) - c_error) / np.sqrt(energies + n_error)
                i, j = np.unravel_index(int(np.argmax(lower)), lower.shape)
                if lower[i, j] > self.best:
                    epsilon = (e1, e2, e1, e2)[i][j]
                    phi = (p1, p1, p2, p2)[i][j]
                    offer(k, epsilon, phi, corners[i, j], energies[i, j])
                    best_box = (epsilon, phi)
                least = np.sqrt(np.maximum(np.minimum(n1, n2) - n_error - bend * (e2 - e1) ** 2 / 8, 1e-300))
                terms = k_sigma * (e2 - e1) ** 2 / 8 + k_tau * (p2 - p1) ** 2 / 8
                upper = (np.abs(corners).max(axis=0) + c_error + terms) / least
                # A box is done once it can't beat the best by more than tol, or once its interpolation terms are
                # below tol/4: then it can't beat the best corner by more than 2·c_error + tol/4, within tol too.
                keep = (upper > self.best + self.tol) & (terms > self.tol * least / 4)
                e1, e2, p1, p2 = e1[keep], e2[keep], p1[keep], p2[keep]
                split_speed = k_sigma * (e2 - e1) ** 2 >= k_tau * (p2 - p1) ** 2
                em, pm = (e1 + e2) / 2, (p1 + p2) / 2
                e1, e2, p1, p2 = (np.concatenate((e1, np.where(split_speed, em, e1))),
                                  np.concatenate((np.where(split_speed, em, e2), e2)),
                                  np.concatenate((p1, np.where(split_speed, p1, pm))),
                                  np.concatenate((np.where(split_speed, p2, pm), p2)))
            if best_box is not None:
                self._polish(k, best_box, low, high, scaled, at_nodes, norm_coefficients, h, offer,
                             (min(clusters[k][0], clusters[k][1]) + lag_first - centre,
                              clusters[k][1] + lag_first - centre + 1))

    def _polish(self, k, start, low, high, scaled, at_nodes, norm_coefficients, h, offer, phi_range):
        """Newton's method on the model's J from the best point found, for its exact place."""
        cheb = np.polynomial.chebyshev
        derivative = cheb.chebder(norm_coefficients)

        def gradient(epsilon, phi):
            c, s = at_nodes(k, np.array([phi]))
            t = scaled(epsilon)
            value = float(cheb.chebval(t, c[:, 0]))
            d_epsilon = float(cheb.chebval(t, cheb.chebder(c[:, 0]))) * 2 / h
            d_phi = float(cheb.chebval(t, s[:, 0]))
            energy = float(cheb.chebval(t, norm_coefficients))
            d_energy = float(cheb.chebval(t, derivative)) * 2 / h
            sign = 1.0 if value > 0 else -1.0
            root = math.sqrt(max(energy, 1e-300))
            g = np.array([sign * (d_epsilon / root - value * d_energy / (2 * energy * root)), sign * d_phi / root])
            return g, value, energy

        epsilon, phi = start
        steps = np.array([h * 1e-6, 1e-6])
        for _ in range(POLISH_STEPS):
            g, value, energy = gradient(epsilon, phi)
            ge, _, _ = gradient(epsilon + steps[0], phi)
            gp, _, _ = gradient(epsilon, phi + steps[1])
            hessian = np.column_stack(((ge - g) / steps[0], (gp - g) / steps[1]))
            hessian = (hessian + hessian.T) / 2
            if not (np.linalg.eigvalsh(hessian) < 0).all():
                break
            step = -np.linalg.solve(hessian, g)
            new_epsilon = min(max(epsilon + step[0], low), high)
            new_phi = min(max(phi + step[1], phi_range[0]), phi_range[1])
            if (new_epsilon, new_phi) == (epsilon, phi):
                break
            epsilon, phi = new_epsilon, new_phi
        _, value, energy = gradient(epsilon, phi)
        offer(k, epsilon, phi, value, energy)
