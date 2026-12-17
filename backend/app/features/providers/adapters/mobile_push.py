"""One device per send. Never follow redirects or replay uncertain sends."""

import base64
import json
import re
import time
from typing import Any, ClassVar, Literal

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils
from pydantic import Field, SecretStr, field_validator

from backend.app.features.providers.adapters.mail_api import check_status
from backend.app.shared.provider_contract import (
    BaseProvider,
    Capabilities,
    ProviderConfig,
    ProviderError,
    ProviderResult,
    PushMessage,
    RenderedMessage,
)


class MobileConfig(ProviderConfig):
    timeout: int = Field(default=10, ge=1, le=15)


class ExpoConfig(MobileConfig):
    access_token: SecretStr | None = Field(
        default=None, title="Expo access token", min_length=1, max_length=4096
    )


UUID_PATTERN = r"^[a-fA-F0-9]{8}-(?:[a-fA-F0-9]{4}-){3}[a-fA-F0-9]{12}$"


class OneSignalConfig(MobileConfig):
    app_id: str = Field(pattern=UUID_PATTERN, title="App ID")
    api_key: SecretStr = Field(title="App API key", min_length=1, max_length=4096)


def signing_key(secret: SecretStr) -> ec.EllipticCurvePrivateKey:
    key = serialization.load_pem_private_key(
        secret.get_secret_value().encode(), password=None
    )
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(
        key.curve, ec.SECP256R1
    ):
        raise ValueError("Provide a P-256 key")
    return key


class AppleConfig(MobileConfig):
    team_id: str = Field(pattern="^[A-Z0-9]{10}$", title="Team ID")
    key_id: str = Field(pattern="^[A-Z0-9]{10}$", title="Key ID")
    topic: str = Field(pattern=r"^[a-zA-Z0-9.-]{1,255}$", title="App bundle ID")
    environment: Literal["sandbox", "production"] = "sandbox"
    private_key: SecretStr = Field(
        title="APNs signing key (.p8)",
        json_schema_extra={"format": "textarea"},
        max_length=4096,
    )

    @field_validator("private_key")
    @classmethod
    def validate_key(cls, secret: SecretStr) -> SecretStr:
        try:
            signing_key(secret)
        except Exception:
            raise ValueError("Invalid Apple key") from None
        return secret


def token_valid(key: str, token: str) -> bool:
    patterns = {
        "apns": r"[a-fA-F0-9]{64}",
        "expo": r"Expo(?:nent)?PushToken\[[a-zA-Z0-9_-]+\]",
        "onesignal": UUID_PATTERN,
    }
    if key in patterns:
        return bool(re.fullmatch(patterns[key], token))
    return key != "fcm" or "[" not in token


def encode(value: bytes) -> bytes:
    return base64.urlsafe_b64encode(value).rstrip(b"=")


def jwt(config: AppleConfig) -> str:
    header = encode(json.dumps({"alg": "ES256", "kid": config.key_id}).encode())
    claims = encode(
        json.dumps({"iss": config.team_id, "iat": int(time.time())}).encode()
    )
    data = header + b"." + claims
    signature = signing_key(config.private_key).sign(data, ec.ECDSA(hashes.SHA256()))
    r, s = utils.decode_dss_signature(signature)
    return (data + b"." + encode(r.to_bytes(32) + s.to_bytes(32))).decode()


class MobileProvider(BaseProvider):
    channel: ClassVar[Literal["email", "push"]] = "push"
    capabilities = Capabilities(test_connection=False)
    config_model: ClassVar[type[MobileConfig]] = MobileConfig

    def test_connection(self) -> ProviderResult:
        raise ProviderError("capability_unavailable", uncertain=False)

    def payload(self, message: RenderedMessage) -> bytes:
        if (
            not isinstance(message, PushMessage)
            or not token_valid(self.key, message.token)
            or not message.title
            or not message.body
        ):
            raise ProviderError("invalid_message", uncertain=False)
        payload: dict[str, Any]
        config = self.config
        if isinstance(config, AppleConfig):
            if "aps" in message.data:
                raise ProviderError("invalid_message", uncertain=False)
            payload = {
                "aps": {"alert": {"title": message.title, "body": message.body}},
                **message.data,
            }
        elif isinstance(config, ExpoConfig):
            payload = {
                "to": message.token,
                "title": message.title,
                "body": message.body,
                "data": message.data,
            }
        elif isinstance(config, OneSignalConfig):
            payload = {
                "app_id": config.app_id,
                "include_subscription_ids": [message.token],
                "headings": {"en": message.title},
                "contents": {"en": message.body},
                "data": message.data,
            }
        else:
            raise ProviderError("invalid_message", uncertain=False)
        raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
        if len(raw) > 4096:
            raise ProviderError("invalid_message", uncertain=False)
        return raw

    def send(self, message: RenderedMessage) -> ProviderResult:
        raw = self.payload(message)
        assert isinstance(message, PushMessage)
        headers = {"Content-Type": "application/json"}
        config = self.config
        if isinstance(config, AppleConfig):
            host = (
                "api.sandbox.push.apple.com"
                if config.environment == "sandbox"
                else "api.push.apple.com"
            )
            url = f"https://{host}/3/device/{message.token}"
            headers.update(
                {
                    "authorization": "bearer " + jwt(config),
                    "apns-topic": config.topic,
                    "apns-push-type": "alert",
                }
            )
        elif isinstance(config, ExpoConfig):
            url = "https://exp.host/--/api/v2/push/send"
            if config.access_token:
                headers["Authorization"] = (
                    "Bearer " + config.access_token.get_secret_value()
                )
        elif isinstance(config, OneSignalConfig):
            url = "https://api.onesignal.com/notifications?c=push"
            headers["Authorization"] = "Key " + config.api_key.get_secret_value()
        else:
            raise ProviderError("invalid_message", uncertain=False)
        if any(not re.fullmatch(r"[ -~]+", value) for value in headers.values()):
            raise ProviderError("invalid_message", uncertain=False)
        try:
            with httpx.Client(
                timeout=config.timeout,
                http2=self.key == "apns",
                trust_env=False,
                follow_redirects=False,
            ) as client:
                response = client.post(url, headers=headers, content=raw)
            if response.status_code == 410:
                raise ProviderError("device_unregistered", uncertain=False)
            check_status(response)
            if self.key == "apns":
                identifier = response.headers.get("apns-id")
            elif self.key == "expo":
                ticket = response.json()["data"]
                if isinstance(ticket, list):
                    ticket = ticket[0]
                if ticket["status"] == "error":
                    code = ticket.get("details", {}).get("error")
                    raise ProviderError(
                        "device_unregistered"
                        if code == "DeviceNotRegistered"
                        else "message_rejected",
                        uncertain=False,
                    )
                identifier = ticket["id"] if ticket["status"] == "ok" else None
            else:
                identifier = response.json()["id"]
                if identifier == "":
                    raise ProviderError("device_unregistered", uncertain=False)
            if not isinstance(identifier, str) or not re.fullmatch(
                r"[a-zA-Z0-9_-]{1,200}", identifier
            ):
                raise ProviderError("send_outcome_unknown")
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            raise ProviderError("connection_failed", True, uncertain=False) from None
        except (
            httpx.HTTPError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
        ):
            raise ProviderError("send_outcome_unknown") from None
        return ProviderResult(
            status="accepted",
            message_id=identifier,
            message=f"{self.name} accepted the push. Device delivery is unconfirmed.",
        )


class AppleProvider(MobileProvider):
    key = "apns"
    name = "Apple APNs"
    config_model = AppleConfig


class ExpoProvider(MobileProvider):
    key = "expo"
    name = "Expo Push"
    config_model = ExpoConfig


class OneSignalProvider(MobileProvider):
    key = "onesignal"
    name = "OneSignal"
    config_model = OneSignalConfig
