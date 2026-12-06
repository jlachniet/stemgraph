"""The build steps that send audio to MVSEP and load the stems it returns."""

import os
import tempfile

import soundfile

from building.actions.processing import remove_file
from building.plan import BuildError, Context, SeparateNode
from building.recipes import measured_frames
from building.separate_checks import too_large
from dsp import audio, resampler
from separation.mvsep import models
from separation.mvsep.models import request_options
from separation.remote.jobs import Job
from strings import file_text, progress_text


def submit(source: tuple, separate: SeparateNode, name: str, labels: dict[str, str]):
    """Write the audio to separate to a temporary WAV and queue it to be sent to MVSEP, unless it would cost more
    than the user confirmed. It was confirmed at the longest it could be (see Recipes.frames), which it can pass
    only if a separation before it returned stems longer than what was sent, or a fast drift search moved audio
    further than its stages' reach (see fast_drift.longest_aligned)."""
    def action(ctx: Context) -> list:
        samples = ctx.store[source]
        model, chosen = separate.model, separate.chosen
        seconds = len(samples) / ctx.rate
        problem = too_large(name, len(samples), ctx.rate)
        if problem:
            raise BuildError(problem)
        credits = models.credits(model, chosen, seconds)
        if credits > separate.credits:
            measured_frames[separate.key] = len(samples)
            raise BuildError(progress_text.SEPARATE_LONGER_THAN_CONFIRMED.format(
                source=name, credits=credits, confirmed=separate.credits))
        try:
            fd, temp = tempfile.mkstemp(prefix="stemgraph-", suffix=".wav")
            os.close(fd)
        except OSError as error:
            reason = error.strerror or error
            raise BuildError(progress_text.CANT_WRITE_TEMP.format(source=name, reason=reason)) from None
        try:
            audio.write_wav(temp, audio.to_float32(samples), ctx.rate)
        except OSError as error:
            remove_file(temp)
            reason = error.strerror or error
            raise BuildError(progress_text.CANT_WRITE_TEMP.format(source=name, reason=reason)) from None
        except BaseException:
            remove_file(temp)
            raise
        ctx.runner.upload(Job(
            separate.key, name, model.id, model.name, request_options(model, chosen), labels, wav=temp))
        return []
    return action


def resume(separate: SeparateNode, name: str, labels: dict[str, str]):
    """Pick up the job an earlier build started for this separation, which MVSEP may still be working on."""
    def action(ctx: Context) -> list:
        model, chosen = separate.model, separate.chosen
        ctx.runner.resume(Job(separate.key, name, model.id, model.name, request_options(model, chosen),
                                     labels, hash=separate.pending, evicted=separate.evicted))
        return []
    return action


def collect(node_id: int, separate: SeparateNode, wanted: list, name: str, quality: str | None):
    """Wait for a separation (or find it saved), then load the stems `wanted` as (output index, output key,
    label), resampled to the project's rate."""
    def action(ctx: Context) -> list:
        if separate.cached:
            separation = ctx.cache.get(separate.key)
            if separation is None:
                raise BuildError(progress_text.SEPARATION_MISSING.format(source=name))
        else:
            separation = ctx.runner.wait(separate.key)
        for index, output, label in wanted:
            if output not in separation.outputs:
                raise BuildError(progress_text.SEPARATION_OUTPUT_MISSING.format(
                    source=name, output=label, outputs=", ".join(separation.outputs.values())))
            try:
                # Always the stored stem, never what MVSEP sent: the same audio however long ago it was made.
                samples, rate = ctx.cache.read(separate.key, output)
                if not len(samples):
                    raise audio.AudioError(file_text.AUDIO_UNREADABLE.format(file=f"{output}.flac"))
                samples = audio.stereo(samples, f"{output}.flac")
                if rate != ctx.rate:
                    if quality is None:
                        samples = resampler.resample(samples, rate, ctx.rate, ctx.cancelled)
                    else:
                        samples = resampler.resample_soxr(samples, rate, ctx.rate, quality, ctx.cancelled)
            except audio.AudioError as error:
                raise BuildError(str(error)) from None
            except (OSError, KeyError, soundfile.LibsndfileError, RuntimeError):  # gone from the store, or damaged
                raise BuildError(progress_text.SEPARATION_MISSING.format(source=name)) from None
            except MemoryError:
                raise BuildError(progress_text.NO_MEMORY_COLLECT.format(source=name)) from None
            ctx.store[("node", node_id, index)] = samples
        return []
    return action
