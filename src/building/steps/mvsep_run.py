"""For StepPlanner: the steps of MVSEP nodes, which send audio to MVSEP and collect its outputs."""

from building.actions.mvsep_run import collect, resume, submit
from building.plan import COLLECT, SUBMIT, MvsepNode, Step
from document.node import Node
from strings import progress_text


class MvsepSteps:
    """For StepPlanner: the steps of MVSEP nodes, which send audio to MVSEP and collect its outputs."""

    def _require_mvsep(self, node: Node, output: int) -> tuple:
        """An MVSEP node's output: sent to MVSEP by a Submit step, then waited for and loaded by the node's
        Collect step."""
        key = ("node", node.id, output)
        if node.id not in self.collects:
            self.collects[node.id] = self._add_collect(node, self.mvsep_nodes[node.id])
        step, wanted = self.collects[node.id]
        if key not in self.done:
            self.done.add(key)
            wanted.append((output, *node.outputs[output]))
            step.makes.append(key)
        return key

    def _add_collect(self, node: Node, mvsep_node: MvsepNode) -> tuple[Step, list]:
        """Add an MVSEP node's Collect step, after the Submit step it needs (one for all nodes processing the same
        audio the same way). Returns the step and the list of outputs it loads, which starts empty."""
        name = self._name(node, 0)
        submitted = ("submitted", mvsep_node.key)
        if mvsep_node.cached:
            label, uses = progress_text.STEP_CACHED.format(source=name), ()
        else:
            if mvsep_node.key not in self.sent:
                self.sent.add(mvsep_node.key)
                self._add_submit(node, mvsep_node, name, submitted)
            label, uses = progress_text.STEP_COLLECT.format(source=name), (submitted,)
        wanted: list = []  # (output index, output key, label) of each output to load
        step = Step(label, collect(node.id, mvsep_node, wanted, name, self.quality), uses=uses, makes=[],
                    kind=COLLECT, waits_for=None if mvsep_node.cached else mvsep_node.key,
                    activity=progress_text.ACTIVITY_READING)
        self.steps.append(step)
        return step, wanted

    def _add_submit(self, node: Node, mvsep_node: MvsepNode, name: str, submitted: tuple) -> None:
        labels = dict(node.outputs)
        if mvsep_node.pending:
            self.steps.append(Step(progress_text.STEP_RESUME.format(source=name),
                                   resume(mvsep_node, name, labels), makes=(submitted,), kind=SUBMIT))
        else:
            source = self._source(node, 0)
            self.steps.append(Step(progress_text.STEP_SEND.format(source=name, model=mvsep_node.model.name),
                                   submit(source, mvsep_node, name, labels), uses=(source,),
                                   makes=(submitted,), kind=SUBMIT, activity=progress_text.ACTIVITY_WRITING))
