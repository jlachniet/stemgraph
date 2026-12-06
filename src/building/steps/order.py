"""The order a build's steps run in: each once the steps it needs have, the most urgent first. No Qt."""

import heapq
from collections import Counter

from building.plan import COLLECT, SUBMIT, Step


def dependencies(steps: list[Step]) -> tuple[list[set[int]], list[list[int]]]:
    """For each step, the steps it needs, and the steps that need it, by index."""
    producer = {key: index for index, step in enumerate(steps) for key in step.makes}
    needs = [{producer[key] for key in step.uses if key in producer} for step in steps]
    needed_by: list[list[int]] = [[] for _ in steps]
    for index, found in enumerate(needs):
        for other in found:
            needed_by[other].append(index)
    return needs, needed_by


def priorities(steps: list[Step], needs: list[set[int]], needed_by: list[list[int]]) -> list[tuple[int, int]]:
    """How urgent each step is, most urgent lowest. MVSEP is nearly always the slowest part of a build, and the one
    most likely to fail, so separations start as early as they can: first what sends audio to MVSEP (and the steps
    it needs), then local work that doesn't need a separation, then waiting for separations and what needs them.
    Within each, waiting for MVSEP comes after anything that can run at once."""
    def closure(start: list[int], links: list) -> set[int]:
        found, stack = set(), list(start)
        while stack:
            index = stack.pop()
            if index not in found:
                found.add(index)
                stack.extend(links[index])
        return found

    early = closure([i for i, step in enumerate(steps) if step.kind == SUBMIT], needs)
    late = closure([i for i, step in enumerate(steps) if step.kind == COLLECT], needed_by)
    tier = [0 if i in early else 2 if i in late else 1 for i in range(len(steps))]
    return [(tier[i], int(step.waits_for is not None)) for i, step in enumerate(steps)]


def prioritised(steps: list[Step]) -> list[Step]:
    """The steps in the order a build expects to run them (see priorities): a step always comes after those it
    needs; otherwise steps keep their order. A build may still run steps that wait for MVSEP in another order, as
    their results arrive (see building/run.py)."""
    needs, needed_by = dependencies(steps)
    priority = priorities(steps, needs, needed_by)
    waiting = [len(found) for found in needs]
    ready = [(*priority[i], i) for i in range(len(steps)) if not waiting[i]]
    heapq.heapify(ready)
    ordered = []
    while ready:
        *_, index = heapq.heappop(ready)
        ordered.append(steps[index])
        for other in needed_by[index]:
            waiting[other] -= 1
            if not waiting[other]:
                heapq.heappush(ready, (*priority[other], other))
    return ordered


class StepQueue:
    """A running build's steps that are left, and which of them can run."""

    def __init__(self, steps: list[Step]) -> None:
        self.steps = steps
        needs, self._needed_by = dependencies(steps)
        self._priority = priorities(steps, needs, self._needed_by)
        self._waiting = [len(found) for found in needs]
        self._ready = {index for index in range(len(steps)) if not self._waiting[index]}
        self._readers = Counter(key for step in steps for key in step.uses)  # steps yet to run that read each result

    def most_urgent(self) -> int:
        """The most urgent step that can run."""
        return min(self._ready, key=lambda index: (self._priority[index], index))

    def as_urgent(self, index: int) -> list[int]:
        """The steps that can run and are as urgent as this one, itself included."""
        return sorted(other for other in self._ready if self._priority[other] == self._priority[index])

    def finished(self, index: int, store: dict) -> None:
        """Mark a step done: drop from `store` the results no step left reads, and make ready the steps that were
        waiting only for it."""
        self._ready.discard(index)
        for key in self.steps[index].uses:
            self._readers[key] -= 1
            if not self._readers[key]:
                store.pop(key, None)
        for other in self._needed_by[index]:
            self._waiting[other] -= 1
            if not self._waiting[other]:
                self._ready.add(other)
