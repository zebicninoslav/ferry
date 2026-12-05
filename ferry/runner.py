"""Running external tools: one place for timeouts, cancelling, errors and progress."""
import os
import re
import shutil
import signal
import subprocess
import threading
from pathlib import Path


class ConversionError(Exception):
    """A conversion failed; the message is shown to the user."""


class Cancelled(ConversionError):
    pass


def which(*names):
    """First of the given programs that is installed, or None."""
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


class Job:
    """One running task. The UI can cancel it and read its progress (0..1, or None when unknown)."""

    def __init__(self, on_progress=None):
        self.progress = None
        self._on_progress = on_progress
        self._proc = None
        self._cancelled = threading.Event()

    def report(self, fraction):
        self.progress = max(0.0, min(1.0, fraction))
        if self._on_progress:
            self._on_progress(self.progress)

    def cancel(self):
        self._cancelled.set()
        proc = self._proc
        if proc and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass

    @property
    def cancelled(self):
        return self._cancelled.is_set()

    def check(self):
        if self.cancelled:
            raise Cancelled('Cancelled')

    def run(self, cmd, timeout=3600, cwd=None, on_line=None, env=None):
        """Runs a command, returns stdout. on_line gets each stdout line as it arrives."""
        self.check()
        full_env = {**os.environ, 'LC_ALL': 'C.UTF-8', **(env or {})}
        try:
            self._proc = subprocess.Popen(
                [str(c) for c in cmd],
                cwd=cwd,
                env=full_env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                errors='replace',
                start_new_session=True,
            )
        except FileNotFoundError:
            raise ConversionError(f'{Path(str(cmd[0])).name} is not installed')
        if self.cancelled:
            # Cancelled while the process was starting.
            self.cancel()

        out_lines = []
        err_lines = []

        def read_err():
            for line in self._proc.stderr:
                err_lines.append(line)
                if len(err_lines) > 200:
                    del err_lines[:100]

        t = threading.Thread(target=read_err, daemon=True)
        t.start()
        timer = threading.Timer(timeout, self.cancel)
        timer.start()
        try:
            for line in self._proc.stdout:
                out_lines.append(line)
                if on_line:
                    on_line(line.rstrip('\n'))
            code = self._proc.wait()
        finally:
            timer.cancel()
            t.join(2)
        self.check()
        if code != 0:
            msg = ''.join(err_lines).strip().splitlines()
            tail = next((m for m in reversed(msg) if m.strip()), '') if msg else ''
            raise ConversionError(f'{Path(str(cmd[0])).name} failed: {tail[:300] or "exit code " + str(code)}')
        return ''.join(out_lines)


def unique_path(path):
    """path, or 'name (2).ext', 'name (3).ext' … if it already exists."""
    path = Path(path)
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    if path.name.endswith('.tar.gz'):
        stem, suffix = path.name[:-7], '.tar.gz'
    m = re.match(r'^(.*) \((\d+)\)$', stem)
    base, n = (m.group(1), int(m.group(2))) if m else (stem, 1)
    while True:
        n += 1
        candidate = path.with_name(f'{base} ({n}){suffix}')
        if not candidate.exists():
            return candidate


def stem_of(path):
    name = Path(path).name
    for double in ('.tar.gz', '.tar.bz2', '.tar.xz'):
        if name.lower().endswith(double):
            return name[: -len(double)]
    return Path(path).stem
