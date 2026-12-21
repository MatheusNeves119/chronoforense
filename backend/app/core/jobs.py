"""Fila de tarefas em segundo plano (uma ingestão por vez) com progresso consultável."""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Any

from .hashing import utc_now_iso

log = logging.getLogger(__name__)

Progress = Callable[[float, str], None]


@dataclass(slots=True)
class Job:
    id: str
    case_id: int
    kind: str
    state: str = "fila"
    progress: float = 0.0
    message: str = "Aguardando…"
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: str = field(default_factory=utc_now_iso)
    finished_at: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class JobManager:
    def __init__(self, max_jobs: int = 200) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="chronoforense-job")
        self._max = max_jobs

    def submit(self, case_id: int, kind: str, work: Callable[[Progress], dict[str, Any]], cleanup: Callable[[], None] | None = None) -> Job:
        job = Job(uuid.uuid4().hex, case_id, kind)
        with self._lock:
            self._jobs[job.id] = job
            if len(self._jobs) > self._max:
                for old in list(self._jobs)[: len(self._jobs) - self._max]:
                    self._jobs.pop(old, None)

        def progress(p: float, msg: str) -> None:
            job.progress, job.message = round(min(max(p, 0.0), 1.0), 4), msg

        def run() -> None:
            job.state = "executando"
            try:
                job.result = work(progress)
                job.state, job.progress, job.message = "concluido", 1.0, "Concluído."
            except Exception as exc:  # o erro vai para o cliente, não derruba o servidor
                log.exception("tarefa %s falhou", job.id)
                job.state, job.error, job.message = "erro", str(exc), "Falhou."
            finally:
                job.finished_at = utc_now_iso()
                if cleanup:
                    cleanup()

        self._pool.submit(run)
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
