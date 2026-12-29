# Bounded Council role bridge: source-only integration candidate

This local generic candidate links actual **Council** task lease, role toggles, registered artifact references and shared handoff events. It does not launch AionUi or Decepticon, does not invoke external provider/model/agent, does not read or export artifact contents, and never submits a completion, grants approval, or changes task state. Only explicitly selected source_only mode in fictional integration-synthetic project; default disabled. Operator-attested source report metadata is limited to enumerated Designer design/accessibility or Security defensive trust-boundary/triage kinds; actual opaque registered references only. The queue records real local handoff to independent Tester with runtime false, dispatch false and decision not_reviewed. No claim that either upstream produced the report. This is useful for a synthetic old-vs-new Council comparison without mixing private project data.

## Exact upstream findings and runtime holds

AionUi pin e108b6b56b1a6eb99a00904878d0582f657b2908, Apache-2.0, https://github.com/iOfficeAI/AionUi. Reviewed exact sources:
- packages/web-host/src/types.ts c720c05b0f583714ba40004f7200b9d313dedd75: host options distinguish own backend and existing backend.
- packages/web-host/src/backend-launcher.ts 7d8814029796222c084c1bda1259cfae7abe2259: aioncore executable lifecycle.
- packages/web-host/src/static-server.ts 130cc9880647bf8ed429cbe9b54c01cce3df557a: serves frontend and proxies backend HTTP/API/WebSocket, remote listening optional. This is infrastructure, not verified standalone Designer task protocol.
- scripts/webui.ts 468242c75d0e5e9d1aab0cf7913afe9ddd024960: requires resolved aioncore binary and separate data directory. ACP/team mode documented as integration inside AionUi; no external task submission ABI or output export validated.

Decepticon v2.2.2 pin d839e0ab97f554c7b8ad0b16173def499bd24d5f, Apache-2.0, https://github.com/BitterSecurity/Decepticon. Exact sources:
- pyproject.toml faac0d7fe77a02e565ee61edb532935b48e52ec4: development workspace, not a standalone approved runtime.
- docs/getting-started.md c07ac474e527d78fe9f6c522590cd0a6741aa4f0: Docker/Compose and supported model configuration required.
- docs/architecture.md f86a6e6b164dce55032cf7643c720549b7a020d1: managed backend/proxy, agent workflow runtime, sandbox/shared operations, operator host control; not a local read-only scanner. Existing nested benchmark sources are not initialized. No offensive features or provider invocation approved by this integration.
- README.md 6fe476997d402b4db7cbed534ad0fdba57ea1d5b: library behaves as SDK using model and sandbox runtime services, not safe standalone tool.

Actual local presence-only preflight: aioncore/aionui/aion-cli/Bun/Docker/Decepticon/Ollama unavailable; Node present. Source licenses are not free runtime guarantees; no model cost or free hosting confirmed. No installs or external requests performed. Before any supported actual adapter can execute: independently verify immutable dependency+license notices, exact backend task/output ABI, local supported model, disk/compute and no spend; independently enforce synthetic-only isolation, egress deny and stop controls, no host credentials or unrestricted tool paths, exact bounded approval. Runtime readiness remains false even if executables become visible. Presence check never executes program or prints binary path. User-authorized comparisons must use separate isolated synthetic branch/fixture, no clinical or private source submitted externally.

Local tests: python3 -m unittest discover -s council/tests -q. No public push, runtime or production authorization. Existing published generic coordinator unchanged.

Independent QA race correction: source bridge opts into require_source_enabled on the queue's atomic handoff transaction; role disabled immediately before record is denied. Ordinary existing leased handoff uses default false and remains valid; no prior lease semantics changed. 26 existing queue + 6 bridge tests pass.
