# Changelog

User-visible changes, compatibility breaks, migration requirements and deprecations
are recorded here. Releases remain prereleases; see
[release status](docs/release-status.md) for actual artifact availability.

## Unreleased

## 0.5.0 — prerelease candidate

- Change your own password while preserving MFA and revoking other sessions.
- Configure dashboard email defaults, send test drafts and invite project members using an English invitation or a published copy.
- Add twelve email and three push integrations. Delivery API v1 accepts Expo tokens.
- Apply `0015_dashboard_mail` with the matching API, relay, workers and MCP. Check the trusted public URL before inviting members.

See the [0.5.0 release notes](docs/releases/0.5.0.md).

## 0.4.0 — prerelease

- Installation administrators can grant the same role to existing members in the dashboard. Operators can create an administrator with `voxriva-admin --email EMAIL`.
- Repeated template previews can reuse an account-scoped result. Fresh renders spend less CPU on startup, schema checks, image decoding and literal fields.
- Added Docker demo setup and troubleshooting guidance, and automated candidate packaging after main CI.

See the [0.4.0 release notes](docs/releases/0.4.0.md).

## 0.3.0 — prerelease

- Route MCP template authoring through the Voxriva API, which owns database
  access, rendering and audit records. Upgrade the application, MCP image and
  Compose overlay together.
- Create templates, add languages and fork branches from MCP. Read saved drafts
  and immutable versions, review diffs and previews, then save approved draft
  replacements with revision checks.
- Confirm publication, deployment, promotion and rollback through MCP with separate
  credential scopes and live role checks. Installation administrators can opt in
  to the global template library.
- Create separate Delivery and Template / MCP credentials in the dashboard and
  open connection instructions for the chosen credential type.
- Bundle matching application and MCP images with the operator Compose files.
  See [release notes](docs/releases/0.3.0.md) for deployment details.

## 0.2.0 — prerelease

- Create multiple reusable email layouts with independent publications and deployments.
  Templates can follow the active layout or pin a published version. Acceptance
  records both versions for queued delivery and retries.
- View published template versions beside the language selector and return to
  unsaved work in the Draft Editor.
- Discover layouts and preview in an explicit environment through Voxriva MCP.
- Apply migration `0014_email_layouts` with the coordinated upgrade procedure.
  See [release notes](docs/releases/0.2.0.md) for container artifacts and upgrade steps.

## 0.1.1 — container and SDK distribution

- Versioned linux/amd64 application and MCP images, promoted from the exact tested candidate.
- An operator download that starts the local email example without a checkout or build.
- Python SDK wheel and sdist, clean installation checks on Python 3.10/3.13 and OIDC publishing through TestPyPI to PyPI.
- Retained dependency notices/source inventories in both images; jsonschema uses its supported `format-nongpl` extra for URI/IRI validation.

No database migrations or Delivery v1 contract changes. See
[release notes](docs/releases/0.1.1.md).

## 0.1.0 — source prerelease

This release distributes source code and operator documentation. It does not
announce published container images, a PyPI package or a running production
installation. See [release notes](docs/releases/0.1.0.md).

### Added

- A repository-root product README with local setup and a Python delivery example.
- Dashboard, MCP walkthrough, self-hosting and release/compatibility guides.
- Contribution, support, security and community guidelines, plus issue/PR templates.
- CI, an explicit source-prerelease workflow, separate gated GHCR publication and
  documentation Pages deployment workflows.

### Changed

- The documentation landing page now leads with product benefits, dashboard,
  API/SDK/MCP entry points and a local-start route.
- Local onboarding now covers source checkout, dashboard/inbox inspection,
  the first API request and scoped cleanup in one quickstart.
- Detailed capabilities and runtime topology have dedicated reference routes.
- License scope now explicitly distinguishes MIT own code from Redis 7.4 and
  other third-party redistribution requirements.

### Release preparation

Public artifact namespaces, production platform commitments and dependency
redistribution review remain open. See [release status](docs/release-status.md).
