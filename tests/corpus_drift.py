"""Checks fast drift alignment against the test corpus (see AGENTS.md for where to unpack it).

Each case takes a stem, or a submix of several of a song's stems, plays it at a known speed with soxr, maybe trims
its start, and aligns it to the song's mix. The truth is the same stem or submix aligned without the change of speed
(by find_speed_and_offset_fast itself), composed with the known change. The error is the largest difference between
the recovered frame mapping and the truth over the input's content, as a phase at the input's RMS frequency: what
limits how deep it nulls. A case passes if that's within TOLERANCE radians (−40 dB), is wrong if it's beyond WRONG
radians while claiming to be confident, and warned if it says it couldn't measure the drift.

    python tests/corpus_drift.py [--quick] [--xc] [--submixes N] [--songs N] [--out results.json]

pytest doesn't collect this file: it takes from minutes (--quick) to hours.
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from alignment.drift import drift, geometry
from alignment.fast_drift import fast_drift, windows
from dsp import audio

CORPUS = Path(__file__).resolve().parent / "corpus" / "stemgraph-test-corpus"
TOLERANCE = 0.01  # radians at the input's RMS frequency: null-grade, −40 dB
WRONG = 0.5       # radians: further out than this while confident is a wrong answer
PPM = (1000, 300, 100, 20, 2)  # speed changes tried, each with a random sign
TRIM_SECONDS = 3.0  # at most this much is cut from the start of half the cases
CONTENT_WINDOW = 4096
STILL = 0.05  # frames of drift over a stem below which its own alignment counts as without drift


def mapping(frames: int, speed: float, lag: float):
    """Where frame k of a file of `frames` frames lands under (speed, lag) about drift_geometry's pivot."""
    pivot, _, _ = geometry.drift_geometry(frames)
    return lambda k: pivot + lag + (k - pivot) / speed


def content(x: np.ndarray) -> tuple[int, int]:
    """The first and last frame of x's loud enough windows, as fast_drift counts them."""
    active = windows.active_windows(windows.energies(x, CONTENT_WINDOW))
    if not len(active):
        return 0, len(x) - 1
    return int(active[0]) * CONTENT_WINDOW, min(int(active[-1] + 1) * CONTENT_WINDOW, len(x)) - 1


def still(speed: float, frames: int) -> bool:
    """Whether a speed moves the ends of a file of `frames` frames by less than STILL frames."""
    return abs(1 / speed - 1) * frames / 2 < STILL


def run(x, b, phat):
    start = time.perf_counter()
    *result, reason = fast_drift.estimate(x, b, phat, None)
    return result, time.perf_counter() - start, reason


def songs(limit: int | None):
    manifest = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
    entries = manifest["songs"] if isinstance(manifest, dict) else manifest
    found = [entry for entry in entries if any(f["role"] == "mix" for f in entry["files"])]
    return found[:limit] if limit else found


def mix_of(stems: list[np.ndarray]) -> np.ndarray:
    out = np.zeros((max(len(s) for s in stems), 2))
    for s in stems:
        out[:len(s)] += s
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="one stem per song, one speed")
    parser.add_argument("--xc", action="store_true", help="plain cross-correlation rather than GCC-PHAT")
    parser.add_argument("--submixes", type=int, default=1, help="random submixes per song")
    parser.add_argument("--songs", type=int, default=None)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", type=str, default=None)
    args = parser.parse_args()
    if not CORPUS.exists():
        print(f"No corpus at {CORPUS}; see AGENTS.md.")
        return
    rng = random.Random(args.seed)
    phat = not args.xc
    results = []
    counts = {"pass": 0, "imprecise": 0, "warned": 0, "wrong": 0}
    for song in songs(args.songs):
        files = song["files"]
        mix_file = next(f for f in files if f["role"] == "mix")
        stem_files = [f for f in files if f["role"] == "stem"]
        b, rate, _ = audio.read(str(CORPUS / mix_file["path"]))
        stems = []
        for f in stem_files:
            s, stem_rate, _ = audio.read(str(CORPUS / f["path"]))
            if stem_rate == rate:
                stems.append((Path(f["path"]).stem, s))
        if not stems:
            continue
        # Every stem's own alignment, without a change of speed: submixes are made only of stems that line up with
        # the mix at the same lag, as some songs' stems were exported from different starting points.
        bases = [run(s, b, phat) for _, s in stems]
        cases = []
        if args.quick:
            i = rng.randrange(len(stems))
            cases.append(("stem", stems[i][0], stems[i][1], bases[i]))
        else:
            cases += [("stem", name, s, base) for (name, s), base in zip(stems, bases, strict=True)]
        groups = {}
        for i, ((speed, lag, sign, sure), _, _) in enumerate(bases):
            if sure and still(speed, len(stems[i][1])) and sign != 0:
                groups.setdefault(round(lag * 20), []).append(i)
        group = max(groups.values(), key=len, default=[])
        if len(group) >= 2:
            for _ in range(args.submixes):
                k = rng.randrange(2, len(group) + 1) if len(group) > 2 else 2
                chosen = sorted(rng.sample(group, k))
                s = mix_of([stems[i][1] for i in chosen])
                cases.append((f"submix{k}/{len(stems)}", "+".join(stems[i][0] for i in chosen), s, run(s, b, phat)))
        for kind, name, s, base_result in cases:
            (base_speed, base_lag, base_sign, base_sure), base_time, base_reason = base_result
            base = mapping(len(s), base_speed, base_lag)
            omega = fast_drift.rms_frequency(s)
            record = {"song": song["folder"], "kind": kind, "name": name, "rate": rate, "frames": len(s),
                      "base": [base_speed, base_lag, base_sign, base_sure, base_time]}
            if base_sign == 0:
                record["outcome"] = "nothing"
                results.append(record)
                print(f"{song['folder'][:40]:40} {kind:12} {name[:30]:30} nothing in common")
                continue
            ppms = [rng.choice(PPM)] if args.quick else rng.sample(PPM, 2)
            for ppm in ppms:
                epsilon = ppm * 1e-6 * rng.choice((-1, 1))
                kappa = 1 + epsilon
                trim = rng.randrange(int(TRIM_SECONDS * rate)) if rng.random() < 0.5 else 0
                x = drift.speed_soxr(s, kappa, "VHQ")[trim:]  # x's frame j is s's frame κ·(j + trim)
                (speed, lag, sign, sure), elapsed, reason = run(x, b, phat)
                got = mapping(len(x), speed, lag)
                low, high = content(x)
                frames_off = max(abs(got(j) - base(kappa * (j + trim))) for j in (low, high))
                error = frames_off * omega
                if not sure:
                    outcome = "warned"
                elif error <= TOLERANCE:
                    outcome = "pass"
                elif error <= WRONG:
                    outcome = "imprecise"
                else:
                    outcome = "wrong"
                counts[outcome] += 1
                results.append({**record, "ppm": epsilon * 1e6, "trim": trim, "speed": speed, "lag": lag,
                                "sign": sign, "confident": sure, "error": error, "frames_off": frames_off,
                                "omega": omega, "time": elapsed, "outcome": outcome, "reason": reason,
                                "base_reason": base_reason})
                print(f"{song['folder'][:40]:40} {kind:12} {name[:24]:24} {epsilon * 1e6:+7.0f} ppm "
                      f"{outcome:9} err {error:8.4f} rad {frames_off:9.4f} fr {elapsed:5.1f} s  {reason}"
                      + ("" if base_sure and still(base_speed, len(s))
                         else f"  (base {base_speed - 1:+.2e}: {base_reason})"),
                      flush=True)
    total = sum(counts.values())
    times = [r["time"] for r in results if "time" in r]
    print(f"\n{total} cases: " + ", ".join(f"{v} {k}" for k, v in counts.items()))
    if times:
        print(f"time: median {np.median(times):.1f} s, max {max(times):.1f} s")
    if args.out:
        Path(args.out).write_text(json.dumps(results, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
