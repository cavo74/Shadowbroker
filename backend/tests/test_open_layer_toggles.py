"""SB_OPEN_LAYER_TOGGLES lets the dashboard drive layer fetchers without an operator session."""

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from auth import require_layer_control


def _request(origin: str | None = None) -> Request:
    headers = [(b"host", b"backend:8000")]
    if origin:
        headers.append((b"origin", origin.encode()))
    return Request({"type": "http", "method": "POST", "path": "/api/layers", "headers": headers, "client": ("172.25.0.4", 1234)})


def test_layer_toggles_need_operator_by_default(monkeypatch):
    monkeypatch.delenv("SB_OPEN_LAYER_TOGGLES", raising=False)
    monkeypatch.setenv("ADMIN_KEY", "secret-admin-key-for-tests")
    with pytest.raises(HTTPException) as exc:
        require_layer_control(_request())
    assert exc.value.status_code == 403


def test_open_layer_toggles_allow_same_origin_without_admin_key(monkeypatch):
    monkeypatch.setenv("SB_OPEN_LAYER_TOGGLES", "true")
    monkeypatch.setenv("ADMIN_KEY", "secret-admin-key-for-tests")
    monkeypatch.setenv("SHADOWBROKER_ALLOWED_ORIGINS", "https://map.example.org")
    require_layer_control(_request())
    require_layer_control(_request("https://map.example.org"))


def test_open_layer_toggles_still_reject_foreign_origins(monkeypatch):
    monkeypatch.setenv("SB_OPEN_LAYER_TOGGLES", "true")
    monkeypatch.setenv("SHADOWBROKER_ALLOWED_ORIGINS", "https://map.example.org")
    with pytest.raises(HTTPException) as exc:
        require_layer_control(_request("https://evil.example.com"))
    assert exc.value.status_code == 403
