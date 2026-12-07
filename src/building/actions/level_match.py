"""The build step of a Match Level node, which gives audio the loudness of a reference."""

from building.actions.log_numbers import signed_db
from building.plan import INFO, WARNING, BuildError, Context
from dsp.loudness import integrated_loudness
from strings import progress_text


def match_loudness(source: tuple, reference: tuple, key: tuple, name: str, reference_name: str):
    """Scale source to have the integrated loudness of reference (see dsp.loudness). They needn't be alike or lined
    up."""
    def action(ctx: Context) -> list:
        x = ctx.store[source]
        try:
            loudness = integrated_loudness(x, ctx.rate, ctx.cancelled)
            target = integrated_loudness(ctx.store[reference], ctx.rate, ctx.cancelled)
            if loudness is None or target is None:
                ctx.store[key] = x
                return [(WARNING, progress_text.LOG_EITHER_SILENT.format(source=name, reference=reference_name))]
            gain = target - loudness
            ctx.store[key] = x * 10 ** (gain / 20)
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_MATCH.format(source=name)) from None
        lufs = f"{target:.1f}".replace("-", "−")
        return [(INFO, progress_text.LOG_LOUDNESS_MATCH.format(
            source=name, gain=signed_db(gain, 2), reference=reference_name, loudness=lufs))]
    return action
