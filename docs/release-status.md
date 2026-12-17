# Release status and compatibility

**Voxriva 0.5.0** is available as a prerelease. Read the
[release notes and upgrade steps](releases/0.5.0.md) before applying
migration `0015_dashboard_mail`. The [Docker demo](quickstart.md#start-locally)
uses one operator download for both Linux AMD64 and ARM64.

## Where to get it

| Component | Distribution |
| --- | --- |
| Source | [0.5.0 prerelease](https://github.com/AlexIvanchyk/Voxriva/releases/tag/v0.5.0) and [tagged source](https://github.com/AlexIvanchyk/Voxriva/tree/v0.5.0) |
| Application | [`ghcr.io/alexivanchyk/voxriva:0.5.0`](https://github.com/AlexIvanchyk/Voxriva/pkgs/container/voxriva) for Linux AMD64 and ARM64 |
| MCP | [`ghcr.io/alexivanchyk/voxriva-mcp:0.5.0`](https://github.com/AlexIvanchyk/Voxriva/pkgs/container/voxriva-mcp) for Linux AMD64 and ARM64 |
| Operator download | [Voxriva-0.5.0-operator.tar.gz](https://github.com/AlexIvanchyk/Voxriva/releases/download/v0.5.0/Voxriva-0.5.0-operator.tar.gz) and [checksum](https://github.com/AlexIvanchyk/Voxriva/releases/download/v0.5.0/OPERATOR-SHA256SUMS) |
| Python delivery SDK | The 0.5.0 application includes the matching 0.5.0 wheel. The independently published package on PyPI is [`voxriva-sdk==0.1.1`](https://pypi.org/project/voxriva-sdk/0.1.1/). |
| Documentation | [Public documentation](https://alexivanchyk.github.io/Voxriva/) |

Runtime installation needs no maintainer-hosted control plane, telemetry account
or license-key activation. Cloud transports require your own provider accounts;
the local SMTP example works without them.

## License scope

Voxriva's own backend, dashboard, SDK and documentation use [MIT](../LICENSE).
You may use, modify and redistribute that code, including commercially, subject
to the license's notice requirements. Dependencies keep their upstream terms.

The shipped production Compose default is **Redis 7.4.7**. Redis 7.4 is offered
under **RSALv2 or SSPLv1**, which Redis identifies as source-available, non-open-source
licenses in its [official license table](https://redis.io/legal/licenses/).
The MIT application license does not make that default stack wholly OSI-licensed.
A different broker needs compatibility tests before being offered as an alternative.

The runtime uses jsonschema's supported `format-nongpl` extra with
`rfc3986-validator`, `rfc3987-syntax` and Lark for URI/IRI validation; `rfc3987`
is not part of the 0.1.1 runtime lock. Exact installed dependency notices, source
archives, upstream URLs/checksums and available native SBOMs are retained under
`/app/release-metadata/third-party` in each image and in candidate artifacts.
See [third-party notices](../THIRD_PARTY_NOTICES.md) for scope and upstream terms.
These materials document the distributed components; they are not a blanket legal opinion.

## Platform and operating scope

| Area | Current scope |
| --- | --- |
| CI target | Ubuntu 24.04 x86-64 and native ARM64 release builds, Python 3.13, Node.js 22 and pinned Chromium |
| Local example launcher | Host Python 3.10+ on macOS/Linux, Docker Engine and Compose v2. See the [platform-specific image and launcher pair](quickstart.md#start-locally). |
| Native development | Python 3.12+ and Node.js 22+; separately configured PostgreSQL/Redis |
| Delivery SDK | Python 3.10+ and HTTPX; sync and async clients |
| Production tooling | One Linux Docker host, Engine 28+, Compose v2, PostgreSQL 17, Redis and operator-supplied TLS; data tools need Python 3.11+ |
| Capacity and additional platforms | Minimum CPU/RAM, throughput, other OS guarantees and a production support matrix have not been published |

The CI target describes configured checks, not evidence that a particular commit
passed them. Use checks and runtime evidence for the exact revision/image you
intend to deploy. [Self-hosting](self-hosting.md) describes storage and maintenance.

## API, SDK and upgrade compatibility

The checked-in [Delivery v1 OpenAPI contract](../contracts/delivery-v1.openapi.json)
covers runtime send, validation, scoped status and health operations. The Python
SDK accepts additive response fields and validates required field types and the
current status set. Dashboard management and MCP authoring are separate surfaces.

The prerelease has no blanket cross-version compatibility commitment. Contract
changes require an explicit contract update and SDK review. Record user-visible
changes, migration requirements and deprecations in the [changelog](https://github.com/AlexIvanchyk/Voxriva/blob/HEAD/CHANGELOG.md).
Keep API, MCP, relay and worker code/migrations aligned; the bundled SDK version
must match release metadata. Back up the database and complete keyring before
upgrading and follow the [upgrade/restore runbook](../PRODUCTION.md).

## Verification

### 0.5.0

The [candidate checks](https://github.com/AlexIvanchyk/Voxriva/actions/runs/50162433648)
tested the application and MCP images on native AMD64 and ARM64 runners.
The [publishing run](https://github.com/AlexIvanchyk/Voxriva/actions/runs/50165438439)
promoted the tested images. Use the index digest to pin both architectures
or choose a platform digest from
[`published-digests.json`](https://github.com/AlexIvanchyk/Voxriva/releases/download/v0.5.0/published-digests.json).

| 0.5.0 package | Index digest |
| --- | --- |
| `ghcr.io/alexivanchyk/voxriva` | `sha256:364fb23547e776bde87117c7f66b4447af57365fc5e07082a1fed0b39d35b819` |
| `ghcr.io/alexivanchyk/voxriva-mcp` | `sha256:ca6fa71e967c219d61a8b7fd0acd056a30f39cdefc2c9e675c42563f5c685b54` |

### Earlier 0.4.0 and 0.3.0 releases

The [0.4.0 ARM64 build](https://github.com/AlexIvanchyk/Voxriva/actions/runs/49865701825)
used the original release commit. The original AMD64 digests in
[`published-digests.json`](https://github.com/AlexIvanchyk/Voxriva/releases/download/v0.4.0/published-digests.json)
identify the AMD64 children. Use the index digest to pin both architectures
or a child digest to select one architecture explicitly.

| 0.4.0 package | Index digest |
| --- | --- |
| `ghcr.io/alexivanchyk/voxriva` | `sha256:a1a0c5a4c68d01563c73e3808f666e82054b21511df650dbd805ceb1669fe863` |
| `ghcr.io/alexivanchyk/voxriva-mcp` | `sha256:02a3a3485f02f776443ea0dc82fa934a6db0340d1ec973bd09bf009c34870fbd` |

The [0.3.0 release candidate](https://github.com/AlexIvanchyk/Voxriva/actions/runs/46717640722/job/142899810622)
ran the operator bundle on Linux AMD64 and checked receipt of the Northstar
email in Mailpit. The [published digests](https://github.com/AlexIvanchyk/Voxriva/releases/download/v0.3.0/published-digests.json)
identify the application and MCP images promoted from that candidate.

### Earlier 0.1.1 release

The [full candidate checks](https://github.com/AlexIvanchyk/Voxriva/actions/runs/45886294396)
passed, including all six E2E suites, exact-image runtime tests, HIGH/CRITICAL
application dependency scans, dependency inventories and checksums. The
[publishing run](https://github.com/AlexIvanchyk/Voxriva/actions/runs/45889311038)
promoted those same image IDs without rebuilding. The release's
`published-digests.json` records immutable registry digests and image IDs.

The [SDK publication](https://github.com/AlexIvanchyk/Voxriva/actions/runs/45889314935)
used the same wheel/sdist through TestPyPI and PyPI, verified their index hashes,
and passed clean installation checks on Python 3.10 and 3.13. The SDK source tree
was unchanged from its original successful candidate.

The [public consumer check](https://github.com/AlexIvanchyk/Voxriva/actions/runs/45889970570)
passed: anonymous pulls, startup from the operator download without a source
checkout, and a PyPI-installed SDK sending sync/async mail to local SMTP. The
three received messages (launcher, sync and async) and the SDK idempotent replay
were verified; repeating the SDK operation created no duplicate mail.

Kubernetes/Helm, a provisioned HA topology, campaigns, subscriber management,
business scheduling and MCP OAuth onboarding are outside the current scope.
