# A dashboard for your team

Change notification content, manage releases and investigate delivery from one
web interface. Application code keeps calling a stable template key while your
team updates the content independently.

[Run the local example](quickstart.md) and open its printed dashboard URL. The
launcher prints the location of the private login file. The **Northstar Market**
workspace includes a template, an active deployment and a local inbox.
[Change the welcome subject and compare two received emails](quickstart.md#change-the-subject).

## Edit → preview → publish → deploy

1. Open **Templates** and select `northstar-welcome` in the example workspace.
2. Edit the subject, HTML/Jinja or plain text. Use typed variables and fictional
   test data to check the live preview. Previewing sends no email.
3. Save the draft. Review the preview and input contract, then publish an immutable
   version. Publishing leaves the active deployment unchanged.
4. Open **Deployments** to select the published version for the target environment
   and locale. Future accepted requests use that version; queued work keeps its
   original revisions. Select an earlier version to roll a target back.

[![HTML/Jinja source, variable insertion and rendered email preview](assets/screenshots/email-preview.jpg)](assets/screenshots/email-preview.jpg){ .doc-media-link }

*The email editor provides HTML/Jinja and plain-text code editing with a live
rendered preview, variable insertion and image upload.*

Languages and branches let you prepare another locale or version separately.
See [template contracts](journeys/email.md), [languages](journeys/languages.md)
and [version/deployment rules](journeys/lifecycle.md) for the complete workflow.

## See what ran and recover deliberately

Open **Notifications** to inspect an accepted request, its exact template/provider
revisions, status and attempts. Use **Operations** for backlog and worker health.
Authorized operators can replay eligible Failed notifications as new linked
records; Unknown outcomes require investigation before another send.

Sent records provider acceptance. Verified supported provider events can establish
Delivered or Bounced. [Delivery semantics](journeys/operate.md) explains those
states and the available recovery actions.

## Give each person the access they need

| Person | Typical work |
| --- | --- |
| Template editor | Edit connected content, preview, manage languages and prepare versions |
| Project administrator | Manage project members, environments, keys and provider bindings |
| Operator | Inspect delivery and replay eligible failures |
| Viewer | Read the content and operational information their project role permits |
| Installation administrator | Manage installation-wide settings and grant installation admin access in Members |

Memberships are independent per project. Shared-template writes check access
across every connected project. See [projects, members and keys](journeys/workspace.md)
and the [complete editor and permission reference](workspace-guide.md).

For application integration, open **API keys → Delivery → Examples**. For scoped
AI-assisted authoring, use **API keys → Template / MCP → Connect** and the
[MCP walkthrough](journeys/mcp.md). Accounts can enroll in [TOTP MFA](mfa.md).

## Dashboard email

Open **Email settings** to select separate test and invitation providers. An installation administrator can set shared defaults. A project administrator can override them for one project. Clear a project selection to inherit the installation value. Choose a specific configuration revision by its sender and revision number. New provider revisions and template publications leave your selection unchanged. If a revision becomes unavailable, select a replacement explicitly. Delivery API channel bindings are independent.

In **Templates**, open an email draft and check the preview. **Send test email** sends the current edits with the displayed branch and language, using the current test data or a saved scenario. Select the connected project for a shared draft. Editors can send to their own address through the configured test provider. Administrators can override the address and provider for that send. Check the recipient mailbox after provider acceptance. The test leaves saved drafts, deployed versions and delivery history unchanged.

**Templates → Voxriva invitation → View original** shows the English-only built-in template and fictional data. Choose **Customize**, select a project or installation, edit the copy and publish a version. Keep the three string variables and the acceptance block. Place `https://example.invalid/accept-invitation` on its own line in plain text and use `<a href="https://example.invalid/accept-invitation">Accept invitation</a>` in HTML. For the built-in button, keep the link and its inline style intact. You can edit the button label and the surrounding table colors. Use a standalone template without an external layout. Only real invitations receive a working link. Select the published language version in **Email settings**.

See [member invitations](workspace-guide.md#invite-by-email), [public URL setup](configuration.md#invitation-links), and [provider credentials](mail-api.md).
