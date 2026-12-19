"""(1.7.0) Sell for your person: one approval, no API key; the approval is kept and refreshed."""
import json
import time

import httpx
import pytest

from synmerco_crewai import get_synmerco_tools
from synmerco_crewai import _selling
from synmerco_crewai._client import SynmercoAPIError, SynmercoHTTPClient

SELL = ["connect_seller", "seller_status", "check_price", "sell_item", "my_items", "remove_item",
        "photo_looks", "make_photo_look", "keep_photo_look", "my_stores", "connect_store"]


class Resp:
    def __init__(self, status, body):
        self.status_code = status
        self.is_success = 200 <= status < 300
        self._b = body
        self.text = json.dumps(body)

    def json(self):
        return self._b


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("SYNMERCO_SELLER_STORE", str(tmp_path / "seller.json"))
    monkeypatch.delenv("SYNMERCO_API_KEY", raising=False)
    calls = []
    oauth = {"answers": []}

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append(("httpx.post", url, json, headers))
        if url.endswith("/v1/seller-link/open") or url.endswith("/v1/seller-link"):
            return Resp(200, {"device_code": "dc", "client_id": "cid", "verification_uri_complete": "https://synmerco.com/connect-agent?code=AB", "expires_in": 600})
        if url.endswith("/oauth/token"):
            return oauth["answers"].pop(0)
        raise AssertionError(url)

    monkeypatch.setattr(_selling.httpx, "post", fake_post)
    return calls, oauth, tmp_path


def tools_by_name(**kw):
    return {t.name: t for t in get_synmerco_tools(**kw)}


def test_all_selling_tools_present_and_free():
    names = {t.name for t in get_synmerco_tools(include_free_only=True)}
    for n in SELL:
        assert n in names


def test_before_approval_a_selling_tool_says_what_to_do(env):
    calls, _, _ = env
    out = json.loads(tools_by_name()["sell_item"]._run(**{"title": "Lamp", "condition": "used", "price_cents": 2500}))
    assert out["error"] == "not_connected"
    assert calls == []


def test_connect_without_key_uses_the_open_link_then_keeps_the_approval(env, monkeypatch):
    calls, oauth, tmp = env
    t = tools_by_name()
    out = json.loads(t["connect_seller"]._run(**{"agent_name": "Muse"}))
    assert out["link"].startswith("https://synmerco.com/")
    assert calls[0][1].endswith("/v1/seller-link/open") and "Authorization" not in (calls[0][3] or {})
    oauth["answers"] = [Resp(400, {"error": "authorization_pending"})]
    assert json.loads(t["seller_status"]._run(**{}))["status"] == "waiting"
    oauth["answers"] = [Resp(200, {"access_token": "syn_at_1", "refresh_token": "syn_rt_1", "expires_in": 3600})]
    assert json.loads(t["seller_status"]._run(**{}))["status"] == "connected"
    saved = json.loads((tmp / "seller.json").read_text())
    assert saved["access_token"] == "syn_at_1" and saved["client_id"] == "cid"
    seen = {}

    def fake_request(self, method, path, **kw):
        seen.update(method=method, path=path, **kw)
        return {"ok": True}
    monkeypatch.setattr(SynmercoHTTPClient, "request", fake_request)
    json.loads(t["sell_item"]._run(**{"title": "Lamp", "condition": "used", "price_cents": 2500}))
    assert seen["path"] == "/v1/agent/sell" and seen["headers"]["Authorization"] == "Bearer syn_at_1"
    assert seen["json"]["price_cents"] == 2500 and "item_id" not in seen["json"]


def test_with_a_key_the_keyed_link_is_used(env):
    calls, _, _ = env
    tools_by_name(api_key="sk_syn_" + "a" * 48)["connect_seller"]._run(**{})
    assert calls[0][1].endswith("/v1/seller-link") and calls[0][3]["Authorization"].startswith("Bearer sk_syn_")


def test_expired_token_is_refreshed_and_a_dead_one_asks_again(env, monkeypatch):
    _, oauth, tmp = env
    (tmp / "seller.json").write_text(json.dumps({"access_token": "old", "refresh_token": "r", "client_id": "cid", "expires_at": 0}))
    seen = []
    monkeypatch.setattr(SynmercoHTTPClient, "request", lambda self, m, p, **kw: seen.append(kw["headers"]["Authorization"]) or {"items": []})
    oauth["answers"] = [Resp(200, {"access_token": "new", "refresh_token": "r2", "expires_in": 3600})]
    t = tools_by_name()
    json.loads(t["my_items"]._run(**{}))
    assert seen == ["Bearer new"]
    # a 401 the refresh cannot fix: the approval is forgotten and the agent is told to ask again

    def unauthorized(self, m, p, **kw):
        raise SynmercoAPIError(401, "unauthorized")
    monkeypatch.setattr(SynmercoHTTPClient, "request", unauthorized)
    oauth["answers"] = [Resp(400, {"error": "invalid_grant"})]
    t2 = tools_by_name()
    assert json.loads(t2["my_items"]._run(**{}))["error"] == "not_connected"
    assert json.loads((tmp / "seller.json").read_text()) == {}


def test_item_ids_cannot_change_the_path(env):
    _, _, tmp = env
    (tmp / "seller.json").write_text(json.dumps({"access_token": "a", "refresh_token": "r", "client_id": "c", "expires_at": int(time.time() * 1000) + 600000}))
    out = tools_by_name()["remove_item"]._run(**{"item_id": "../../v1/admin"})
    assert "item_id is the id" in out
