"""The build steps that write the export files: preparing each Output's audio, checking levels, and encoding."""

import os
import tempfile

from building.actions.processing import remove_file
from building.plan import INFO, WARNING, BuildError, Context
from document.field_values import level_value
from dsp import audio, formats, resampler
from strings import progress_text


def _temp_file(ctx: Context, file_name: str) -> str:
    """A new temporary file in the export folder, for the file `file_name`, so that renaming it into place is
    quick. Raises BuildError if it can't be made."""
    try:
        fd, temp = tempfile.mkstemp(prefix=".stemgraph-", suffix=".tmp", dir=ctx.folder)
        os.close(fd)
    except OSError as error:
        raise BuildError(progress_text.CANT_WRITE_FILE.format(file=file_name, reason=error.strerror or error)) from None
    return temp


def prepare(key: tuple, file_name: str, rate: int, quality: str | None):
    """Write an Output's audio as a temporary float WAV at `rate` (resampled from the project's rate if it differs,
    with soxr at `quality` or exactly for None), noting its peak."""
    def action(ctx: Context) -> list:
        try:
            samples = ctx.store[key]
            if rate != ctx.rate:
                if quality is None:
                    samples = resampler.resample(samples, ctx.rate, rate, ctx.cancelled)
                else:
                    samples = resampler.resample_soxr(samples, ctx.rate, rate, quality, ctx.cancelled)
            samples = audio.to_float32(samples)
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_WRITE.format(file=file_name)) from None
        temp = ctx.prepared[file_name] = _temp_file(ctx, file_name)
        try:
            audio.write_wav(temp, samples, rate)
        except OSError as error:
            reason = error.strerror or error
            raise BuildError(progress_text.CANT_WRITE_FILE.format(file=file_name, reason=reason)) from None
        ctx.peaks[file_name] = audio.peak_dbfs(samples)
        return []
    return action


def _listed(files: list[str]) -> str:
    """Files named in a log line: "Vocals.wav", "Vocals.wav and Drums.wav", "3 files"."""
    if len(files) == 1:
        return files[0]
    if len(files) == 2:
        return progress_text.FILES_TWO.format(first=files[0], second=files[1])
    return progress_text.FILES_COUNT.format(count=len(files))


def levels(files: list[str], floating: bool):
    """If any file would peak above 0 dBFS, ask how far to turn every file down (see Context.choose_gain)."""
    def action(ctx: Context) -> list:
        loud = [(file_name, ctx.peaks[file_name]) for file_name in files if ctx.peaks[file_name] > 0]
        if not loud:
            return []
        gain = ctx.choose_gain(loud)
        if gain is None:
            raise audio.Cancelled
        ctx.gain = max(0.0, gain)
        lines = []
        if ctx.gain:
            lines.append((INFO, progress_text.LOG_TURNED_DOWN.format(db=level_value(ctx.gain) or "0")))
        still = [file_name for file_name, peak in loud if peak - ctx.gain > 0]
        if still:
            text = progress_text.LOG_LEFT_LOUD if floating else progress_text.LOG_LEFT_CLIPPING
            lines.append((WARNING, text.format(files=_listed(still))))
        return lines
    return action


def encode(file_name: str, export: formats.Export, rate: int):
    """Write a prepared file in the export format, turned down as the levels step decided."""
    def action(ctx: Context) -> list:
        prepared = ctx.prepared[file_name]
        if export.floating and not ctx.gain:  # already as it should be
            ctx.temps[file_name] = ctx.prepared.pop(file_name)
            return []
        temp = ctx.temps[file_name] = _temp_file(ctx, file_name)
        try:
            samples, _, _ = audio.read(prepared, file_name)
            if ctx.gain:
                samples *= 10 ** (-ctx.gain / 20)
            formats.write(temp, samples, rate, export)
        except audio.AudioError as error:
            raise BuildError(progress_text.CANT_ENCODE.format(file=file_name, reason=error)) from None
        except OSError as error:
            reason = error.strerror or error
            raise BuildError(progress_text.CANT_WRITE_FILE.format(file=file_name, reason=reason)) from None
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_WRITE.format(file=file_name)) from None
        remove_file(ctx.prepared.pop(file_name))
        return []
    return action
