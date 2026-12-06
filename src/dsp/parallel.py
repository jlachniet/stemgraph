"""Running numpy work on worker threads."""

import os
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, wait

import numpy as np

# Half the logical CPUs: the work is memory-bound, and two threads sharing a core's cache (SMT) were slower than one.
WORKERS = max(1, (os.cpu_count() or 1) // 2)
PIECES_PER_WORKER = 4  # pieces a long loop is split into per worker, so that uneven pieces still keep every one busy
ELEMENTWISE_PIECE = 1 << 16  # elements per piece when an element-wise function is spread over the workers
_pool: ThreadPoolExecutor | None = None
_pool_lock = threading.Lock()
_worker = threading.local()  # .active is True on the pool's threads


def _mark_worker() -> None:
    _worker.active = True


def parallel(function: Callable, items: Iterable) -> list:
    """[function(item) for item in items], run on worker threads. numpy lets go of the GIL in the work that
    matters here (FFTs, einsum, gathers, element-wise maths), so this uses every core.

    Each item is worked out exactly as it would be on its own, so results never depend on the number of threads:
    callers split work only where the pieces are independent and combine them in a fixed order. Called from a worker
    thread, it works through the items there, as waiting on the others from inside could leave none to run them.
    If an item raises, the rest are waited for (or dropped, if not started) and the first error is raised.
    """
    items = list(items)
    if WORKERS == 1 or len(items) <= 1 or getattr(_worker, "active", False):
        return [function(item) for item in items]
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(WORKERS, thread_name_prefix="stemgraph", initializer=_mark_worker)
    futures = [_pool.submit(function, item) for item in items]
    try:
        return [future.result() for future in futures]
    except BaseException:
        for future in futures:
            future.cancel()
        wait(futures)
        raise


def elementwise(function: Callable, values: np.ndarray) -> np.ndarray:
    """function(values) for a ufunc such as np.cos that works out each element on its own (the same bits in any
    piece, which holds for numpy's float64 cos and sin), in pieces side by side."""
    values = np.ascontiguousarray(values)
    out = np.empty_like(values, dtype=np.float64)
    flat, flat_out = values.reshape(-1), out.reshape(-1)
    parallel(lambda bounds: function(flat[bounds[0]:bounds[1]], out=flat_out[bounds[0]:bounds[1]]),
              ranges(flat.size, ELEMENTWISE_PIECE))
    return out


def ranges(count: int, unit: int, least: int = 1) -> list[tuple[int, int]]:
    """0 … count split into (start, stop) pieces for parallel, every start a multiple of `unit`, so that work done
    in blocks of `unit` from 0 keeps the same blocks. Each piece but the last has at least `least` blocks, so that
    short work isn't spread so thin that handing it out costs more than it saves."""
    blocks = -(-count // unit)
    per_piece = max(least, -(-blocks // (WORKERS * PIECES_PER_WORKER)))
    return [(start, min(start + per_piece * unit, count)) for start in range(0, count, per_piece * unit)]


_helper_pool: ThreadPoolExecutor | None = None
_helper_lock = threading.Lock()


def helper() -> ThreadPoolExecutor:
    """One thread, apart from audio's workers, for work that goes on while this thread does something else. It can
    use the workers itself."""
    global _helper_pool
    with _helper_lock:
        if _helper_pool is None:
            _helper_pool = ThreadPoolExecutor(1, thread_name_prefix="stemgraph-helper")
    return _helper_pool
