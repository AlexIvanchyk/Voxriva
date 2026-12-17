"""OAuth mailboxes and Azure Communication Services."""

import base64
import hashlib
import hmac
import json
import re
from email.utils import formatdate
from urllib.parse import quote

from pydantic import Field, SecretStr, field_validator

from backend.app.features.providers.adapters.mail_api import (
    MailAPI,
    MailConfig,
    body,
    filename,
)
from backend.app.features.providers.adapters.smtp import build_mime
from backend.app.shared.provider_contract import EmailMessage, ProviderError


class OAuthConfig(MailConfig):
    client_id: str = Field(min_length=1, max_length=256, title="OAuth client ID")
    api_key: SecretStr = Field(title="OAuth client secret")


class GraphConfig(OAuthConfig):
    tenant_id: str = Field(
        pattern=r"^[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}$", title="Tenant ID"
    )


class GmailConfig(OAuthConfig):
    refresh_token: SecretStr = Field(
        min_length=1, max_length=4096, title="OAuth refresh token"
    )


class AzureConfig(MailConfig):
    resource: str = Field(
        pattern=r"^[a-zA-Z0-9][a-zA-Z0-9-]{0,62}$",
        title="Communication Services resource name",
    )
    api_key: SecretStr = Field(title="Base64 access key")

    @field_validator("api_key")
    @classmethod
    def valid_key(cls, key: SecretStr) -> SecretStr:
        base64.b64decode(key.get_secret_value(), validate=True)
        return key


class OAuthMail(MailAPI):
    def authorize(self, url: str, config: OAuthConfig, **fields: str) -> dict[str, str]:
        try:
            token = self.post(
                url,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                data={
                    "client_id": config.client_id,
                    "client_secret": self.token,
                    **fields,
                },
            ).json()["access_token"]
            if not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,16384}", token):
                raise ValueError
        except ProviderError as error:
            if error.code == "rate_limited":
                raise
            if error.uncertain or error.retryable:
                raise ProviderError(
                    "service_unavailable", True, uncertain=False
                ) from None
            raise ProviderError("authentication_failed", uncertain=False) from None
        except (ValueError, TypeError, KeyError):
            raise ProviderError("authentication_failed", uncertain=False) from None
        return {"Authorization": "Bearer " + token}


class GraphProvider(OAuthMail):
    key = "microsoft_graph"
    name = "Microsoft Graph"
    config_model = GraphConfig

    def submit(self, message: EmailMessage) -> object:
        config = GraphConfig.model_validate(self.config)
        mime = base64.b64encode(build_mime(config.sender, message).as_bytes())
        if len(mime) > 4_000_000:
            raise ProviderError("invalid_message", uncertain=False)
        headers = self.authorize(
            f"https://login.microsoftonline.com/{config.tenant_id}/oauth2/v2.0/token",
            config,
            grant_type="client_credentials",
            scope="https://graph.microsoft.com/.default",
        )
        response = self.post(
            f"https://graph.microsoft.com/v1.0/users/{quote(config.sender, safe='')}/sendMail",
            headers={**headers, "Content-Type": "text/plain"},
            content=mime,
        )
        if response.status_code != 202:
            raise ProviderError("send_outcome_unknown")
        return response.headers.get("request-id")


class GmailProvider(OAuthMail):
    key = "gmail"
    name = "Gmail"
    config_model = GmailConfig

    def submit(self, message: EmailMessage) -> object:
        config = GmailConfig.model_validate(self.config)
        mime = build_mime(config.sender, message).as_bytes()
        if len(mime) > 35_000_000:
            raise ProviderError("invalid_message", uncertain=False)
        headers = self.authorize(
            "https://oauth2.googleapis.com/token",
            config,
            grant_type="refresh_token",
            refresh_token=config.refresh_token.get_secret_value(),
        )
        return self.post(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
            headers=headers,
            json={"raw": base64.urlsafe_b64encode(mime).decode()},
        ).json()["id"]


class AzureProvider(MailAPI):
    key = "azure_email"
    name = "Azure Communication Services Email"
    config_model = AzureConfig

    def submit(self, message: EmailMessage) -> object:
        config = AzureConfig.model_validate(self.config)
        host = config.resource.lower() + ".communication.azure.com"
        path = "/emails:send?api-version=2023-03-31"
        payload = json.dumps(
            {
                "senderAddress": config.sender,
                "recipients": {"to": [{"address": message.recipient}]},
                "content": {
                    "subject": message.subject,
                    **body(message, "plainText", "html"),
                },
                "attachments": [
                    {
                        "name": filename(i),
                        "contentType": i.media_type,
                        "contentInBase64": i.content_base64,
                        "contentId": i.cid,
                    }
                    for i in message.images
                ],
            },
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode()
        if len(payload) > 10_000_000:
            raise ProviderError("invalid_message", uncertain=False)
        date = formatdate(usegmt=True)
        digest = base64.b64encode(hashlib.sha256(payload).digest()).decode()
        signed = f"POST\n{path}\n{date};{host};{digest}".encode()
        signature = base64.b64encode(
            hmac.digest(base64.b64decode(self.token), signed, "sha256")
        ).decode()
        headers = {
            "x-ms-date": date,
            "x-ms-content-sha256": digest,
            "Content-Type": "application/json",
            "Authorization": "HMAC-SHA256 SignedHeaders=x-ms-date;host;x-ms-content-sha256&Signature="
            + signature,
        }
        response = self.post("https://" + host + path, headers=headers, content=payload)
        if response.status_code != 202:
            raise ProviderError("send_outcome_unknown")
        return response.json()["id"]
