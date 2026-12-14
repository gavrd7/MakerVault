"""Ephemeral, numeric native slicing progress over a worker-owned Linux FIFO."""
import json
import os
import select
from pathlib import Path
from threading import Event, Lock, Thread

_FIELDS = ("plate_index", "plate_count", "plate_percent", "total_percent")
_FRAME_LIMIT = 4096
_PROGRESS = {}
_LOCK = Lock()
_FIFO_NAME = "makervault-native-progress.fifo"
# Match the Linux CLI contracts verified in the exact upstream release sources.
# Forks and new versions are not assumed to be wire-compatible.
NATIVE_PROGRESS_VERSIONS = {
    "orcaslicer": frozenset({"2.4.2", "2.5.0", "2.5.3"}),
    "bambustudio": frozenset({"02.08.02.61", "02.09.01.70", "02.09.02.62"}),
    "snapmakerorca": frozenset({"2.4.0", "2.4.1"}),
    "elegooslicer": frozenset({"1.5.3.4", "1.5.3.5"}),
}


def supports_progress(engine, version):
    return version in NATIVE_PROGRESS_VERSIONS.get(engine, ())


class Frames:
    def __init__(self):
        self._pending = bytearray()
        self._discard = False
        self._last = None

    def feed(self, chunk):
        for index, part in enumerate(chunk.split(b"\n")):
            if index:
                if not self._discard:
                    frame = self._parse(self._pending)
                    if frame is not None:
                        yield frame
                self._pending.clear()
                self._discard = False
            if not self._discard:
                if len(self._pending) + len(part) > _FRAME_LIMIT:
                    self._pending.clear()
                    self._discard = True
                else:
                    self._pending.extend(part)

    def _parse(self, line):
        try:
            raw = json.loads(line)
        except (ValueError, UnicodeError, RecursionError):
            return None
        if not isinstance(raw, dict) or any(type(raw.get(k)) is not int for k in _FIELDS):
            return None
        index, count, plate, total = (raw[k] for k in _FIELDS)
        if not 0 <= index <= count <= 200 or not 0 <= plate <= 100 or not 0 <= total <= 100:
            return None
        if self._last is not None and total < self._last["total_percent"]:
            return None
        self._last = {k: raw[k] for k in _FIELDS}
        return self._last


def get_progress(job_id):
    with _LOCK:
        return _PROGRESS.get(job_id)


def run_with_native_progress(job_id, runner, binary, workdir, **kwargs):
    """Use the verified FIFO CLI protocol; caller must gate engine/version."""
    path = Path(workdir) / _FIFO_NAME
    fd = None
    created = False
    reader = None
    stop = Event()

    def read_frames():
        frames = Frames()
        while not stop.is_set():
            try:
                if not select.select([fd], [], [], 0.1)[0]:
                    continue
                chunk = os.read(fd, _FRAME_LIMIT)
            except OSError:
                return
            for frame in frames.feed(chunk):
                with _LOCK:
                    _PROGRESS[job_id] = frame

    try:
        try:
            os.mkfifo(path, mode=0o600)
            created = True
            fd = os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW)
            reader = Thread(target=read_frames, daemon=True)
            reader.start()
        except (OSError, RuntimeError):
            # Telemetry setup is optional and must never make a slice fail.
            reader = None
        if reader is not None:
            kwargs["native_progress"] = True
        return runner(binary, workdir, **kwargs)
    finally:
        stop.set()
        if reader is not None:
            reader.join()
        if fd is not None:
            os.close(fd)
        try:
            if created:
                path.unlink(missing_ok=True)
        except OSError:
            pass
        with _LOCK:
            _PROGRESS.pop(job_id, None)
