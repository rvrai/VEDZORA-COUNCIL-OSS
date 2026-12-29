# Owner-local Council web workspace

The foreground browser workspace listens on 127.0.0.1 only, with an ephemeral owner access token and guarded local HTTP API. It is not a public hosting platform or multi-user authentication service.

## Standalone startup

```sh
umask 077
state="$HOME/.vedzora-council/v2"
mkdir -p "$state"
chmod 700 "$state"
python3 -B council/private_web.py --v2-state-dir "$state" --token-file "$state/token" --port 0
```

Open the printed loopback URL on the same host/network namespace. Enter the token from its owner-only file; keep it private. Stop the foreground process to close the listener. A fresh token is created on startup. No legacy project config, runtime downloads, or local model files are needed for settings and company management.

Use Settings to create an advisory project, configure a provider, discover models and choose a default. Configure a named company in Company Builder, add logical agents with responsibilities, skills/monitors, hierarchy and handoff links, save a version and assign it to the project. Chat uses the chosen version, explicit model choices and public/synthetic scope. Responses are advisory, not executed. Follow-up messages may include bounded excerpts of up to four prior owner messages and each receiving agent’s own completed outputs in that same thread; failed outputs and other projects/threads are excluded. History is quoted untrusted context, not new authority. Skills/monitors are descriptive; saving or publishing configuration does not grant permissions, run tools, deploy code or execute automatic monitor jobs.

The Git controls are opt-in: start with `--v2-git-root /absolute/owner-controlled/workspaces`; selected folders are relative to that root, and linked/outside paths are rejected. Branch detection is local/read-only. The explicit Initialize Git action only initializes a new local repository; it does not change branches, commit, push or contact remotes. No project files are automatically ingested.

For built-in local Qwen, provide **both** `--v2-provider-config /private/provider.json` and `--v2-provider-approval /private/approval.json` with the exact pinned artifacts and reviewed scope. Without these flags the built-in provider is unavailable, while the workspace can still start. See LOCAL_QWEN_PROVIDER.md and PRIVATE_LOCAL_RELEASE.md. External provider profiles are optional, require explicit configuration and may incur provider charges. Never send private source or credentials as model text.

## Optional legacy controller

Use `--projects /private/council/projects.json` with approved synthetic or fictional demo ledgers. Each entry specifies project, db, config, approval and startup_id; optional chat_approval and review_request refer to separate owner-only files. Use a new startup ID on each launch. The standalone provider flags must not be combined with this mode. The native role gates and exact read-only review constraints remain in force.

Legacy workflow publishing makes a validated immutable design active. It does not automatically dispatch the graph or publish code. Activity is recorded from real events, not inferred from configured links. Legacy chat and native specialist reviews require explicit scoped provider and source approvals. The browser never grants filesystem, source, remote, financial or clinical authority.
