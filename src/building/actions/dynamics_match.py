"""The build step of a Match Dynamics node, which gives audio the limiting and clipping of a reference."""

from building.actions.log_numbers import signed_db
from building.plan import INFO, WARNING, BuildError, Context
from dsp.dynamics import match as dynamics
from dsp.dynamics.match import DynamicsReport
from strings import progress_text


def match_dynamics(source: tuple, reference: tuple, key: tuple, name: str, reference_name: str):
    """Drive, limit and clip source so that its peaks behave like reference's (see dsp.dynamics.match)."""
    def action(ctx: Context) -> list:
        try:
            y, report = dynamics.match_dynamics(ctx.store[source], ctx.store[reference], ctx.rate, ctx.cancelled)
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_DYNAMICS_MATCH.format(source=name)) from None
        ctx.store[key] = y
        if report is None:
            return [(WARNING, progress_text.LOG_EITHER_SILENT.format(source=name, reference=reference_name))]
        return [(INFO, _line(report, name, reference_name))]
    return action


def _line(report: DynamicsReport, name: str, reference_name: str) -> str:
    if not report.limited:
        return progress_text.LOG_DYNAMICS_UNLIMITED.format(source=name, reference=reference_name,
                                                           gain=signed_db(report.drive_db, 1))
    return progress_text.LOG_DYNAMICS_MATCH.format(
        source=name, reference=reference_name, drive=signed_db(report.drive_db, 1),
        ceiling=signed_db(report.ceiling_db, 1), limit=f"{report.limit_db:.1f}", clip=f"{report.clip_db:.1f}",
        loudness=signed_db(report.loudness_db, 1))
