---
title: Meet Voxriva
hide:
  - navigation
  - toc
---

<div class="home-intro" markdown>
<div class="home-copy" markdown>

# Change the message without shipping new code.

Voxriva is an open-source, self-hosted platform for email and push.
Your app requests a welcome message. Your team edits the template, previews
it with a customer's name and decides when the new version goes live.

[Try the Docker demo](quickstart.md#start-locally){ .md-button .md-button--primary }

The demo includes a welcome email and a local inbox. No provider account needed.

</div>
<div class="home-tour" markdown>

=== "Editor"

    [![Northstar's HTML editor beside the rendered welcome email for Sofia](assets/screenshots/email-preview.jpg)](assets/screenshots/email-preview.jpg){ .doc-media-link }

    See how the message reads with a customer's name before you publish.

=== "Inbox"

    [![A Northstar welcome email open in the local Mailpit inbox](assets/screenshots/mailpit.jpg)](assets/screenshots/mailpit.jpg){ .doc-media-link }

    Open the email in Mailpit, the local test inbox included in the Docker demo.

=== "Delivery history"

    [![Delivery details showing the template version, SMTP provider and successful attempt](assets/screenshots/delivery-details.jpg)](assets/screenshots/delivery-details.jpg){ .doc-media-link }

    See which template went out, which provider handled it and what happened.

</div>
</div>

## What changes for your team?

- **Editors can release a change themselves.** Try a translation, review the
  preview and activate a published version in staging. Production uses its
  current version until you choose to deploy there. [Tour the dashboard](dashboard.md).
- **Developers integrate once.** Send a template key, recipient and data through
  the HTTP API or Python SDK. Voxriva resolves the active version for that
  environment and language. [Send from your application](journeys/integrate.md).
- **Operators can investigate a specific message.** Follow its delivery attempts
  and provider response on your own installation. Bring your own SMTP, Amazon SES
  or Firebase Cloud Messaging credentials. [Explore self-hosting](self-hosting.md).

You can also [edit drafts with an AI client over MCP](journeys/mcp.md), explore
the [full capabilities](capabilities.md) or check the [available releases](release-status.md).
Voxriva's own code and documentation use the [MIT license](../LICENSE).
