"""For MvsepRunner: using a job that sent the same audio before, instead of sending it again."""

from mvsep.remote.jobs import INFO, Job
from strings import progress_text


class Reuses:
    """For MvsepRunner: using a job that sent the same audio before, instead of sending it again. Different chains
    of nodes can make the same audio, which only running them tells."""

    def reuse(self, job: Job) -> bool:
        """Use a job that sent the same audio (`job.audio`) to the same model with the same options, sent in this
        build or before, if there is one, for `job`: its result is then waited for under `job.key`. Records that
        `job.key` leads to it, so that later builds know before they start. Returns whether there was one."""
        target = self.audio_jobs.get(job.audio) or self.store.aliased(job.audio)
        if target is None or target == job.key:
            return False
        found = self._job_for(target, job)
        if found is None:
            return False
        self.jobs[job.key] = found
        self.store.alias(job.key, target)
        self.log(INFO, progress_text.LOG_MVSEP_SAME_AUDIO.format(source=job.source))
        return True

    def _job_for(self, key: str, like: Job) -> Job | None:
        """The job whose result is saved, or is to be, under `key`: in this build, saved, or started by an earlier
        build and not yet downloaded. None if it's none of these (it failed, or was never started)."""
        if key in self.jobs:
            return self.jobs[key]
        result = self.store.get(key)
        if result is not None:
            self.store.touch(key)
            found = Job(key, like.source, result.model, result.model_name, result.options, like.labels, result=result)
            found.done.set()
            return found
        pending = self.store.pending(key)
        if pending is not None:
            found = Job(key, like.source, like.model, like.model_name, like.options, like.labels, hash=pending)
            self.resume(found)
            return found
        return None
