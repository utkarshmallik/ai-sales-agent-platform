"""Starts the RQ worker: a long-running process that takes jobs off the Redis queue and runs them.

Run from the backend folder:  python -m app.worker
You can start several workers in separate terminals to process leads in parallel.
"""

import logging
import platform

from rq import SimpleWorker, Worker
from rq.timeouts import TimerDeathPenalty

from app.rag import get_embedder
from app.scoring import load_model
from app.tasks import QUEUE_NAME, redis_conn


class WindowsWorker(SimpleWorker):
    """RQ's default Worker forks a child process per job (os.fork) and enforces timeouts with
    the Unix SIGALRM signal; Windows has neither. SimpleWorker runs jobs in the same process,
    and TimerDeathPenalty enforces the timeout with a thread timer instead."""
    death_penalty_class = TimerDeathPenalty


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    # Load both models BEFORE taking jobs, so the first lead isn't slowed by loading.
    load_model()
    get_embedder()

    worker_class = WindowsWorker if platform.system() == "Windows" else Worker
    worker = worker_class([QUEUE_NAME], connection=redis_conn)
    worker.work()  # blocks forever, waiting for jobs


if __name__ == "__main__":
    main()
