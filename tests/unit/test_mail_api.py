import base64
import json

import httpx
import pytest
from pydantic import ValidationError

from backend.app.features.providers.adapters.mail_api import MAIL_PROVIDERS
from backend.app.features.providers.adapters.registry import secret_fields
from backend.app.shared.provider_contract import (
    EmailMessage,
    InlineImage,
    ProviderError,
    PushMessage,
)

ADAPTERS = {adapter.key: adapter for adapter in MAIL_PROVIDERS}
EMAIL = EmailMessage(
    recipient="recipient@example.org",
    subject="Olá",
    text="Plain message",
    html='<img src="cid:test@images.voxriva">',
    images=[
        InlineImage(
            cid="test@images.voxriva", media_type="image/png", content_base64="dGVzdA=="
        )
    ],
)
TEXT = EmailMessage(recipient=EMAIL.recipient, subject=EMAIL.subject, text=EMAIL.text)


def provider(key="resend", **values):
    cls = ADAPTERS[key]
    config = {"api_key": "token", "sender": "sender@example.org"}
    if key == "mailjet":
        config["secret_key"] = "secret"
    if key == "mailgun":
        config["domain"] = "mg.example.org"
    config.update(values)
    return cls(cls.config_model.model_validate(config))


@pytest.fixture
def capture(monkeypatch):
    client = httpx.Client
    requests = []

    def install(response):
        def handler(request):
            requests.append(request)
            if isinstance(response, Exception):
                raise response
            return response

        def create(**kwargs):
            assert kwargs == dict(trust_env=False, follow_redirects=False, timeout=10)
            return client(transport=httpx.MockTransport(handler), **kwargs)

        monkeypatch.setattr(httpx, "Client", create)
        return requests

    return install


def basic(token):
    return "Basic " + base64.b64encode(token.encode()).decode()


@pytest.mark.parametrize(
    ("key", "endpoint", "auth", "status", "result", "attachment_key", "cid_key"),
    [
        (
            "resend",
            "api.resend.com/emails",
            "Bearer token",
            200,
            {"id": "id1"},
            "attachments",
            "content_id",
        ),
        (
            "postmark",
            "api.postmarkapp.com/email",
            "token",
            200,
            {"MessageID": "id1", "ErrorCode": 0},
            "Attachments",
            "ContentID",
        ),
        (
            "sendgrid",
            "api.sendgrid.com/v3/mail/send",
            "Bearer token",
            202,
            None,
            "attachments",
            "content_id",
        ),
        (
            "mailgun",
            "api.mailgun.net/v3/mg.example.org/messages",
            basic("api:token"),
            200,
            {"id": "<id1@mg.example.org>"},
            None,
            None,
        ),
        (
            "brevo",
            "api.brevo.com/v3/smtp/email",
            "token",
            201,
            {"messageId": "<id1@brevo.com>"},
            None,
            None,
        ),
        (
            "mailersend",
            "api.mailersend.com/v1/email",
            "Bearer token",
            202,
            None,
            "attachments",
            "id",
        ),
        (
            "mailjet",
            "api.mailjet.com/v3.1/send",
            basic("token:secret"),
            200,
            {"Messages": [{"Status": "success", "To": [{"MessageUUID": "id1"}]}]},
            "InlinedAttachments",
            "ContentID",
        ),
        (
            "mailtrap",
            "send.api.mailtrap.io/api/send",
            "Bearer token",
            200,
            {"success": True, "message_ids": ["id1"]},
            "attachments",
            "content_id",
        ),
        (
            "zeptomail",
            "api.zeptomail.com/v1.1/email",
            "Zoho-enczapikey token",
            201,
            {"request_id": "id1", "data": [{"code": "EM_104"}]},
            "inline_images",
            "cid",
        ),
    ],
)
def test_send(capture, key, endpoint, auth, status, result, attachment_key, cid_key):
    requests = capture(
        httpx.Response(
            status,
            json=result,
            headers={"X-Message-Id": "id1"} if result is None else {},
        )
    )
    adapter = provider(key)
    assert secret_fields(type(adapter)) == (
        {"api_key", "secret_key"} if key == "mailjet" else {"api_key"}
    )
    assert not adapter.capabilities.test_connection and adapter.capabilities.test_send
    assert (
        not adapter.capabilities.validate_only
        and not adapter.capabilities.delivery_confirmation
    )
    with pytest.raises(ProviderError, match="capability_unavailable"):
        adapter.test_connection()
    response = adapter.send(TEXT if key == "brevo" else EMAIL)
    assert response.status == "accepted"
    assert response.message_id == {
        "mailgun": "<id1@mg.example.org>",
        "brevo": "<id1@brevo.com>",
    }.get(key, "id1")
    (request,) = requests
    assert request.method == "POST" and str(request.url) == "https://" + endpoint
    header = {"postmark": "X-Postmark-Server-Token", "brevo": "api-key"}.get(
        key, "Authorization"
    )
    assert request.headers[header] == auth
    raw = request.content.decode()
    for value in (EMAIL.recipient, EMAIL.subject, EMAIL.text, "sender@example.org"):
        assert value in raw
    assert "token" not in raw
    if key == "mailgun":
        assert 'name="inline"; filename="test.png"' in raw
        assert "cid:test.png" in raw and "test@images.voxriva" not in raw
        assert "Content-Type: image/png\r\n\r\ntest" in raw
    elif attachment_key:
        data = json.loads(raw)
        if key == "mailjet":
            data = data["Messages"][0]
        (attachment,) = data[attachment_key]
        assert (
            attachment[cid_key]
            == ("cid:" if key == "postmark" else "") + EMAIL.images[0].cid
        )
        assert EMAIL.images[0].content_base64 in attachment.values()
        assert "cid:test@images.voxriva" in raw


@pytest.mark.parametrize("key", ADAPTERS)
def test_malformed_success_is_uncertain(capture, key):
    capture(httpx.Response(202, content=b"secret malformed response"))
    with pytest.raises(ProviderError, match="^send_outcome_unknown$") as exc:
        provider(key).send(TEXT)
    assert exc.value.uncertain and not exc.value.retryable


@pytest.mark.parametrize(
    ("response", "code", "retryable", "uncertain"),
    [
        (httpx.Response(401), "authentication_failed", False, False),
        (httpx.Response(403), "permission_denied", False, False),
        (httpx.Response(422), "message_rejected", False, False),
        (
            httpx.Response(429, headers={"Retry-After": "120"}),
            "rate_limited",
            True,
            False,
        ),
        (
            httpx.Response(307, headers={"location": "https://example.net"}),
            "send_outcome_unknown",
            False,
            True,
        ),
        (httpx.Response(408), "send_outcome_unknown", False, True),
        (httpx.Response(503), "send_outcome_unknown", False, True),
        (httpx.ConnectTimeout("token"), "connection_failed", True, False),
        (httpx.ReadTimeout("token"), "send_outcome_unknown", False, True),
        (httpx.WriteError("token"), "send_outcome_unknown", False, True),
    ],
)
def test_errors(capture, response, code, retryable, uncertain):
    requests = capture(response)
    with pytest.raises(ProviderError) as exc:
        provider().send(TEXT)
    assert len(requests) == 1
    assert str(exc.value) == code
    assert exc.value.retryable == retryable
    assert exc.value.uncertain == uncertain
    if code == "rate_limited":
        assert exc.value.retry_after == 120


@pytest.mark.parametrize(
    ("key", "result"),
    [
        ("mailersend", {"warnings": [{"type": "ALL_SUPPRESSED"}]}),
        ("postmark", {"ErrorCode": 45}),
        ("mailjet", {"Messages": [{"Status": "error"}]}),
        ("mailtrap", {"success": False}),
    ],
)
def test_explicit_rejections(capture, key, result):
    capture(httpx.Response(202, json=result))
    with pytest.raises(ProviderError, match="message_rejected") as exc:
        provider(key).send(TEXT)
    assert not exc.value.uncertain


def test_preflight(capture):
    requests = capture(httpx.Response(200))
    for config in [
        {"domain": "../bad"},
        {"api_key": "key\nheader"},
        {"sender": "one,two@example.com"},
        {"region": "example.org"},
    ]:
        with pytest.raises(ValidationError):
            provider("mailgun", **config)
    with pytest.raises(ProviderError, match="inline_images_unsupported"):
        provider("brevo").send(EMAIL)
    with pytest.raises(ProviderError, match="unsupported_channel"):
        provider().send(PushMessage(token="a" * 20, title="title", body="body"))
    with pytest.raises(ProviderError, match="invalid_message"):
        provider().send(TEXT.model_copy(update={"recipient": "a,b@example.org"}))
    assert not requests
