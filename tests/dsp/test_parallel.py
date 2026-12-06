import numpy as np

from dsp import parallel


def test_elementwise_matches_the_whole_array_exactly():
    angles = np.random.default_rng(0).uniform(-1e3, 1e3, 1_000_003)
    assert parallel.elementwise(np.sin, angles).tobytes() == np.sin(angles).tobytes()


def test_parallel_called_from_a_worker_runs_there():
    assert parallel.parallel(lambda i: parallel.parallel(lambda j: i * j, range(3)), range(4)) == [
        [i * j for j in range(3)] for i in range(4)]
