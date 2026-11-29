"""Exercise the real HTTP code path against a local fake OpenAI compatible server:
rate limit retry, rejected optional parameter, invalid JSON repair, empty content retry."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from forgeai.config import PROVIDERS, Settings
from forgeai.llm import LLM, Budget

SCRIPT = []
SEEN = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(body)
        status, content, headers = SCRIPT.pop(0)
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        if status == 200:
            payload = {"choices": [{"message": {"content": content}}], "usage": {"total_tokens": 50}}
        else:
            payload = {"error": {"message": content}}
        self.wfile.write(json.dumps(payload).encode())


def _server():
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_http_resilience(monkeypatch, tmp_path):
    srv = _server()
    monkeypatch.setitem(PROVIDERS, "openai_compat", {"base_url": f"http://127.0.0.1:{srv.server_port}/v1", "key_env": None, "tpm": 10**6, "rpm": 10**6})
    s = Settings().with_overrides(cache_enabled=False, cache_dir=str(tmp_path))
    llm = LLM("openai_compat:openai/gpt-oss-20b", "agent", s, Budget(limit=10**6))
    SCRIPT[:] = [
        (429, "Rate limit reached. Please try again in 0.2s", {"retry-after": "0.2"}),
        (400, "property 'reasoning_effort' is unsupported", {}),
        (200, "not json at all", {}),
        (200, '{"ok": true}', {}),
    ]
    SEEN.clear()
    out = llm.chat_json([{"role": "user", "content": "Return JSON"}], "t")
    assert out == {"ok": True}
    assert "reasoning_effort" in SEEN[0] and "reasoning_effort" not in SEEN[2]
    assert SEEN[3]["messages"][-1]["content"].startswith("That reply was not valid JSON")
    srv.shutdown()


def test_quota_exhausted_raises(monkeypatch, tmp_path):
    import pytest

    from forgeai.llm import QuotaExhausted

    srv = _server()
    monkeypatch.setitem(PROVIDERS, "openai_compat", {"base_url": f"http://127.0.0.1:{srv.server_port}/v1", "key_env": None, "tpm": 10**6, "rpm": 10**6})
    s = Settings().with_overrides(cache_enabled=False, cache_dir=str(tmp_path), max_rate_wait_s=5)
    llm = LLM("openai_compat:m", "agent", s, Budget(limit=10**6))
    SCRIPT[:] = [(429, "Rate limit reached for tokens per day (TPD). Please try again in 12m30s", {})]
    with pytest.raises(QuotaExhausted):
        llm.chat_json([{"role": "user", "content": "json"}], "t")
    srv.shutdown()


def test_auth_error_is_fatal(monkeypatch, tmp_path):
    import pytest

    from forgeai.llm import AuthError

    srv = _server()
    monkeypatch.setitem(PROVIDERS, "openai_compat", {"base_url": f"http://127.0.0.1:{srv.server_port}/v1", "key_env": None, "tpm": 10**6, "rpm": 10**6})
    s = Settings().with_overrides(cache_enabled=False, cache_dir=str(tmp_path))
    llm = LLM("openai_compat:m", "agent", s, Budget(limit=10**6))
    SCRIPT[:] = [(401, "Invalid API Key", {})]
    with pytest.raises(AuthError):
        llm.chat_json([{"role": "user", "content": "json"}], "t")
    srv.shutdown()
