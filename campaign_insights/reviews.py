"""Human decisions are append-only events; model predictions are never overwritten."""
from __future__ import annotations
from .fda import now

DECISIONS = {"escalate", "dismiss", "needs_info", "reopen"}

class ReviewConflict(ValueError):
    """The analyst is looking at an obsolete model result."""

def current_versions(conn) -> dict:
    """Return the immutable snapshot matching each current classification."""
    return {r["comment_id"]:dict(r) for r in conn.execute("""
      SELECT v.* FROM classification_versions v
      JOIN classifications a ON a.comment_id=v.comment_id AND a.input_hash=v.input_hash
       AND a.config_hash=v.config_hash AND a.classified_at=v.classified_at
      WHERE v.id=(SELECT MAX(v2.id) FROM classification_versions v2
       WHERE v2.comment_id=v.comment_id AND v2.input_hash=v.input_hash
        AND v2.config_hash=v.config_hash AND v2.classified_at=v.classified_at)
    """)}

def review_state(conn) -> tuple[dict,dict]:
    """A decision closes only its exact version; changed results reopen the case."""
    versions = current_versions(conn)
    latest = {}
    for row in conn.execute("SELECT * FROM review_events ORDER BY id"):
        latest[row["comment_id"]] = dict(row)
    states = {}
    for ident, version in versions.items():
        review = latest.get(ident)
        state = "unreviewed"
        if review:
            state = review["decision"] if review["version_id"] == version["id"] else "stale"
        states[ident] = {"state":state, "event":review, "version_id":version["id"],
                         "closed":state in ("escalate", "dismiss")}
    return versions, states

def record_review(conn, comment_id, version_id, decision, note, reviewer) -> dict:
    """Validate and save one decision under an optimistic concurrency check."""
    if not isinstance(comment_id,str) or not comment_id.strip():
        raise ValueError("A comment ID is required.")
    if type(version_id) is not int or version_id < 1:
        raise ValueError("A valid prediction version is required.")
    if not isinstance(decision,str) or decision not in DECISIONS:
        raise ValueError("Unknown review decision.")
    if not isinstance(note,str) or not 5 <= len(note.strip()) <= 2000:
        raise ValueError("Explain the decision in 5 to 2,000 characters.")
    if not isinstance(reviewer,str) or not 1 <= len(reviewer.strip()) <= 80:
        raise ValueError("Provide a reviewer name or initials, at most 80 characters.")
    with conn:
        current = current_versions(conn).get(comment_id)
        if not current or current["id"] != version_id:
            raise ReviewConflict("The comment or model result has changed. Reload before reviewing.")
        result = conn.execute("""INSERT INTO review_events
          (comment_id,version_id,decision,note,reviewer,created_at) VALUES(?,?,?,?,?,?) RETURNING *""",
          (comment_id,version_id,decision,note.strip(),reviewer.strip(),now()))
        return dict(result.fetchone())

def version_history(conn, comment_id=None) -> list[dict]:
    """Return snapshots in creation order, including their historical source text."""
    if comment_id is None:
        return [dict(r) for r in conn.execute("SELECT * FROM classification_versions ORDER BY id")]
    return [dict(r) for r in conn.execute(
        "SELECT * FROM classification_versions WHERE comment_id=? ORDER BY id",(comment_id,))]
