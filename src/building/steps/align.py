"""For StepPlanner: the steps of Align, Match Level, Match EQ, Match Dynamics, Match Mastering and Subtract nodes,
which line audio up with a reference or match it to one."""

from building.actions import align, dynamics_match, eq_match, level_match, processing
from building.names import joined_names
from building.plan import WARNING, Step
from building.recipes import alignment_key
from document.field_values import DRIFT, EXHAUSTIVE, MAX_BOOSTS, OCTAVE_FRACTIONS, PRESERVE, WHOLE_SAMPLE
from document.node import Node
from dsp.eq.match import EqSettings
from strings import progress_text


class AlignSteps:
    """For StepPlanner: the steps of Align, Match Level, Match EQ, Match Dynamics, Match Mastering and Subtract
    nodes, which line audio up with a reference or match it to one."""

    def _require_align(self, node: Node, output: int) -> tuple:
        """Each output is the audio input on its row, aligned to the reference, and its level matched to it if the
        node says to."""
        key = ("node", node.id, output)
        if key not in self.done:
            index = self.graph.output_input(node.id, output)
            reference = self._source(node, 0)
            source = self._source(node, index)
            self.done.add(key)
            matched = node.is_on("match_level")
            aligned = ("aligned", node.id, index) if matched else key
            self._add_align(source, reference, aligned, node, index, match=node.choice("polarity") != PRESERVE)
            if matched:
                self._add_match(aligned, reference, key, node, index)
        return key

    def _require_level_match(self, node: Node, output: int) -> tuple:
        key = ("node", node.id, 0)
        if key not in self.done:
            reference = self._source(node, 0)
            source = self._source(node, 1)
            self.done.add(key)
            name, reference_name = self._name(node, 1), self._name(node, 0)
            self.steps.append(Step(progress_text.STEP_MATCH.format(source=name, reference=reference_name),
                                   level_match.match_loudness(source, reference, key, name, reference_name),
                                   uses=(source, reference), makes=(key,)))
        return key

    def _require_eq_match(self, node: Node, output: int) -> tuple:
        key = ("node", node.id, 0)
        if key not in self.done:
            reference = self._source(node, 0)
            source = self._source(node, 1)
            self.done.add(key)
            self._add_eq_match(source, reference, key, node)
        return key

    def _require_dynamics_match(self, node: Node, output: int) -> tuple:
        key = ("node", node.id, 0)
        if key not in self.done:
            reference = self._source(node, 0)
            source = self._source(node, 1)
            self.done.add(key)
            self._add_dynamics_match(source, reference, key, node)
        return key

    def _require_mastering_match(self, node: Node, output: int) -> tuple:
        """The audio with the reference's EQ, then its dynamics, as the node says; with neither, the audio as it
        is. EQ comes first, as in mastering, so that the clipper's ceiling holds."""
        eq, dynamics = node.is_on("eq"), node.is_on("dynamics")
        if not (eq or dynamics):
            return self._source(node, 1)
        key = ("node", node.id, 0)
        if key not in self.done:
            reference = self._source(node, 0)
            source = self._source(node, 1)
            self.done.add(key)
            if eq:
                matched = ("eq_matched", node.id) if dynamics else key
                self._add_eq_match(source, reference, matched, node)
                source = matched
            if dynamics:
                self._add_dynamics_match(source, reference, key, node)
        return key

    def _require_subtract(self, node: Node, output: int) -> tuple:
        # The outputs after the first are what was subtracted, one beside each minus, so that adding them all to the
        # first gives back the audio.
        if output >= 1:
            return self._require_minus(node, self.graph.output_input(node.id, output))
        key = ("node", node.id, 0)
        if key not in self.done:
            source = self._source(node, 0)
            indices = [c.dst_input for c in self.graph.sources(node.id) if c.dst_input >= node.type.fixed_inputs]
            minuses = tuple(self._require_minus(node, index) for index in indices)
            self.done.add(key)
            name = self._name(node, 0)
            minus_name = joined_names([self._name(node, index) for index in indices])
            self.steps.append(Step(progress_text.STEP_SUBTRACT.format(source=name, minus=minus_name),
                                   processing.subtract(source, minuses, key, name, minus_name),
                                   uses=(source, *minuses), makes=(key,)))
        return key

    def _require_minus(self, node: Node, index: int) -> tuple:
        """What a Subtract takes away for the minus on input `index`: the minus, aligned to the audio and its level
        matched to it unless the node says not to, each minus on its own. Returns its store key."""
        if (node.id, index) not in self.subtracted:
            source = self._source(node, 0)
            minus = self._source(node, index)
            if node.is_on("align"):
                # Subtracting an inverted copy would add it, so polarity is always matched.
                aligned = ("aligned", node.id, index)
                self._add_align(minus, source, aligned, node, index, match=True)
                minus = aligned
            if node.is_on("match"):
                matched = ("matched", node.id, index)
                self._add_match(minus, source, matched, node, index)
                minus = matched
            self.subtracted[(node.id, index)] = minus
        return self.subtracted[(node.id, index)]

    def _add_align(self, source: tuple, reference: tuple, key: tuple, node: Node, index: int, match: bool) -> None:
        """Align the audio on the node's input `index` (store key `source`) to that on its first (`reference`)."""
        name, reference_name = self._name(node, index), self._name(node, 0)
        phat = node.is_on("whiten")
        mode = node.choice("drift") if node.choice("alignment") == DRIFT else None
        subsample = node.choice("precision") != WHOLE_SAMPLE  # (Precision is hidden with drift correction)
        found = alignment_key(self.recipes, self.feeds[(node.id, index)], self.feeds[(node.id, 0)], phat, subsample,
                              mode)
        # Steps that can take over a minute on a song of a few minutes: the exhaustive drift search, and GCC-PHAT's
        # sub-sample search over the whole file. Applying an alignment found before is quick.
        slow = mode == EXHAUSTIVE or (mode is None and phat and subsample)
        known = found is not None and self.alignments is not None and self.alignments.get(found) is not None
        notes = ((WARNING, progress_text.LOG_SLOW),) if slow and not known else ()
        action = align.align(source, reference, key, name, reference_name, phat, subsample, match, mode,
                                     self.quality, found)
        self.steps.append(Step(progress_text.STEP_ALIGN.format(source=name, reference=reference_name), action,
                               uses=(source, reference), notes=notes, makes=(key,)))

    def _add_eq_match(self, source: tuple, reference: tuple, key: tuple, node: Node) -> None:
        """Match the EQ of `source` to `reference` (store keys), as the node's EQ settings say. The log names them
        after what feeds the node's audio and reference inputs."""
        name, reference_name = self._name(node, 1), self._name(node, 0)
        settings = EqSettings(node.choice("phase"), OCTAVE_FRACTIONS[node.choice("resolution")],
                              MAX_BOOSTS[node.choice("max_boost")])
        self.steps.append(Step(progress_text.STEP_EQ_MATCH.format(source=name, reference=reference_name),
                               eq_match.match_eq(source, reference, key, name, reference_name, settings),
                               uses=(source, reference), makes=(key,)))

    def _add_dynamics_match(self, source: tuple, reference: tuple, key: tuple, node: Node) -> None:
        """Match the dynamics of `source` to `reference` (store keys), named as _add_eq_match names them."""
        name, reference_name = self._name(node, 1), self._name(node, 0)
        self.steps.append(Step(progress_text.STEP_DYNAMICS_MATCH.format(source=name, reference=reference_name),
                               dynamics_match.match_dynamics(source, reference, key, name, reference_name),
                               uses=(source, reference), makes=(key,)))

    def _add_match(self, source: tuple, reference: tuple, key: tuple, node: Node, index: int) -> None:
        """Match the level of the audio on the node's input `index` (store key `source`) to that on its first
        (`reference`), by the gain that leaves the least of it when subtracted: for an Align's or Subtract's Match
        level, whose audio is lined up with its reference."""
        name, reference_name = self._name(node, index), self._name(node, 0)
        self.steps.append(Step(progress_text.STEP_MATCH.format(source=name, reference=reference_name),
                               align.match(source, reference, key, name, reference_name),
                               uses=(source, reference), makes=(key,)))
