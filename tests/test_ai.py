import io
import json
import urllib.error

from jobbot import ai


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http_error(code, retry_after=None):
    headers = {"Retry-After": retry_after} if retry_after else {}
    return urllib.error.HTTPError("http://x", code, "err", headers, io.BytesIO(b"rate limited"))


def test_post_chat_retries_rate_limits(monkeypatch):
    calls, sleeps = [], []
    replies = [_http_error(429, "3"), _http_error(503), _Resp(json.dumps({"ok": True}).encode())]

    def fake_urlopen(req, timeout):
        calls.append(req)
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(ai.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(ai.time, "sleep", sleeps.append)
    assert ai._post_chat({"model": "m"}) == {"ok": True}
    assert len(calls) == 3
    assert sleeps == [3.0, 4.0]  # Retry-After honoured, then exponential backoff


def test_post_chat_does_not_retry_client_errors(monkeypatch):
    def fake_urlopen(req, timeout):
        raise _http_error(401)

    monkeypatch.setattr(ai.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(ai.time, "sleep", lambda s: None)
    try:
        ai._post_chat({"model": "m"})
    except RuntimeError as e:
        assert "HTTP 401" in str(e)
    else:
        raise AssertionError("expected RuntimeError")
