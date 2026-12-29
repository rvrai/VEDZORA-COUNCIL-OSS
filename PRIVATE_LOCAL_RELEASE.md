# Private local Council release launcher

This is the foreground, offline Council controller. It does not host a website, bind a public port, launch a daemon, run external agents/targets, or deploy any website. Native Designer and defensive Security Reviewer share one startup and on-demand pinned local Qwen provider; original AionCore and Decepticon runtimes are not started.

For the optional legacy controller, prepare an existing initialized synthetic ledger or a separately authorized demo binding. Standalone v2 does not require this controller. The owner's controller must provide canonical absolute paths to an owner-only (0600) ledger and two bounded JSON config/approval files, in owner-only directories (0700). The provider configuration is the exact pinned local Qwen artifact paths and model selector, enabled=true and tools=false. Approval is the existing independent bounded-read-only-native provider receipt; no credentials are needed or accepted. Fresh ledger startup does not require preexisting task claims or expired trial leases.

From the verified release directory, run one foreground process (substitute actual private paths and a new opaque startup ID):
```sh
python3 -B council/local_launcher.py --db /private/council/ledger.sqlite --project native-stack-synthetic --config /private/council/provider.json --approval /private/council/approval.json --startup-id local-start-001
```
The controller performs pinned artifact integrity verification, then one bounded synthetic CTO readiness probe (24 tokens, fixed closed schema, exact {"ready":"ready"} JSON and provider metadata). A pass is real local provider receipt evidence only, not design/security quality or upstream agent readiness. Failure remains held; no review dispatched. When both roles are disabled the probe is deferred until explicit re-enable. It is never repeatedly retried within the same startup. Model processes are on demand, not resident.

Send one JSON object per input line:
```json
{"action":"status"}
{"action":"toggle","role":"designer","enabled":false}
{"action":"toggle","role":"designer","enabled":true}
{"action":"quit"}
```
The same toggle is available for security_specialist. A review_assigned request uses exact existing read-only task ID/role, current worker/lease/attempt, source context and controller-approved artifact registry. It delegates only to NativeStack's validated native role hierarchy and returns proposals; never auto-claims, submits, verifies, executes code or deploys. Provide temporary lease information only through an owner-controlled private stdin channel, never shell command arguments, shared terminal history, logs or files. The launcher does not print any lease/token or config path.

Quit closes the foreground controller. To reattach later, run the same command with a fresh startup ID and the same private ledger/config/approval paths; persistent role toggles are retained. Duplicate or stale startup IDs cannot dispatch. This is a trusted single-owner local controller, not a multi-user authentication boundary; keep the state directory private and do not expose stdin/stdout to the network. No real provider or release startup was performed by its unit tests.
