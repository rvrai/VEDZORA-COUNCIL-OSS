# Vedzora Council v2.0.0

**Scope:** owner-local source distribution. This version is not a production certification or hosted service. Release publication is separate from verification.

## What's new

- Owner-local provider settings with optional remote-provider profiles, model discovery, encrypted stored credentials, a default provider/model, and model selection per agent.
- Reusable named, versioned companies, configurable agent roles, descriptive skills and monitors, parent hierarchy, handoff routes, and assignment of a specific version to a project.
- Project-scoped direct/routed advisory chat with recorded actual provider calls, replies and failures; role-specific model overrides; bounded same-thread owner context and each agent’s own previous completed outputs; explicit scope and no model-generated execution.
- Local Git workspace selection and read-only branch discovery within an explicitly allowed root, with an explicit local initialization option; no checkout, commit, push, external repository access or implicit source collection.
- Native design and defensive review remain bounded; local CLI and loopback web operation preserved.

## Release gates

| Gate | Candidate status |
| --- | --- |
| Source regression suite | 233/233 passed in the isolated export and private CI |
| Owner-only HTTP/credential protocol and negative controls | Passed bounded fixture/protocol tests; credential encryption tested with a local wrapping key |
| Company versioning, project separation, hierarchy and routing | 16/16 focused same-thread continuity tests; full source suite and actual browser/HTTP scenario passed |
| Local model inference using exact shipped code | Startup readiness passed. First actual free-text smoke failed on the strict completion marker; corrected closed JSON two-agent standalone HTTP rerun passed with actual Qwen replies and persisted receipts. A subsequent actual same-thread selected-agent request recalled the earlier blue recommendation and persisted its receipt. |
| Browser UI acceptance and screenshot evidence | Isolated real Chromium/Playwright and HTTP setup, Git planning, company creation, completed synthetic-provider receipts, project isolation, theme palette and lock passed. Final corrected-copy recapture passed with 233/233 tests. |
| Online provider production connectivity and billing | Not certified; no paid testing or account keys included |
| Independent clean-export privacy and attribution review | Exact source, preview assets and retained license bytes independently audited |
| Source ZIP, checksum and release publication | Separate release packaging and publication step |

The built-in Qwen adapter now uses a closed JSON object of 1–4 short advisory sentences (128 characters each); invalid or missing output remains a failure. The original strict parser is not relaxed. The corrected actual synthetic lead response was “Blue is a popular color used in many designs for its calming effect”; the child returned four valid bounded sentences. This is real local inference and receipt evidence, not proof of model quality or private project execution.

An initial browser scenario failed when an old test provider emitted an incompatible JSON envelope. The test fixture was corrected to the existing strict provider contract, and the actual browser rerun passed without relaxing validation or changing runtime behavior. The UI credential-storage description was subsequently corrected to reflect the existing Fernet encryption implementation; the final screenshot was recaptured by real Chromium instead of editing the image.

Online protocol tests used injected mock transports; live third-party credentials, availability, billing and model quality were not tested. No prior version's successful checks are represented as current v2 evidence. Fixture-based tests do not prove real hosted-provider behavior or production authorization. Do not deploy a public server or submit confidential source to a model based on these notes.

## Preview

Three actual Chromium screenshots show fictional provider settings, company configuration and recorded synthetic-provider chat. The [silent slideshow](docs/preview/workspace-preview.gif) is assembled solely from these captures; the [settings](docs/preview/01-settings-synthetic.png), [company](docs/preview/02-company-synthetic.png) and [chat](docs/preview/03-chat-synthetic.png) originals are included unchanged. The browser used synthetic provider replies, not real model inference; the real Qwen HTTP smoke was a separate test.

## Distribution

The release should contain only the reviewed source, tests, documentation and applicable licenses/notices. The source package does not include model weights, model runtime archives, installed dependencies, credentials, private ledgers, settings or wrapping keys. Duplicating a state directory and its wrapping key would defeat that separation.

Council is an owner-local advisory workspace. Skills and monitors are descriptive settings, not executable permissions. Publishing a workflow or company version changes configuration, not source code or deployment state. Human review and independent application validation remain required.
