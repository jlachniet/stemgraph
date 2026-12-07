"""The build steps that send audio to MVSEP and load the stems it returns."""

import os
import tempfile

import soundfile

from building.actions.processing import remove_file
from building.mvsep_checks import too_large
from building.plan import BuildError, Context, MvsepNode
from building.recipes import audio_key, measured_frames
from dsp import audio, resampler
from mvsep.api import models
from mvsep.api.models import request_options
from mvsep.remote.jobs import Job
from strings import file_text, progress_text


def submit(source: tuple, mvsep_node: MvsepNode, name: str, labels: dict[str, str]):
    """Write the audio to process to a temporary WAV and queue it to be sent to MVSEP, unless it would cost more
    than the user confirmed. It was confirmed at the longest it could be (see Recipes.frames), which it can pass
    only if an MVSEP job before it returned stems longer than what was sent, or a fast drift search moved audio
    further than its stages' reach (see fast_drift.longest_aligned).

    Nothing is sent if a job sent the same audio before, in this build or an earlier one, whatever made it: its
    result is used instead (see MvsepRunner.reuse)."""
    def action(ctx: Context) -> list:
        samples = audio.to_float32(ctx.store[source])
        model, chosen = mvsep_node.model, mvsep_node.chosen
        job = Job(mvsep_node.key, name, model.id, model.name, request_options(model, chosen), labels,
                  audio=audio_key(model.id, chosen, ctx.rate, samples))
        if ctx.runner.reuse(job):
            return []
        seconds = len(samples) / ctx.rate
        problem = too_large(name, len(samples), ctx.rate)
        if problem:
            raise BuildError(problem)
        credits = models.credits(model, chosen, seconds)
        if credits > mvsep_node.credits:
            measured_frames[mvsep_node.key] = len(samples)
            raise BuildError(progress_text.MVSEP_LONGER_THAN_CONFIRMED.format(
                source=name, credits=credits, confirmed=mvsep_node.credits))
        try:
            fd, temp = tempfile.mkstemp(prefix="stemgraph-", suffix=".wav")
            os.close(fd)
        except OSError as error:
            reason = error.strerror or error
            raise BuildError(progress_text.CANT_WRITE_TEMP.format(source=name, reason=reason)) from None
        try:
            audio.write_wav(temp, samples, ctx.rate)
        except OSError as error:
            remove_file(temp)
            reason = error.strerror or error
            raise BuildError(progress_text.CANT_WRITE_TEMP.format(source=name, reason=reason)) from None
        except BaseException:
            remove_file(temp)
            raise
        job.wav = temp
        ctx.runner.upload(job)
        return []
    return action


def resume(mvsep_node: MvsepNode, name: str, labels: dict[str, str]):
    """Pick up the job an earlier build started for this node, which MVSEP may still be working on."""
    def action(ctx: Context) -> list:
        model, chosen = mvsep_node.model, mvsep_node.chosen
        ctx.runner.resume(Job(mvsep_node.key, name, model.id, model.name, request_options(model, chosen),
                              labels, hash=mvsep_node.pending, evicted=mvsep_node.evicted))
        return []
    return action


def collect(node_id: int, mvsep_node: MvsepNode, wanted: list, name: str, quality: str | None):
    """Wait for a result (or find it saved), then load the stems `wanted` as (output index, output key,
    label), resampled to the project's rate."""
    def action(ctx: Context) -> list:
        if mvsep_node.cached:
            result = ctx.cache.get(mvsep_node.key)
            if result is None:
                raise BuildError(progress_text.MVSEP_RESULT_MISSING.format(source=name))
        else:
            result = ctx.runner.wait(mvsep_node.key)
        for index, output, label in wanted:
            if output not in result.outputs:
                raise BuildError(progress_text.MVSEP_OUTPUT_MISSING.format(
                    source=name, output=label, outputs=", ".join(result.outputs.values())))
            try:
                # Always the stored stem, never what MVSEP sent: the same audio however long ago it was made.
                samples, rate = ctx.cache.read(result.key, output)  # maybe another key's (see MvsepRunner.reuse)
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
                raise BuildError(progress_text.MVSEP_RESULT_MISSING.format(source=name)) from None
            except MemoryError:
                raise BuildError(progress_text.NO_MEMORY_COLLECT.format(source=name)) from None
            ctx.store[("node", node_id, index)] = samples
        return []
    return action
