# Voxriva

**Self-hosted email and push notifications for your application.**

When a customer signs up, your app asks Voxriva to send a welcome message.
Your team can edit the wording, preview a translation and release or roll back
a version from the dashboard. The app keeps using the same template key.

**[Try the Docker demo](https://alexivanchyk.github.io/Voxriva/quickstart/#start-locally)** ·
[Explore the dashboard](https://alexivanchyk.github.io/Voxriva/dashboard/)

The demo sends a welcome email to a local inbox. Open it, change the subject
in the editor and see which version sent each message. You'll need Docker
with Compose v2 and Python 3.10+. The quickstart has commands for Linux x86-64
and Apple Silicon. No email provider account is needed.

[![Northstar email template and its personalized live preview in the dashboard](docs/assets/screenshots/email-preview.jpg)](https://alexivanchyk.github.io/Voxriva/dashboard/)

## What your team can do

- **Release content independently.** Preview with sample data, publish a version
  and choose when to activate it in each environment. Roll back to an earlier
  version from the same dashboard.
- **Use your own infrastructure and providers.** Run the dashboard and workers
  alongside your services. Send email through SMTP or Amazon SES and push
  through Firebase Cloud Messaging.
- **Trace a send.** Open a notification to see its template version, provider
  and delivery attempts. Your application can validate payloads before sending
  and use an idempotency key to retry the same request.

## Connect your application

Send the template key, recipient and data such as the customer's first name
through the HTTP API or Python SDK. An environment-scoped Delivery key
selects the project and environment. AI clients can work on templates through
MCP with a separate authoring credential.

[API and Python examples](https://alexivanchyk.github.io/Voxriva/journeys/integrate/) ·
[MCP setup](https://alexivanchyk.github.io/Voxriva/journeys/mcp/) ·
[Self-hosting](https://alexivanchyk.github.io/Voxriva/self-hosting/) ·
[Documentation](https://alexivanchyk.github.io/Voxriva/)

Voxriva's own code and documentation use the [MIT license](LICENSE). Dependencies
have their own terms, including the default Redis distribution. See
[release status and compatibility](https://alexivanchyk.github.io/Voxriva/release-status/),
[third-party notices](THIRD_PARTY_NOTICES.md) and the [contribution guide](CONTRIBUTING.md).
