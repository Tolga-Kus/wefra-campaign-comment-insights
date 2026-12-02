"""openFDA counts are spontaneous reports, not incidence or proven causality."""
from __future__ import annotations
import json
import urllib.parse
from datetime import datetime,timezone,timedelta
from .http import request_json,RequestError

API="https://api.fda.gov/drug/event.json"

def now():
    return datetime.now(timezone.utc).isoformat()

def ingredient_key(value):
    return " ".join((value or "").split()).upper()

def query_url(ingredient,limit=10):
    # Escape Lucene quoted phrases before URL encoding. Values never become query syntax.
    escaped=ingredient_key(ingredient).replace("\\","\\\\").replace('"','\\"')
    return API+"?"+urllib.parse.urlencode({"search":f'patient.drug.openfda.substance_name:"{escaped}"',
                "count":"patient.reaction.reactionmeddrapt.exact","limit":limit})

def cache_is_fresh(row, ttl_hours=24):
    """Only a successful, timezone-aware, non-future fetch is fresh."""
    if not row or row["status"] not in ("ok", "no_matches") or row["error"]:
        return False
    try:
        fetched = datetime.fromisoformat(row["fetched_at"])
        current = datetime.now(timezone.utc)
        return fetched.tzinfo is not None and current - timedelta(hours=ttl_hours) <= fetched <= current
    except (ValueError, TypeError, OverflowError):
        return False


def live_cache_current(conn):
    """A watcher receipt does not waive the openFDA cache lifetime."""
    ingredients = {ingredient_key(r[0]) for r in conn.execute("SELECT active_ingredient FROM products")}
    return bool(ingredients) and "" not in ingredients and all(
        cache_is_fresh(conn.execute("SELECT * FROM fda_cache WHERE ingredient=?", (ingredient,)).fetchone())
        for ingredient in ingredients
    )


def enrich(conn,mode="live",ttl_hours=24):
    stats={"fetched":0,"cache_hits":0,"failures":0,"stale_cache_hits":0,
           "missing_ingredients":0,"mode":mode}
    ingredients={ingredient_key(r[0]) for r in conn.execute("SELECT active_ingredient FROM products")}
    stats["missing_ingredients"]=conn.execute("SELECT COUNT(*) FROM products WHERE TRIM(active_ingredient)=\'\'").fetchone()[0]
    for ingredient in sorted(ingredients-{""}):
        cached=conn.execute("SELECT * FROM fda_cache WHERE ingredient=?",(ingredient,)).fetchone()
        fresh=cache_is_fresh(cached,ttl_hours)
        if mode in ("offline","cached"):
            if cached and cached["status"] in ("ok","no_matches") and not cached["error"]:
                stats["cache_hits"]+=1
            elif mode=="cached":
                stats["failures"]+=1
            continue
        if fresh:
            stats["cache_hits"]+=1
            continue
        url=query_url(ingredient)
        reactions,error,status=[],None,"ok"
        try:
            try:
                response=request_json(url,timeout=20)
            except RequestError as exc:
                if exc.status==404:
                    response={"results":[]}
                    status="no_matches"
                else:
                    raise
            if not isinstance(response,dict) or not isinstance(response.get("results"),list):
                raise ValueError("openFDA response does not contain results")
            for item in response["results"]:
                if not isinstance(item,dict) or not isinstance(item.get("term"),str) or type(item.get("count")) is not int or item["count"]<0:
                    raise ValueError("Invalid openFDA count result")
                reactions.append({"term":item["term"],"count":item["count"]})
            if not reactions:
                status="no_matches"
            stats["fetched"]+=1
        except (RequestError,ValueError,TypeError) as exc:
            status,error="error",str(exc)
            stats["failures"]+=1
            if cached and cached["status"] in ("ok","no_matches"):
                with conn:
                    conn.execute("UPDATE fda_cache SET error=? WHERE ingredient=?",(error,ingredient))
                stats["stale_cache_hits"]+=1
                continue
        with conn:
            conn.execute("""INSERT INTO fda_cache(ingredient,fetched_at,query_url,status,reactions_json,error)
                VALUES(?,?,?,?,?,?) ON CONFLICT(ingredient) DO UPDATE SET fetched_at=excluded.fetched_at,
                query_url=excluded.query_url,status=excluded.status,reactions_json=excluded.reactions_json,error=excluded.error""",
                (ingredient,now(),url,status,json.dumps(reactions),error))
    return stats
