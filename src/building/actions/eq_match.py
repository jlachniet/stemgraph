"""The build step of a Match EQ node, which gives audio the long-term spectrum of a reference."""

from building.plan import INFO, WARNING, BuildError, Context
from dsp.eq import match as eq
from dsp.eq.match import EqReport, EqSettings
from strings import progress_text

COHERENCE_WARNING = 0.5  # below this, too little of the two lines up for the phase match to mean much


def match_eq(source: tuple, reference: tuple, key: tuple, name: str, reference_name: str, settings: EqSettings):
    """Filter source to have the spectrum of reference (see dsp.eq.match.match_eq)."""
    def action(ctx: Context) -> list:
        try:
            y, report = eq.match_eq(ctx.store[source], ctx.store[reference], settings, ctx.rate, ctx.cancelled)
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_EQ_MATCH.format(source=name)) from None
        ctx.store[key] = y
        if report is None:
            return [(WARNING, progress_text.LOG_EQ_SILENT.format(source=name, reference=reference_name))]
        return _lines(report, name, reference_name, settings)
    return action


def _lines(report: EqReport, name: str, reference_name: str, settings: EqSettings) -> list:
    gain = _signed(report.gain_db, 2)
    boost, cut = _signed(report.boost_db, 1), _signed(report.cut_db, 1)
    if boost == cut == "0":
        lines = [(INFO, progress_text.LOG_EQ_MATCH_FLAT.format(source=name, gain=gain, reference=reference_name))]
    else:
        lines = [(INFO, progress_text.LOG_EQ_MATCH.format(
            source=name, reference=reference_name, gain=gain, boost=boost, boost_at=_frequency(report.boost_hz),
            cut=cut, cut_at=_frequency(report.cut_hz)))]
    if report.limited:
        limit = _signed(settings.max_boost, 0)
        lines.append((INFO, progress_text.LOG_EQ_LIMITED.format(limit=limit, source=name, reference=reference_name)))
    if report.coherence is not None and report.coherence < COHERENCE_WARNING:
        lines.append((WARNING, progress_text.LOG_EQ_UNALIGNED.format(source=name, reference=reference_name)))
    return lines


def _signed(db: float, places: int) -> str:
    """A level change as the log writes it: "+1.20", "−3.4", or "0" if it rounds to nothing."""
    return (f"{db:+.{places}f}" if round(db, places) else "0").replace("-", "−")


def _frequency(hz: float) -> str:
    """A frequency as the log writes it: "60 Hz", "9.2 kHz", "16 kHz"."""
    if round(hz) < 1000:
        return progress_text.FREQUENCY_HZ.format(hz=round(hz))
    return progress_text.FREQUENCY_KHZ.format(khz=f"{hz / 1000:.1f}".removesuffix(".0"))
