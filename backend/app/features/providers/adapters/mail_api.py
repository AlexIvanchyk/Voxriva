"""Transactional email APIs. One request per attempt, no account-read privileges."""

import base64
import re
from abc import abstractmethod
from typing import Any, ClassVar, Literal

import httpx
from pydantic import Field, SecretStr, field_validator

from backend.app.features.identity.schemas import Email
from backend.app.shared.provider_contract import (
    BaseProvider,
    Capabilities,
    EmailMessage,
    InlineImage,
    ProviderConfig,
    ProviderError,
    ProviderResult,
    RenderedMessage,
)


class MailConfig(ProviderConfig):
    sender: Email = Field(title="Verified sender email")
    api_key: SecretStr = Field(
        title="API key",
        description="Enter the raw key without an authorization prefix.",
    )
    timeout: int = Field(default=10, ge=1, le=15, title="Network timeout (seconds)")

    @field_validator("api_key", "secret_key", check_fields=False)
    @classmethod
    def credential(cls, value: SecretStr) -> SecretStr:
        if not re.fullmatch(r"[!-~]{1,4096}", value.get_secret_value()):
            raise ValueError("Invalid credential")
        return value

    @field_validator("sender")
    @classmethod
    def single_sender(cls, value: str) -> str:
        if not single_address(value):
            raise ValueError("Use one plain sender address")
        return value


def single_address(value: str) -> bool:
    # Some APIs accept comma-separated lists in one field.
    return bool(re.fullmatch(r"[^\s,;<>@\x00-\x1f]+@[^\s,;<>@\x00-\x1f]+", value))


class PostmarkConfig(MailConfig):
    api_key: SecretStr = Field(title="Server API token")


class RegionalConfig(MailConfig):
    region: Literal["US", "EU"] = Field(default="US", title="Sending region")


class MailgunConfig(RegionalConfig):
    domain: str = Field(
        title="Sending domain",
        max_length=253,
        pattern=r"^([a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}$",
    )


class MailjetConfig(MailConfig):
    secret_key: SecretStr = Field(title="Secret key")


class ZeptoMailConfig(MailConfig):
    api_key: SecretStr = Field(
        title="Send mail token", description="Omit the Zoho-enczapikey prefix."
    )
    region: Literal["com", "eu", "in"] = Field(
        default="com", title="Data center domain suffix"
    )


def filename(image: InlineImage) -> str:
    return image.cid.partition("@")[0] + "." + image.media_type.split("/")[1]


def body(
    message: EmailMessage, text: str = "text", html: str = "html"
) -> dict[str, str]:
    return {
        key: value
        for key, value in ((text, message.text), (html, message.html))
        if value
    }


def attachment(image: InlineImage) -> dict[str, str]:
    return {
        "content": image.content_base64,
        "filename": filename(image),
        "type": image.media_type,
        "disposition": "inline",
        "content_id": image.cid,
    }


def check_status(response: httpx.Response) -> None:
    status = response.status_code
    if response.is_success:
        return
    if status == 429:
        delay = response.headers.get("Retry-After", "")
        raise ProviderError(
            "rate_limited",
            True,
            uncertain=False,
            retry_after=min(3600, max(1, int(delay)))
            if re.fullmatch("[0-9]{1,9}", delay)
            else 60,
        )
    if 400 <= status < 500 and status != 408:
        code = {401: "authentication_failed", 403: "permission_denied"}.get(
            status, "message_rejected"
        )
        raise ProviderError(code, uncertain=False)
    raise ProviderError("send_outcome_unknown")


class MailAPI(BaseProvider):
    channel: ClassVar[Literal["email", "push"]] = "email"
    capabilities = Capabilities(test_connection=False)
    config_model: ClassVar[type[MailConfig]] = MailConfig

    def test_connection(self) -> ProviderResult:
        raise ProviderError("capability_unavailable", uncertain=False)

    @property
    def settings(self) -> MailConfig:
        return self.config_model.model_validate(self.config)

    @property
    def token(self) -> str:
        return self.settings.api_key.get_secret_value()

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        headers = kwargs.pop("headers", {})
        if not headers and "auth" not in kwargs:
            headers["Authorization"] = "Bearer " + self.token
        headers["Accept"] = "application/json"
        try:
            with httpx.Client(
                timeout=self.settings.timeout, trust_env=False, follow_redirects=False
            ) as client:
                response = client.post(url, headers=headers, **kwargs)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            raise ProviderError("connection_failed", True, uncertain=False) from None
        except httpx.HTTPError:
            raise ProviderError("send_outcome_unknown") from None
        check_status(response)
        return response

    @abstractmethod
    def submit(self, message: EmailMessage) -> object: ...

    def send(self, message: RenderedMessage) -> ProviderResult:
        if not isinstance(message, EmailMessage):
            raise ProviderError("unsupported_channel", uncertain=False)
        if (
            not single_address(message.recipient)
            or not (message.text or message.html)
            or any(
                not re.fullmatch(r"[a-zA-Z0-9_.@-]{1,150}", image.cid)
                for image in message.images
            )
        ):
            raise ProviderError("invalid_message", uncertain=False)
        try:
            identifier = self.submit(message)
        except (
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
            RecursionError,
        ):
            raise ProviderError("send_outcome_unknown") from None
        if not isinstance(identifier, str) or not re.fullmatch(
            r"[A-Za-z0-9.@_+:=<>/-]{1,200}", identifier
        ):
            raise ProviderError("send_outcome_unknown")
        return ProviderResult(
            status="accepted",
            message_id=identifier,
            message=f"{self.name} accepted the email. Inbox delivery is unconfirmed.",
        )


class ResendProvider(MailAPI):
    key = "resend"
    name = "Resend"

    def submit(self, message: EmailMessage) -> object:
        payload: dict[str, Any] = {
            "from": self.settings.sender,
            "to": [message.recipient],
            "subject": message.subject,
            **body(message),
        }
        if message.images:
            payload["attachments"] = [
                {
                    "filename": filename(i),
                    "content": i.content_base64,
                    "content_id": i.cid,
                    "content_type": i.media_type,
                }
                for i in message.images
            ]
        return self.post("https://api.resend.com/emails", json=payload).json()["id"]


class PostmarkProvider(MailAPI):
    key = "postmark"
    name = "Postmark"
    config_model = PostmarkConfig

    def submit(self, message: EmailMessage) -> object:
        payload: dict[str, Any] = {
            "From": self.settings.sender,
            "To": message.recipient,
            "Subject": message.subject,
            **body(message, "TextBody", "HtmlBody"),
        }
        if message.images:
            payload["Attachments"] = [
                {
                    "Name": filename(i),
                    "Content": i.content_base64,
                    "ContentType": i.media_type,
                    "ContentID": "cid:" + i.cid,
                }
                for i in message.images
            ]
        result = self.post(
            "https://api.postmarkapp.com/email",
            json=payload,
            headers={"X-Postmark-Server-Token": self.token},
        ).json()
        if result["ErrorCode"] != 0:
            raise ProviderError("message_rejected", uncertain=False)
        return result["MessageID"]


class SendGridProvider(MailAPI):
    key = "sendgrid"
    name = "Twilio SendGrid"
    config_model = RegionalConfig

    def submit(self, message: EmailMessage) -> object:
        config = RegionalConfig.model_validate(self.config)
        payload: dict[str, Any] = {
            "from": {"email": config.sender},
            "personalizations": [{"to": [{"email": message.recipient}]}],
            "subject": message.subject,
            "content": [
                {"type": mime, "value": value}
                for mime, value in body(message, "text/plain", "text/html").items()
            ],
        }
        if message.images:
            payload["attachments"] = [attachment(i) for i in message.images]
        host = "api.eu.sendgrid.com" if config.region == "EU" else "api.sendgrid.com"
        response = self.post(f"https://{host}/v3/mail/send", json=payload)
        if response.status_code != 202:
            raise ProviderError("send_outcome_unknown")
        return response.headers.get("X-Message-Id")


class MailgunProvider(MailAPI):
    key = "mailgun"
    name = "Mailgun"
    config_model = MailgunConfig

    def submit(self, message: EmailMessage) -> object:
        config = MailgunConfig.model_validate(self.config)
        fields = {
            "from": config.sender,
            "to": message.recipient,
            "subject": message.subject,
            **body(message),
        }
        files: list[tuple[str, tuple[None, str] | tuple[str, bytes, str]]] = []
        for image in message.images:
            if "html" in fields:
                fields["html"] = fields["html"].replace(
                    "cid:" + image.cid, "cid:" + filename(image)
                )
            files.append(
                (
                    "inline",
                    (
                        filename(image),
                        base64.b64decode(image.content_base64, validate=True),
                        image.media_type,
                    ),
                )
            )
        files.extend((key, (None, value)) for key, value in fields.items())
        host = "api.eu.mailgun.net" if config.region == "EU" else "api.mailgun.net"
        return self.post(
            f"https://{host}/v3/{config.domain}/messages",
            auth=("api", self.token),
            files=files,
        ).json()["id"]


class BrevoProvider(MailAPI):
    key = "brevo"
    name = "Brevo"

    def submit(self, message: EmailMessage) -> object:
        if message.images:
            raise ProviderError("inline_images_unsupported", uncertain=False)
        payload = {
            "sender": {"email": self.settings.sender},
            "to": [{"email": message.recipient}],
            "subject": message.subject,
            **body(message, "textContent", "htmlContent"),
        }
        return self.post(
            "https://api.brevo.com/v3/smtp/email",
            headers={"api-key": self.token},
            json=payload,
        ).json()["messageId"]


class MailerSendProvider(MailAPI):
    key = "mailersend"
    name = "MailerSend"

    def submit(self, message: EmailMessage) -> object:
        payload: dict[str, Any] = {
            "from": {"email": self.settings.sender},
            "to": [{"email": message.recipient}],
            "subject": message.subject,
            **body(message),
        }
        if message.images:
            payload["attachments"] = [
                {
                    "filename": filename(i),
                    "content": i.content_base64,
                    "disposition": "inline",
                    "id": i.cid,
                }
                for i in message.images
            ]
        response = self.post("https://api.mailersend.com/v1/email", json=payload)
        if response.status_code != 202:
            raise ProviderError("send_outcome_unknown")
        if "x-message-id" not in response.headers and response.content:
            if any(
                warning["type"] == "ALL_SUPPRESSED"
                for warning in response.json()["warnings"]
            ):
                raise ProviderError("message_rejected", uncertain=False)
        return response.headers.get("x-message-id")


class MailjetProvider(MailAPI):
    key = "mailjet"
    name = "Mailjet"
    config_model = MailjetConfig

    def submit(self, message: EmailMessage) -> object:
        config = MailjetConfig.model_validate(self.config)
        payload: dict[str, Any] = {
            "From": {"Email": config.sender},
            "To": [{"Email": message.recipient}],
            "Subject": message.subject,
            **body(message, "TextPart", "HTMLPart"),
        }
        if message.images:
            payload["InlinedAttachments"] = [
                {
                    "Filename": filename(i),
                    "Base64Content": i.content_base64,
                    "ContentType": i.media_type,
                    "ContentID": i.cid,
                }
                for i in message.images
            ]
        result = self.post(
            "https://api.mailjet.com/v3.1/send",
            auth=(self.token, config.secret_key.get_secret_value()),
            json={"Messages": [payload]},
        ).json()["Messages"][0]
        if result["Status"] == "error":
            raise ProviderError("message_rejected", uncertain=False)
        if result["Status"] != "success":
            raise ProviderError("send_outcome_unknown")
        return result["To"][0]["MessageUUID"]


class MailtrapProvider(MailAPI):
    key = "mailtrap"
    name = "Mailtrap Email Sending"

    def submit(self, message: EmailMessage) -> object:
        payload: dict[str, Any] = {
            "from": {"email": self.settings.sender},
            "to": [{"email": message.recipient}],
            "subject": message.subject,
            **body(message),
        }
        if message.images:
            payload["attachments"] = [attachment(i) for i in message.images]
        result = self.post("https://send.api.mailtrap.io/api/send", json=payload).json()
        if result["success"] is not True:
            raise ProviderError("message_rejected", uncertain=False)
        identifiers = result["message_ids"]
        if not isinstance(identifiers, list) or len(identifiers) != 1:
            raise ProviderError("send_outcome_unknown")
        return identifiers[0]


class ZeptoMailProvider(MailAPI):
    key = "zeptomail"
    name = "Zoho ZeptoMail"
    config_model = ZeptoMailConfig

    def submit(self, message: EmailMessage) -> object:
        config = ZeptoMailConfig.model_validate(self.config)
        payload: dict[str, Any] = {
            "from": {"address": config.sender},
            "to": [{"email_address": {"address": message.recipient}}],
            "subject": message.subject,
            **body(message, "textbody", "htmlbody"),
        }
        if message.images:
            payload["inline_images"] = [
                {
                    "name": filename(i),
                    "content": i.content_base64,
                    "mime_type": i.media_type,
                    "cid": i.cid,
                }
                for i in message.images
            ]
        result = self.post(
            f"https://api.zeptomail.{config.region}/v1.1/email",
            headers={"Authorization": "Zoho-enczapikey " + self.token},
            json=payload,
        ).json()
        if result["data"][0]["code"] != "EM_104":
            raise ProviderError("send_outcome_unknown")
        return result["request_id"]


MAIL_PROVIDERS = (
    ResendProvider,
    PostmarkProvider,
    SendGridProvider,
    MailgunProvider,
    BrevoProvider,
    MailerSendProvider,
    MailjetProvider,
    MailtrapProvider,
    ZeptoMailProvider,
)
