"""Background work for the window: runs a few tasks at a time and reports back.

`post` is how results get back to the UI thread (GLib.idle_add in the app, a plain call in tests).
"""
import threading
from collections import deque
from dataclasses import dataclass, field

from .runner import Cancelled, ConversionError, Job


@dataclass
class Task:
    title: str              # e.g. "photo.png → JPG"
    work: object            # callable(job) -> list of result paths
    id: int = 0
    state: str = 'waiting'  # waiting, running, done, failed, cancelled
    progress: float = None
    results: list = field(default_factory=list)
    error: str = ''
    job: Job = None


class TaskQueue:
    def __init__(self, post, on_change, limit=2):
        self._post = post
        self._on_change = on_change
        self._limit = max(1, int(limit))
        self._waiting = deque()
        self._running = 0
        self._lock = threading.Lock()
        self._next_id = 1

    def set_limit(self, limit):
        self._limit = max(1, int(limit))
        self._pump()

    def add(self, title, work):
        with self._lock:
            task = Task(title=title, work=work, id=self._next_id)
            self._next_id += 1
            self._waiting.append(task)
        self._changed(task)
        self._pump()
        return task

    def cancel(self, task):
        with self._lock:
            if task in self._waiting:
                self._waiting.remove(task)
                task.state = 'cancelled'
                self._changed(task)
                return
        if task.job:
            task.job.cancel()

    def _changed(self, task):
        self._post(self._on_change, task)

    def _pump(self):
        while True:
            with self._lock:
                if self._running >= self._limit or not self._waiting:
                    return
                task = self._waiting.popleft()
                self._running += 1
            threading.Thread(target=self._run, args=(task,), daemon=True).start()

    def _run(self, task):
        def progress(fraction):
            task.progress = fraction
            self._changed(task)

        task.job = Job(on_progress=progress)
        task.state = 'running'
        self._changed(task)
        try:
            task.results = list(task.work(task.job) or [])
            task.state = 'done'
        except Cancelled:
            task.state = 'cancelled'
        except ConversionError as e:
            task.state, task.error = 'failed', str(e)
        except Exception as e:  # a bug or an OS error: show it instead of losing the task
            task.state, task.error = 'failed', f'{type(e).__name__}: {e}'
        finally:
            with self._lock:
                self._running -= 1
            self._changed(task)
            self._pump()
