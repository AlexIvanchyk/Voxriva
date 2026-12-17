# Transactional email APIs

Use a verified sender and a key with permission to send from that address. Enter one plain email address in `sender` and the raw credential in `api_key`. Omit authorization prefixes such as `Bearer`. The network timeout defaults to 10 seconds and accepts 1–15 seconds.

| Provider and key | Credential and other settings |
| --- | --- |
| [Resend](https://resend.com/docs/api-reference/emails/send-email) · `resend` | API key with sending access |
| [Postmark](https://postmarkapp.com/developer/api/email-api) · `postmark` | Server API token for the sending server |
| [Twilio SendGrid](https://www.twilio.com/docs/sendgrid/api-reference/mail-send/mail-send) · `sendgrid` | API key with Mail Send permission. Set `region` to `US` (default) or `EU`. |
| [Mailgun](https://documentation.mailgun.com/docs/mailgun/user-manual/sending-messages/send-attachments) · `mailgun` | Domain sending key. Set `domain` to the verified sending domain, such as `mg.example.org`, and `region` to `US` (default) or `EU`. |
| [Brevo](https://developers.brevo.com/reference/sendtransacemail) · `brevo` | API v3 key. Use a template without inline images. |
| [MailerSend](https://developers.mailersend.com/api/v1/email) · `mailersend` | API token with email sending permission |
| [Mailjet](https://dev.mailjet.com/email/guides/send-api-v31/) · `mailjet` | Enter the API key and its matching `secret_key`. Uses the standard api.mailjet.com endpoint. |
| [Mailtrap Email Sending](https://mailtrap.io/postmark-migration/) · `mailtrap` | API token for the live transactional sending stream. This sends real mail outside Email Sandbox. |
| [Zoho ZeptoMail](https://www.zoho.com/zeptomail/help/api/email-sending.html) · `zeptomail` | Agent send mail token without the `Zoho-enczapikey` prefix. Match `region` to the API domain suffix, `com` (default), `eu` or `in`. |

## Verify a send

Use **Test email** with a mailbox you control. This sends a real message and may consume quota. These adapters do not request account read privileges, test connections separately or offer a validation-only send.

All nine support plain text and HTML. Eight support [inline images](email-images.md). Mailgun uses the attachment filename for each CID reference. Brevo rejects messages with inline images before sending because its transactional send schema lacks a field for the content ID.

Acceptance means the API returned a successful submission identifier. ZeptoMail returns a request ID. These adapters do not confirm inbox delivery. Check the provider's activity log and the recipient mailbox. If the connection drops during submission or the response is ambiguous, check activity before retrying to avoid duplicate messages.

## OAuth and Azure email

| Provider | Required settings |
| --- | --- |
| Microsoft Graph (`microsoft_graph`) | Set the tenant ID, OAuth client ID and client secret. Grant application Mail.Send only for the intended sending mailboxes. The sender identifies the mailbox. |
| Gmail (`gmail`) | Use an OAuth client ID and secret and an offline refresh token with gmail.send. The sender must be the authenticated mailbox or an authorized alias. |
| Azure Communication Services Email (`azure_email`) | Enter the resource name without a domain, the base64 access key and a sender from a connected domain. |

Graph and Gmail submit MIME with plain text, HTML and CID images. Graph limits the encoded request to 4 MB here. Gmail limits raw MIME to 35 MB. Azure uses signed JSON with inline content IDs and a 10 MB request limit. Voxriva's smaller [image limits](email-images.md) still apply. The test action sends a real message. OAuth access tokens are requested on demand.

## Mobile push

| Provider | Configuration | Delivery API and SDK device_token |
| --- | --- | --- |
| Apple APNs (`apns`) | Team ID, key ID, P-256 signing key in PEM format, bundle ID and sandbox or production environment | 64 hexadecimal characters for that app and environment |
| Expo Push (`expo`) | Expo access token if push security is enabled | ExpoPushToken or ExponentPushToken with the identifier in square brackets |
| OneSignal (`onesignal`) | App ID and app API key | Subscription UUID for the app |

Use one device per request. Keep the serialized payload under 4096 bytes and avoid the reserved APNs data key `aps`. APNs uses HTTP/2. Test pushes send to the device. Provider acceptance and Expo tickets do not confirm delivery. Secret fields are encrypted with the provider keyring. Create a new revision to rotate them.
