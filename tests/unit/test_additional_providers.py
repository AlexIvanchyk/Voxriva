"""Wire-level tests without live credentials or provider requests."""

import base64
import json
from email import message_from_bytes

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from backend.app.features.providers.adapters.registry import discover, secret_fields
from backend.app.shared.provider_contract import (
    EmailMessage,
    InlineImage,
    ProviderError,
    PushMessage,
)

IDENTIFIER = "01234567-1234-1234-1234-123456789abc"
CONFIGS = {
    "gmail": dict(client_id="client", refresh_token="refresh"),
    "microsoft_graph": dict(client_id="client", tenant_id="tenant"),
    "azure_email": dict(resource="studio"),
    "apns": dict(team_id="AAAAAAAAAA", key_id="BBBBBBBBBB", topic="test.app"),
    "expo": dict(access_token="secret"),
    "onesignal": dict(app_id=IDENTIFIER, api_key="secret"),
}
TOKENS = {"apns": "a" * 64, "expo": "ExpoPushToken[abc1234]", "onesignal": IDENTIFIER}


@pytest.fixture(params=list(CONFIGS))
def adapter(request):
    name = request.param
    cls = discover()[name]
    config = CONFIGS[name].copy()
    if name == "apns":
        config["private_key"] = (
            ec.generate_private_key(ec.SECP256R1())
            .private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            .decode()
        )
    if name in TOKENS:
        msg = PushMessage(
            title="Hello", body="Welcome", token=TOKENS[name], data={"key": "value"}
        )
    else:
        config.update(sender="sender@example.test", api_key="c2VjcmV0")
        msg = EmailMessage(
            recipient="user@example.test",
            subject="Test",
            text="Hello",
            html='<img src="cid:test@local">',
            images=[
                InlineImage(
                    cid="test@local", media_type="image/png", content_base64="dGVzdA=="
                )
            ],
        )
    assert secret_fields(cls) == set(config) & {
        "private_key",
        "access_token",
        "api_key",
        "refresh_token",
    }
    return cls(cls.config_model.model_validate(config)), msg


def capture(monkeypatch, response):
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "issued"})
        return response

    client = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs),
    )
    return calls


def test_acceptance(adapter, monkeypatch):
    provider, msg = adapter
    key = provider.key
    calls = capture(
        monkeypatch,
        httpx.Response(
            202 if key in {"microsoft_graph", "azure_email"} else 200,
            headers={"request-id": "sent", "apns-id": "sent"},
            json={"id": "sent", "data": {"status": "ok", "id": "sent"}},
        ),
    )
    assert provider.send(msg).message_id == "sent"
    req = calls[-1]
    if key in {"gmail", "microsoft_graph"}:
        assert len(calls) == 2 and req.headers["authorization"] == "Bearer issued"
        raw = (
            base64.urlsafe_b64decode(json.loads(req.content)["raw"])
            if key == "gmail"
            else base64.b64decode(req.content)
        )
        assert any(
            p["content-id"] == "<test@local>" for p in message_from_bytes(raw).walk()
        )
    elif key == "azure_email":
        assert json.loads(req.content)["attachments"][0]["contentId"] == "test@local"
        assert req.headers["authorization"].startswith("HMAC-SHA256 ")
    elif key == "apns":
        assert req.url.host == "api.sandbox.push.apple.com"
        assert req.headers["authorization"].count(".") == 2
        assert json.loads(req.content)["aps"]["alert"]["body"] == "Welcome"
    elif key == "expo":
        assert json.loads(req.content)["to"] == msg.token
    else:
        assert json.loads(req.content)["include_subscription_ids"] == [msg.token]


@pytest.mark.parametrize(
    "status,code",
    [
        (429, "rate_limited"),
        (401, "authentication_failed"),
        (503, "send_outcome_unknown"),
    ],
)
def test_failure(adapter, monkeypatch, status, code):
    provider, msg = adapter
    capture(monkeypatch, httpx.Response(status))
    with pytest.raises(ProviderError) as error:
        provider.send(msg)
    assert error.value.code == code
    assert error.value.uncertain == (status == 503)


def test_token_and_size_validation(adapter, monkeypatch):
    provider, msg = adapter
    if isinstance(msg, PushMessage):
        calls = capture(monkeypatch, httpx.Response(200))
        for bad in [
            msg.model_copy(update={"token": "bad"}),
            msg.model_copy(update={"body": "a" * 4096}),
        ]:
            with pytest.raises(ProviderError, match="invalid_message"):
                provider.send(bad)
        assert calls == []
