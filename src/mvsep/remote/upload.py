"""For MvsepRunner: sending audio to MVSEP, one file at a time."""

import os
import queue

from dsp.audio import Cancelled
from mvsep.api import web
from mvsep.remote.jobs import INFO, Job, build_error, megabytes, quarters, remove_quietly
from strings import progress_text


class Uploads:
    """For MvsepRunner: sending audio to MVSEP, one file at a time."""

    def _upload_loop(self) -> None:
        while not self.cancelled():
            try:
                job = self._uploads.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                self._upload(job)
            except Cancelled:
                return
            except Exception as error:  # reported on the build's thread, by `check`
                self._fail(job, build_error(job, error))
            finally:
                if job.wav:
                    remove_quietly(job.wav)
                    job.wav = None

    def _upload(self, job: Job) -> None:
        size = os.path.getsize(job.wav)
        self.log(INFO, progress_text.LOG_UPLOADING.format(source=job.source, model=job.model_name,
                                                    size=megabytes(size)))
        try:
            newest = self.client.latest_job_id(self.token, self.cancelled)
        except web.MvsepError:
            newest = None  # then a lost reply can't be recovered, but the upload can still go ahead
        try:
            job.hash = self.client.create(self.token, job.wav, job.model, job.options, self.cancelled,
                                          self._upload_progress(job))
        except web.MaybeCharged:
            found = self.client.recover(self.token, job.model, newest) if newest is not None else None
            if not found:
                raise
            job.hash = found
        self.store.set_pending(job.key, job.hash)
        if job.audio:
            self.store.alias(job.audio, job.key)  # once paid for, the same audio sent again finds it
        self.log(INFO, progress_text.LOG_UPLOADED.format(source=job.source))
        self._poll(job)

    def _upload_progress(self, job: Job):
        return quarters(lambda percent: self.log(INFO, progress_text.LOG_UPLOAD_PROGRESS.format(
            source=job.source, percent=percent)))
