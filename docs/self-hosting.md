# Self-host Voxriva

Run the dashboard, API and delivery workers in your infrastructure. You control
the database, provider credentials, runtime data and backups. A local SMTP setup
needs no cloud account; SES and FCM use your own provider accounts.

## Pick an installation

| Goal | Route | What you get |
| --- | --- | --- |
| Try the product and send a local email | [Quickstart](quickstart.md) | Prebuilt Compose stack, fictional workspace and Mailpit inbox |
| Develop or configure a persistent local workspace | [Configuration](configuration.md) | Local Compose or native development with explicit bootstrap and setup |
| Operate a real installation | [Production runbook](../PRODUCTION.md) | Single Linux Docker host, HTTPS, private database/broker, migrations and backup/restore tooling |

The production baseline is Docker Engine 28+ and Compose v2. Supply a hostname,
DNS and a matching TLS certificate; certificate renewal is managed outside the
stack. Production data tools need host Python 3.11+. Follow the runbook for
image preparation and secrets before starting services.

## What runs and what persists

| Component | Purpose | Operator responsibility |
| --- | --- | --- |
| Dashboard/API | Team administration, authoring and delivery requests | HTTPS ingress, access policy and protected metrics |
| PostgreSQL 17 | Content, sessions, notification/outbox records and history | Persistent storage, capacity, migrations and backup/restore |
| Redis broker | ID-only task transport | Private access and isolated transport state during restore |
| Relay, email and push workers | Dispatch and channel-specific delivery | Health checks, provider quotas and backlog monitoring |
| Encryption keyring | Decryption of credentials, retained runtime data and MFA material | Back up the complete keyring with the matching database |
| Optional MCP process | Scoped template authoring for an AI client | Matching API release, API origin, and management credential |

Production publishes HTTPS only. Database and Redis ports stay private. Mailpit
belongs to local evaluation, and no hosted control plane or telemetry account is
required. The default Redis 7.4 image has source-available license terms; see
[license scope](release-status.md#license-scope) before choosing your stack.

## Plan capacity and maintenance

### CPU and memory by container

For a light evaluation or a small team with occasional previews and email
delivery, start testing on a host with **2 vCPU and 2 GiB RAM**. The production
Compose stack with MCP completed a light test with all containers sharing the
same two vCPUs on Linux arm64 under Docker Desktop. The production containers
together reached about **1.15 vCPU and 848 MiB RAM** in the samples. A larger
database, sustained delivery or simultaneous previews can need more headroom.

The test ran one instance of each service with default worker concurrency. It
sampled idle usage and a run with five previews, five emails with inline
images delivered to local Mailpit, and one authenticated MCP read. The push
worker ran its health checks, and push delivery was outside this test.

The Compose files let containers share CPU and memory. The sampled peaks below
occurred at different times. The request examples are starting points for one
replica per service in a custom Kubernetes deployment with similar traffic.
Validate those requests under real load in your cluster.

| Compose service | Sampled peak CPU | Sampled peak RAM | Example CPU request | Example RAM request |
| --- | ---: | ---: | ---: | ---: |
| `api` | 0.93 vCPU | 169 MiB | 250m | 256 MiB |
| `postgres` | 0.05 vCPU | 40 MiB | 100m | 128 MiB |
| `redis` | 0.03 vCPU | 10 MiB | 50m | 64 MiB |
| `relay` | 0.04 vCPU | 109 MiB | 50m | 160 MiB |
| `email-worker` | 0.28 vCPU | 223 MiB | 100m | 320 MiB |
| `push-worker` | 0.36 vCPU | 175 MiB | 50m for standby | 256 MiB for standby |
| `proxy` | 0.01 vCPU | 51 MiB | 25m | 96 MiB |
| `mcp` (optional) | 0.12 vCPU | 98 MiB | 50m | 160 MiB |
| `migrate` (one-shot) | 0.71 CPU-seconds total | 98 MiB | 100m | 128 MiB |
| `secrets-init` (local one-shot) | — | — | — | — |
| `mailpit` (local and test) | 0.02 vCPU | 15 MiB | — | — |
| `collector` (local monitoring) | — | — | — | — |

The running services with MCP total **675m CPU and 1,440 MiB RAM** in the
example requests. Kubernetes uses requests to schedule pods. A container can
burst above its CPU request when the node has spare capacity and its CPU limit
allows it. Some platforms bill for pod requests and may raise small requests to
their admission minimums. Check the effective requests and limits after admission
and the provider's billing rules. See [Kubernetes resource requests](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/),
[GKE Autopilot admission rules](https://docs.cloud.google.com/kubernetes-engine/docs/concepts/autopilot-resource-requests)
and [GKE pod-based billing](https://cloud.google.com/kubernetes-engine/pricing#autopilot-mode).

Run the schema migration once as a separate Job before rolling out the
application. The migration figure records total CPU time and peak container
memory for Alembic against a fresh database. Treat the Job's request as
temporary. Rehearse upgrades against a copy of your database and size
PostgreSQL separately for SQL work, indexes, retained data and backups. Where
cluster policy permits CPU bursting, leave the Job's CPU limit unset or size it
separately. A tight enforced limit can make a short migration run longer. See
[Kubernetes Jobs](https://kubernetes.io/docs/concepts/workloads/controllers/job/).

Use `docker stats` to repeat the measurements during representative previews,
delivery bursts and queue recovery. Watch API latency, queue age and
out-of-memory restarts. Allow extra Redis memory for append-only file rewrites
and count data stored on `tmpfs` against memory when using it in tests. If a
delivery queue falls behind, check provider quotas and database capacity before
increasing worker concurrency or replicas. See the [Docker stats reference](https://docs.docker.com/reference/cli/docker/container/stats/)
and [Redis administration guide](https://redis.io/docs/latest/operate/oss_and_stack/management/admin/).

This is a single-host Compose topology. Plan migration/backup/restore maintenance
windows. An HA database, ingress, autoscaling and Kubernetes/Helm deployment are
outside the shipped setup. External PostgreSQL or Redis needs an explicit
configuration and separately tested backup workflow. See
[external dependencies](configuration.md#external-postgresql-and-redis).

## Before using real data

Follow the production runbook to create private secrets and an administrator,
configure your provider and exact binding, publish/deploy a template and issue
an environment Delivery key. Verify readiness, a test delivery, protected metrics
and a database/keyring restore in your own deployment. Keep the runbook available
for [backup, restore and upgrades](../PRODUCTION.md).
