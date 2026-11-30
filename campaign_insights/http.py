"""Small HTTP boundary: finite timeouts/retries; no secrets in errors."""
from __future__ import annotations
import json
import time
import urllib.error
import urllib.request

class RequestError(RuntimeError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status

class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Keep provider credentials and request data on the configured origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

OPENER = urllib.request.build_opener(NoRedirect())

def request_json(url, payload=None, headers=None, timeout=30, attempts=3):
    request_headers = {"User-Agent":"CampaignCommentInsights/1.0 (fictional case study)", "Accept":"application/json"}
    request_headers.update(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload,ensure_ascii=False).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url,data=data,headers=request_headers)
            with OPENER.open(request,timeout=timeout) as response:
                body = response.read(2_000_001)
            if len(body)>2_000_000:
                raise RequestError("HTTP response exceeds the 2 MB safety limit")
            try:
                return json.loads(body.decode("utf-8"))
            except (ValueError,UnicodeDecodeError) as exc:
                raise RequestError("Endpoint did not return valid UTF-8 JSON") from exc
        except urllib.error.HTTPError as exc:
            retryable = exc.code==429 or 500<=exc.code<600
            if retryable and attempt+1<attempts:
                delay = min(8,2**attempt)
                retry_after = exc.headers.get("Retry-After","") if exc.headers else ""
                if retry_after.isdigit():
                    delay = min(15,int(retry_after))
                time.sleep(delay)
                continue
            raise RequestError(f"Endpoint returned HTTP {exc.code}",exc.code) from exc
        except (urllib.error.URLError,TimeoutError,OSError) as exc:
            if attempt+1<attempts:
                time.sleep(min(4,2**attempt))
                continue
            raise RequestError("Endpoint unavailable or timed out; check endpoint, connection and model") from exc
