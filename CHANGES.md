# Modification log

## v2.0.0

- Add an owner-local provider registry with bounded protocol adapters, write-only configuration keys, encrypted credential storage, model discovery, default model selection and per-agent overrides.
- Add reusable, named, versioned company profiles with logical role descriptions, skills/monitors, reporting hierarchy, explicit DAG handoffs and bounded advisory conversations; keep project state isolated and prior profile versions immutable. Use bounded, quoted same-thread owner context and the selected agent’s own previous completed outputs without importing other projects, threads or provider failures.
- Integrate new configuration and advisory routes into the loopback web workspace without elevating authority or granting tools to model output.
- Add explicit local Git workspace registration and read-only branch detection; no checkout, commit, push, network, automatic source ingestion or unapproved repository actions.
- Retain native specialist review, queue and legacy workflow behavior, independently reviewed scopes, exact-source evidence and real activity reporting.
- Add 233 passing source regression tests, real browser/HTTP synthetic-provider workflow coverage, and actual offline Qwen lead/child plus same-thread follow-up smoke. Correct the browser test fixture to the strict provider envelope; update the settings copy to reflect existing encrypted credentials. Remote protocol tests remain mocked.

## Upstream reference modifications

The local coordinator is an original implementation, not a merged executable copy of the upstream projects. It uses an offline SQLite controller, task leases, controller-attested handoffs, bounded transport, pinned adapter references and logical advisory review. The Decepticon-derived schema and lead/child organization are described in `licenses/Decepticon-native-NOTICE.md`. No upstream implementation, installer, model weight, tool or agent runtime is bundled or automatically launched.

See NOTICE.md and licenses/ for the retained copyright and licenses. A clean distribution contains only review-cleared source, documentation and tests; no live project state or credentials.
