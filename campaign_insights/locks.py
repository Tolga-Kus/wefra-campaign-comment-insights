"""One ingestion/inference writer per database, released even after an interrupt."""
from contextlib import contextmanager
from pathlib import Path
import os
from .db import is_postgres

class BusyPipelineError(RuntimeError):
    """Another process already owns the pipeline lock."""

@contextmanager
def pipeline_lock(db_path, *, watcher=False):
    """Keep the long-lived watcher lock separate from the per-import writer lock."""
    owner = "watcher" if watcher else "pipeline"
    message = f"Another {owner} is already active for this database."
    if is_postgres(db_path):
        from .postgres import postgres_pipeline_lock
        with postgres_pipeline_lock(db_path, watcher=watcher):
            yield
        return
    lock_path = Path(str(Path(db_path).resolve()) + f".{owner}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    stream = lock_path.open("a+", encoding="utf-8")
    acquired = False
    try:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            if not stream.read(1):
                stream.write(" ")
                stream.flush()
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise BusyPipelineError(message) from exc
        else:
            import fcntl
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise BusyPipelineError(message) from exc
        acquired = True
        stream.seek(0)
        stream.truncate()
        stream.write(str(os.getpid()))
        stream.flush()
        yield
    finally:
        if acquired:
            if os.name == "nt":
                import msvcrt
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        stream.close()
