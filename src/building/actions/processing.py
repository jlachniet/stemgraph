"""What each step of a build does."""

import os
from pathlib import Path

from building.plan import INFO, BuildError, Context
from document.field_values import MID_SIDE
from dsp import audio, mid_side, resampler
from strings import progress_text


def load(path: str, key: tuple, needs_resampling: bool):
    def action(ctx: Context) -> list:
        try:
            data, rate, channels = audio.read(path)
        except audio.AudioError as error:
            raise BuildError(str(error)) from None
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_LOAD.format(file=Path(path).name)) from None
        ctx.store[("raw", key[1]) if needs_resampling else key] = data
        lines = []
        if channels == 1:
            lines.append((INFO, progress_text.LOG_MONO.format(file=Path(path).name)))
        return lines
    return action


def resample(path: str, raw: tuple, key: tuple, rate: int, quality: str | None):
    """Resample from `rate` to the project's, with soxr at `quality` (see resampler.SOXR_QUALITIES), or exactly if it's
    None."""
    def action(ctx: Context) -> list:
        try:
            if quality is None:
                ctx.store[key] = resampler.resample(ctx.store[raw], rate, ctx.rate, ctx.cancelled)
            else:
                ctx.store[key] = resampler.resample_soxr(ctx.store[raw], rate, ctx.rate, quality, ctx.cancelled)
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_RESAMPLE.format(file=Path(path).name)) from None
        return []
    return action


def split(source: tuple, keys: tuple, name: str, algorithm: str):
    def action(ctx: Context) -> list:
        try:
            if algorithm == MID_SIDE:
                halves = mid_side.split_mid_side(ctx.store[source])
            else:
                halves = mid_side.split_paulus_torcoli(ctx.store[source], ctx.cancelled, ctx.rate)
            ctx.store[keys[0]], ctx.store[keys[1]] = halves
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_SPLIT.format(source=name)) from None
        return []
    return action


def invert(source: tuple, key: tuple, name: str, channels: tuple[int, ...]):
    def action(ctx: Context) -> list:
        try:
            ctx.store[key] = audio.invert(ctx.store[source], channels)
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_INVERT.format(source=name)) from None
        return []
    return action


def route(source: tuple, key: tuple, name: str, left: int | None, right: int | None):
    def action(ctx: Context) -> list:
        try:
            ctx.store[key] = audio.route_channels(ctx.store[source], left, right)
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_CHANNELS.format(source=name)) from None
        return []
    return action


def gain(source: tuple, key: tuple, name: str, db: float):
    def action(ctx: Context) -> list:
        try:
            ctx.store[key] = audio.gain(ctx.store[source], db)
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_GAIN.format(source=name)) from None
        return []
    return action


def pan(source: tuple, key: tuple, name: str, position: float):
    def action(ctx: Context) -> list:
        try:
            ctx.store[key] = audio.pan(ctx.store[source], position)
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_PAN.format(source=name)) from None
        return []
    return action


def mix(tracks: tuple, key: tuple, name: str):
    def action(ctx: Context) -> list:
        try:
            ctx.store[key] = audio.mix([ctx.store[track] for track in tracks], [False] * len(tracks))
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_MIX.format(sources=name)) from None
        return []
    return action


def subtract(source: tuple, minuses: tuple, key: tuple, name: str, minus_name: str):
    def action(ctx: Context) -> list:
        try:
            tracks = [ctx.store[source], *(ctx.store[minus] for minus in minuses)]
            ctx.store[key] = audio.mix(tracks, [False] + [True] * len(minuses))
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_SUBTRACT.format(source=name, minus=minus_name)) from None
        return []
    return action
















def remove_file(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
