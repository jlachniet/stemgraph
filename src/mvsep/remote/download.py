"""For MvsepRunner: downloading finished results into the store, and keeping it within its size limit."""

import os
import queue
import shutil

import soundfile

from dsp.audio import Cancelled
from mvsep.api import models, mvsep
from mvsep.remote.jobs import INFO, WARNING, BuildFailure, Job, build_error, gigabytes, quarters
from mvsep.store.records import OUTPUT_KEY, Result, now
from mvsep.store.stems import NotAudio
from strings import progress_text


class Downloads:
    """For MvsepRunner: downloading finished results into the store, and keeping it within its size limit."""

    def _download_loop(self) -> None:
        while not self.cancelled():
            try:
                job, files = self._downloads.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                self._download(job, files)
            except Cancelled:
                return
            except Exception as error:
                self._fail(job, build_error(job, error))

    def _download(self, job: Job, files: list[dict]) -> None:
        wanted = [(mvsep.output_key(f), f) for f in files]
        wanted = [(key, f) for key, f in wanted if key and OUTPUT_KEY.fullmatch(key)]
        if not wanted:
            self.store.clear_pending(job.key)
            raise BuildFailure(progress_text.MVSEP_NO_AUDIO.format(source=job.source))
        folder = self.store.begin(job.key)
        try:
            outputs = {}
            for number, (key, file) in enumerate(wanted, start=1):
                label = job.labels.get(key) or models.output_label(file, key)
                self.log(INFO, progress_text.LOG_DOWNLOADING.format(source=job.source, output=label, number=number,
                                                              count=len(wanted)))
                path = os.path.join(folder, f"{key}.wav")
                self.client.download(str(file.get("url") or ""), path, self.cancelled,
                                     self._download_progress(job, label))
                outputs[key] = label
                self._check_format(job, path, outputs[key])
            result = Result(job.key, job.model, job.model_name, dict(job.options), job.hash, now(), outputs)
            try:
                result, bad = self.store.finish_download(folder, result)
            except NotAudio as error:
                raise BuildFailure(progress_text.MVSEP_UNREADABLE.format(source=job.source,
                                                                        stem=outputs[error.args[0]])) from None
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        self.store.clear_pending(job.key)
        self.log(INFO, progress_text.LOG_DOWNLOADED.format(source=job.source, stems=", ".join(outputs.values())))
        for output in bad:
            self.log(WARNING, progress_text.LOG_NOT_FINITE.format(source=job.source, stem=outputs[output]))
        more = [label for key, label in outputs.items() if key not in job.labels]
        if more:
            self.log(INFO, progress_text.LOG_MORE_OUTPUTS.format(source=job.source, stems=", ".join(more)))
        self._log_charge(job)
        job.result = result
        job.phase = ""
        job.done.set()
        self._keep_within_limit()

    def _download_progress(self, job: Job, label: str):
        return quarters(lambda percent: self.log(INFO, progress_text.LOG_DOWNLOAD_PROGRESS.format(
            source=job.source, output=label, percent=percent)))

    def _check_format(self, job: Job, path: str, label: str) -> None:
        try:
            details = soundfile.info(path)
        except (soundfile.LibsndfileError, RuntimeError, OSError):
            raise BuildFailure(progress_text.MVSEP_UNREADABLE.format(source=job.source, stem=label)) from None
        if details.subtype != "FLOAT":
            self.log(WARNING,
                     progress_text.LOG_NOT_FLOAT.format(source=job.source, stem=label, subtype=details.subtype))

    def _log_charge(self, job: Job) -> None:
        """Log what MVSEP charged for a job, if its history says."""
        try:
            charged = self.client.charged_credits(self.token, job.hash, self.cancelled)
        except Cancelled:
            return
        if charged is not None:
            text = progress_text.LOG_CHARGED_ONE if charged == 1 else progress_text.LOG_CHARGED
            self.log(INFO, text.format(source=job.source, credits=charged))

    def _keep_within_limit(self) -> None:
        """Move what the store must to the Recycle Bin to stay within its limit, and warn if the drive is running
        out of space."""
        evicted = self.store.enforce()
        if evicted.count:
            text = progress_text.LOG_EVICTED_ONE if evicted.count == 1 else progress_text.LOG_EVICTED
            self.log(INFO, text.format(count=evicted.count, size=gigabytes(evicted.size),
                                       limit=gigabytes(self.store.limit)))
        if evicted.failed:
            self.log(WARNING, progress_text.LOG_EVICT_FAILED.format(count=evicted.failed))
        low = self.store.low_disk()
        if low:
            self.log(WARNING, progress_text.LOG_LOW_DISK.format(free=gigabytes(low[0]), size=gigabytes(low[1])))
