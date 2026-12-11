"""Checks finding cuts against the test corpus (see AGENTS.md for where to unpack it).

Each case takes a stem of a song and aligns it to the song's mix the way Match Stems to Mix does with Find cuts on:
one offset, then the cuts. A clean case leaves the stem as it is, so any cut found is a false one, unless the stem
really was edited, which the line printed for it lets you check by ear. A cut case moves the stem from a random
frame on by a known amount: later (the stem gains a copy of what came just before, to be cut out) or earlier (the
stem loses audio, to be filled with silence), by anything from 1/192000 s to the longest cut looked for, where
the stem has sound on both sides. It's found if exactly one cut comes back with the offset it should, near where it
should be.

    python tests/corpus_cuts.py [--quick] [--xc] [--whole] [--songs N] [--out results.json]

pytest doesn't collect this file: it takes from about an hour (--quick) to many.
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from alignment.cuts.cuts import find_cuts
from alignment.cuts.limits import EDGE, MAX_CUT, MIN_GAP
from alignment.lag.search import find_offset, shift
from dsp import audio

CORPUS = Path(__file__).resolve().parent / "corpus" / "stemgraph-test-corpus"
SIZES = (1 / 192000, 1 / 44100, 7 / 44100, 0.002, 0.05, 0.5, MAX_CUT)  # seconds moved by, each with a random sign
WHOLE_TOLERANCE = 0.0   # frames of offset error allowed in whole-sample mode
SUB_TOLERANCE = 0.05    # and in sub-sample mode, or this share of the move if that's more
NEAR = 0.05             # seconds from where it was made within which a cut counts as found, beyond the move itself
LOUD = 0.1              # how loud the stem must be on each side of a cut, against its average, for it to be made there


def songs(limit: int | None) -> list[dict]:
    manifest = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
    entries = manifest["songs"] if isinstance(manifest, dict) else manifest
    found = [entry for entry in entries if any(f["role"] == "mix" for f in entry["files"])]
    return found[:limit] if limit else found


def stems_of(song: dict) -> tuple[np.ndarray, int, list[tuple[str, np.ndarray]]]:
    """The song's mix, its rate and its stems at that rate, by name."""
    mix_file = next(f for f in song["files"] if f["role"] == "mix")
    b, rate, _ = audio.read(str(CORPUS / mix_file["path"]))
    stems = []
    for f in song["files"]:
        if f["role"] == "stem":
            s, stem_rate, _ = audio.read(str(CORPUS / f["path"]))
            if stem_rate == rate:
                stems.append((Path(f["path"]).stem, s))
    return b, rate, stems


def aligned(s: np.ndarray, b: np.ndarray, rate: int, phat: bool, subsample: bool):
    """(lag, sign, cuts, seconds): s aligned to b as the build does, each cut as (mix frame, lag from there on)."""
    start = time.perf_counter()
    lag, sign = find_offset(s, b, phat, None, subsample)
    first, cuts = find_cuts(shift(s, lag), b, rate, phat, subsample, sign)
    return lag + first, sign, [(position, lag + offset) for position, offset in cuts], time.perf_counter() - start


def cut_at(s: np.ndarray, rate: int, rng: random.Random) -> int | None:
    """A random frame of s far enough from its ends, where the second before and the second after it are both loud
    enough to be heard, so that a cut there could be found at all; or None."""
    margin = round((EDGE + MIN_GAP) * rate)
    if len(s) <= 2 * margin:
        return None
    average = np.mean(s ** 2)
    for _ in range(50):
        at = rng.randrange(margin, len(s) - margin)
        if min(np.mean(s[at - rate:at] ** 2), np.mean(s[at:at + rate] ** 2)) >= LOUD * average:
            return at
    return None


def moved(s: np.ndarray, at: int, by: float) -> np.ndarray:
    """s with everything from frame `at` on moved `by` frames later, at the same length."""
    later = shift(s, by)
    out = np.zeros_like(s)
    out[:at] = s[:at]
    tail = later[at:len(s)]
    out[at:at + len(tail)] = tail
    return out


def outcome(cuts: list, lag: float, at_mix: float, by: float, rate: int, subsample: bool) -> str:
    """Whether the one cut that should be there was found."""
    if not cuts:
        return "missed"
    if len(cuts) > 1:
        return "extra"
    position, after = cuts[0]
    tolerance = max(SUB_TOLERANCE, abs(by) * SUB_TOLERANCE) if subsample else WHOLE_TOLERANCE
    if abs(after - (lag - by)) > tolerance + 1e-9:
        return "wrong offset"
    return "found" if abs(position - at_mix) <= NEAR * rate + abs(by) else "wrong place"


def clean_case(name, s, b, rate, args) -> dict:
    lag, sign, cuts, elapsed = aligned(s, b, rate, not args.xc, not args.whole)
    result = "nothing" if sign == 0 else "clean" if not cuts else "false"
    print(f"  {name[:30]:30} clean          {result:12} {elapsed:6.1f} s"
          + "".join(f"  cut at {position / rate:.3f} s by {after - lag:+.3f} fr" for position, after in cuts),
          flush=True)
    return {"name": name, "kind": "clean", "lag": lag, "sign": sign, "cuts": cuts, "time": elapsed, "outcome": result}


def cut_case(name, s, b, rate, base_lag, args, rng) -> dict | None:
    at = cut_at(s, rate, rng)
    if at is None:
        return None
    size = rng.choice([size for size in SIZES if not args.whole or size * rate >= 1])
    by = size * rate * rng.choice((-1, 1))
    by = float(round(by)) if args.whole else by
    lag, _, cuts, elapsed = aligned(moved(s, at, by), b, rate, not args.xc, not args.whole)
    result = outcome(cuts, base_lag, at + base_lag, by, rate, not args.whole)
    found = "".join(f"  at {(position - at - base_lag) / rate:+.3f} s by {after - base_lag:+.3f} fr"
                    for position, after in cuts)
    print(f"  {name[:30]:30} {-by:+13.3f} fr {result:12} {elapsed:6.1f} s{found}", flush=True)
    return {"name": name, "kind": "cut", "at": at, "by": by, "lag": lag, "cuts": cuts, "time": elapsed,
            "outcome": result}


def song_cases(song: dict, args) -> list[dict]:
    rng = random.Random(f"{args.seed} {song['folder']}")  # each song's cases the same whatever came before
    b, rate, stems = stems_of(song)
    if args.quick and stems:
        stems = [rng.choice(stems)]
    print(song["folder"], flush=True)
    records = []
    for name, s in stems:
        clean = clean_case(name, s, b, rate, args)
        records.append({**clean, "song": song["folder"], "rate": rate})
        cut = cut_case(name, s, b, rate, clean["lag"], args, rng) if clean["outcome"] != "nothing" else None
        if cut:
            records.append({**cut, "song": song["folder"], "rate": rate})
    return records


def summary(results: list[dict]) -> None:
    times = [r["time"] for r in results]
    for kind in ("clean", "cut"):
        counts = {}
        for r in results:
            if r["kind"] == kind:
                counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
        print(f"{kind}: " + ", ".join(f"{count} {name}" for name, count in sorted(counts.items())))
    by_size = {}
    for r in results:
        if r["kind"] == "cut":
            size = by_size.setdefault(f"{abs(r['by']) / r['rate']:.6f} s", [0, 0])
            size[0] += r["outcome"] == "found"
            size[1] += 1
    for size, (found, total) in sorted(by_size.items()):
        print(f"  {size}: {found}/{total} found")
    if times:
        print(f"time: median {np.median(times):.1f} s, max {max(times):.1f} s")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="one stem per song")
    parser.add_argument("--xc", action="store_true", help="plain cross-correlation rather than GCC-PHAT")
    parser.add_argument("--whole", action="store_true", help="whole-sample offsets and cuts")
    parser.add_argument("--songs", type=int, default=None)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", type=str, default=None)
    args = parser.parse_args()
    if not CORPUS.exists():
        print(f"No corpus at {CORPUS}; see AGENTS.md.")
        return
    results = [record for song in songs(args.songs) for record in song_cases(song, args)]
    summary(results)
    if args.out:
        Path(args.out).write_text(json.dumps(results, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
