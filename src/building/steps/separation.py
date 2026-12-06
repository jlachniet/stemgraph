"""For StepPlanner: the steps of Separate nodes, which send audio to MVSEP and collect the stems."""

from building.actions.separate import collect, resume, submit
from building.plan import COLLECT, SUBMIT, SeparateNode, Step
from document.node import Node
from strings import progress_text


class SeparationSteps:
    """For StepPlanner: the steps of Separate nodes, which send audio to MVSEP and collect the stems."""

    def _require_separation(self, node: Node, output: int) -> tuple:
        """A Separate node's output: sent to MVSEP by a Submit step, then waited for and loaded by the node's
        Collect step."""
        key = ("node", node.id, output)
        if node.id not in self.collects:
            self.collects[node.id] = self._add_collect(node, self.separates[node.id])
        step, wanted = self.collects[node.id]
        if key not in self.done:
            self.done.add(key)
            wanted.append((output, *node.outputs[output]))
            step.makes.append(key)
        return key

    def _add_collect(self, node: Node, separate: SeparateNode) -> tuple[Step, list]:
        """Add a Separate node's Collect step, after the Submit step it needs (one for all nodes separating the same
        audio the same way). Returns the step and the list of outputs it loads, which starts empty."""
        name = self._name(node, 0)
        submitted = ("submitted", separate.key)
        if separate.cached:
            label, uses = progress_text.STEP_CACHED.format(source=name), ()
        else:
            if separate.key not in self.sent:
                self.sent.add(separate.key)
                self._add_submit(node, separate, name, submitted)
            label, uses = progress_text.STEP_COLLECT.format(source=name), (submitted,)
        wanted: list = []  # (output index, output key, label) of each output to load
        step = Step(label, collect(node.id, separate, wanted, name, self.quality), uses=uses, makes=[],
                    kind=COLLECT, waits_for=None if separate.cached else separate.key,
                    activity=progress_text.ACTIVITY_READING)
        self.steps.append(step)
        return step, wanted

    def _add_submit(self, node: Node, separate: SeparateNode, name: str, submitted: tuple) -> None:
        labels = dict(node.outputs)
        if separate.pending:
            self.steps.append(Step(progress_text.STEP_RESUME.format(source=name),
                                   resume(separate, name, labels), makes=(submitted,), kind=SUBMIT))
        else:
            source = self._source(node, 0)
            self.steps.append(Step(progress_text.STEP_SEND.format(source=name, model=separate.model.name),
                                   submit(source, separate, name, labels), uses=(source,),
                                   makes=(submitted,), kind=SUBMIT, activity=progress_text.ACTIVITY_WRITING))
