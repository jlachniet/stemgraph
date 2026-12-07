"""Numbers as the build log writes them."""


def signed_db(db: float, places: int) -> str:
    """A level change: "+1.20", "−3.4", or "0" if it rounds to nothing."""
    return (f"{db:+.{places}f}" if round(db, places) else "0").replace("-", "−")
