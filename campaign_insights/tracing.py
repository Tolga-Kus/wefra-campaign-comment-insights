"""Small local run traces: timings and outcomes without provider credentials."""
from contextlib import contextmanager
from time import perf_counter
import json
from .fda import now

@contextmanager
def traced_step(conn, run_id, name):
    """Persist the start and final outcome of one pipeline step."""
    with conn:
        ident = conn.execute("""INSERT INTO run_events(run_id,step,status,started_at)
           VALUES(?,?,?,?) RETURNING id""",(run_id,name,"running",now())).fetchone()[0]
    details = {}
    start = perf_counter()
    status = "ok"
    try:
        yield details
    except BaseException as exc:
        status = "interrupted" if isinstance(exc,(KeyboardInterrupt,SystemExit)) else "error"
        details["error_type"] = type(exc).__name__
        raise
    finally:
        with conn:
            conn.execute("""UPDATE run_events SET status=?,finished_at=?,elapsed_ms=?,detail_json=?
              WHERE id=?""",(status,now(),round((perf_counter()-start)*1000,3),
                            json.dumps(details,ensure_ascii=False),ident))
