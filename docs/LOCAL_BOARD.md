# Local synthetic Council board — prototype only

This separate local board wraps the reviewed generic coordinator. It creates a new temporary **fictional** project/database. No existing project or private data can be selected, no external agents, models, commands, deployments or security tests are executed. Local settings persist between authenticated requests in the demo database; this demo is intentionally deleted at shutdown. The persistent CLI remains the real project coordination interface.

From this directory, run `python3 council/board.py` on an approved local machine. It binds to 127.0.0.1 on an OS-assigned port, prints a local address and a private access-token file path (never token value). Read the file locally and enter the token in the password field. No cookies, token URL, persistent browser storage, or external resources. Ctrl+C stops server and removes demo token/database. Do not proxy forward or expose this server. This is a cooperative local control prototype, not multi-user authentication or an OS sandbox.

Only authenticated, exact same-origin/host JSON POST to /api/toggle is supported, with fixed synthetic project ID and Designer/Security boolean. Read-only status shows roles, task status/holds, source-reference adapter runtime disabled and opaque handoff refs. No raw evidence, token, lease or secret shown. No handoff dispatch/approval API. Content Security Policy and DOM textContent enforce basic injection defense. Local auth token is generated at launch, stored only in a mode-0600 file within mode-0700 temporary directory, removed on shutdown.

Test: `python3 -m unittest discover -s council/tests -q` (synthetic loopback only). Actual browser visual behavior is not verified by HTTP tests. No public push or deployment.
