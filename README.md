<div align="center">

# VEDZORA COUNCIL

**A local-first workspace for building and operating coordinated AI advisory teams.**

Python · SQLite · Web + CLI · Local and optional remote model providers

[Get started](#quick-start) · [Companies and projects](#companies-and-projects) · [Providers](#providers) · [Release notes](RELEASE_NOTES.md)

</div>

> **v2.0.0 release source.** This is an owner-operated local advisory workspace, not a public hosting service or production-certified autonomous agent platform. See [verification and limitations](RELEASE_NOTES.md).

## What is Council?

Council separates projects, task records, company definitions, agent roles, and model choices so an owner can design an AI team once, assign a version of that team to a project, and inspect its actual advisory conversations. The native design and defensive source-review roles retain bounded lead → child → lead coordination. Logical roles are not independent autonomous operating-system agents and confer no execution privileges.

Council is designed for an owner-operated loopback service. Public source distribution does **not** mean public network hosting, shared accounts, or unrestricted access to project source.

## Workspace preview

Actual Chromium screenshots from an isolated synthetic project, with a mock model provider. No live account, credential, owner data, or private project is shown. The silent slideshow uses these exact captures with framing and labels only.

![Silent walkthrough of three actual synthetic browser captures](docs/preview/workspace-preview.gif)

- [Provider settings and local Git plan](docs/preview/01-settings-synthetic.png)
- [Company Builder and reporting/handoff configuration](docs/preview/02-company-synthetic.png)
- [Project chat with recorded synthetic-provider receipts](docs/preview/03-chat-synthetic.png)

## Companies and projects

- Create reusable named companies with agent names, responsibilities, descriptive skills and monitors, parent hierarchy and explicit handoff links.
- Assign an immutable company version to a project. A new version does not silently change an existing project or chat thread.
- Set a default provider/model and optional per-agent override. Missing or disabled model choices fail closed rather than silently switching.
- Send public or synthetic text to a chosen agent or the assigned company's entry agent. Reachable handoff agents receive task text and the explicit upstream responses. Actual model outputs and failures are recorded per project/thread; no invented trace or automatic action is implied. A later request can use up to four prior owner messages and that same agent’s own previous completed outputs from the same thread (bounded excerpts, oldest history trimmed first). Other projects, threads, agents’ prior responses and failed outputs are not included. Historical material is quoted untrusted context; it does not grant new permissions.
- Git workspace registration is designed for an explicitly owner-allowed local root and read-only branch detection, with an explicit local initialization option. A project name is not a filesystem permission. A branch label is not a checkout, commit, push, or network operation. No arbitrary source ingestion.

The legacy workflow editor retains drafts, hierarchy validation and immutable Publish versions. Publish makes a workflow version active; it does not deploy code or turn skills into permissions.

## Providers

| Kind | Intended configuration |
| --- | --- |
| Built-in local Qwen3 | Integrity-pinned local llama.cpp runtime and GGUF model; separately obtained |
| Ollama | Owner-operated loopback HTTP endpoint; local model catalog |
| OpenAI-compatible local server | Owner-operated loopback HTTP endpoint, model discovery and text completion |
| OpenAI | Fixed official HTTPS endpoint, explicit API key and enablement |
| DeepSeek | Fixed official HTTPS endpoint, explicit API key and enablement |
| Qwen Model Studio | Fixed regional official HTTPS endpoint, compatible regional key |
| Anthropic | Fixed official HTTPS endpoint, explicit API key and enablement |

External providers are optional and may charge for requests. Model discovery and completion use separate bounded protocol adapters; not every model supports a text completion endpoint. A configured profile is not evidence of live connectivity, billing eligibility or quality. The local model server is owner-trusted: Council cannot prove its own upstream egress, storage or billing behavior.

Keys are write-only through the provider API. Credential-bearing profiles use authenticated Fernet encryption with a separate owner-only wrapping key and state directory. This protects a registry copied without its key, not an attacker who controls the same OS user or can read both files. Never place provider keys in a repository, browser screenshots, release package, chat message or public log.

## Architecture

```text
Owner (loopback web + CLI)
        │
        ├── Project-local ledger / chat threads
        │    └── Assigned immutable company version
        │          ├── Role hierarchy + explicit handoffs
        │          └── Agent model override or default
        │
        ├── Bounded native design / defensive review
        └── Provider registry → local or explicitly enabled HTTPS adapter
```

No automatic code execution, shell/tool invocation from model output, financial or clinical decisions, autonomous security scans, external deployment, or automatic monitor execution is granted by these configuration features.

## Quick start

**Requirements:** an owner-controlled POSIX environment with Python 3.11+ and SQLite (the release test environment uses Python 3.11). The standalone web workspace can start without any model files or legacy project ledgers. The keyless standalone setup uses the standard library; saved credentials and the full regression suite require the separately distributed `cryptography` package. For Git controls, install system Git.

1. Obtain the v2.0.0 source package. Keep the source separate from owner-local state; do not recursively initialize reference submodules.
2. Prepare a trusted virtual environment **before** running the full suite; these are the pinned credential-test dependencies, not a model download or API call:

   ```sh
   umask 077
   mkdir -p "$HOME/.vedzora-council"
   python3.11 -m venv "$HOME/.vedzora-council/venv"
   . "$HOME/.vedzora-council/venv/bin/activate"
   python -m pip install cryptography==50.0.0 cffi==2.1.1 pycparser==3.0
   python -B -m unittest discover -s council/tests -q
   ```

   Dependency installation obtains third-party packages; their own license terms apply. For an offline installation, use separately trusted, compatible wheels. No provider credentials or paid calls are needed to run these tests.

3. Start the standalone local workspace with a fresh owner-only state directory:

   ```sh
   umask 077
   state="$HOME/.vedzora-council/v2"
   mkdir -p "$state"
   chmod 700 "$state"
   python3 -B council/private_web.py \
     --v2-state-dir "$state" \
     --token-file "$state/token" \
     --port 0
   ```

   Open the printed loopback URL on the same host/network namespace and enter the ephemeral token from the owner-only file. Keep the service local. Settings and company configuration work without a provider; model calls require an explicitly configured available provider.

4. In Settings, add a project, choose a provider/model, then use Company Builder to define agents, hierarchy, skills and handoffs. Save a company version, assign it to a project, and open Company chat. Explicitly attest public/synthetic scope before sending text.

Optional Git controls: add `--v2-git-root /absolute/owner-controlled/workspaces` at startup. Select a relative existing folder within that root; branch detection is read-only, and local initialization is a separate explicit action.

### Optional built-in local Qwen

Obtain the exact [Qwen3 1.7B Q4_K_M model](https://huggingface.co/ggml-org/Qwen3-1.7B-GGUF/blob/daeb8e2d528a760970442092f6bf1e55c3b659eb/Qwen3-1.7B-Q4_K_M.gguf) and [llama.cpp b13695 CPU runtime](https://github.com/ggml-org/llama.cpp/releases/tag/b13695). The pinned runtime currently targets Linux x86-64. Keep them outside source control and verify the digests:

| Artifact | SHA-256 |
| --- | --- |
| Qwen3-1.7B-Q4_K_M.gguf | `d2387ca2dbfee2ffabce7120d3770dadca0b293052bc2f0e138fdc940d9bc7b5` |
| CPU runtime archive | `783b66dc63f09d61b4027d48a7895e9fc18d2c166a8cae3a82ac663aea980429` |
| llama-cli (extracted) | `7e955bf824571eaffc91f4b419f12a88f6a8648a36b199b054043517faa5d670` |

Create separate owner-only configuration and independently reviewed approval files as described in [local provider setup](LOCAL_QWEN_PROVIDER.md) and [local launcher](PRIVATE_LOCAL_RELEASE.md). Start the standalone command with **both** `--v2-provider-config /private/provider.json` and `--v2-provider-approval /private/provider-approval.json`. The built-in option is unavailable without both; no fake readiness or fallback. The small pinned model returns a bounded advisory reply of 1–4 short sentences (128 characters each) through a validated closed JSON schema. It is not suitable for unrestricted long-form reasoning or unrestricted agent execution. These are optional launch settings, not a condition for using the workspace.

The foreground CLI and explicit legacy synthetic/demo ledgers remain available; see the [private local launcher](PRIVATE_LOCAL_RELEASE.md) and [web workspace](PRIVATE_WEB.md). State is separate from source and should be backed up privately; never include the wrapping key or token in a public backup.

## Safety and verification

Use synthetic or separately approved public text only for the advisory model path. A provider's answer is an unreviewed proposal, not authorization, a verified finding, or a clinical/financial instruction. Model output may be mistaken. Do not pass confidential project source or owner conversations to external providers. Review all proposed changes independently and test on isolated branches.

For optional browser validation, install a trusted Playwright package and Chromium in your own test environment and run `python3 -B council/tests/browser_e2e.py`. This exercises actual local HTTP and browser interactions with synthetic provider responses, not real provider credentials or model inference.

**Verification:** 233/233 source regression tests passed; actual local Qwen standalone HTTP lead and child replies persisted successfully, and a follow-up recalled the earlier blue recommendation from the same thread. An isolated real Chromium run passed setup, Git planning, company construction, actual HTTP synthetic-provider receipts, project isolation, palette switching and lock. Browser inference was fixture-based, not a live model call. The initial free-text model failure and browser-fixture correction are documented in RELEASE_NOTES.md. The final corrected-copy browser recapture passed with the same 233/233 suite. No online provider live account call, paid test, public deployment, private-source ingestion, autonomous execution or model-quality certification is claimed.

## License and acknowledgements

See [LICENSE](LICENSE), [NOTICE](NOTICE.md), [licenses/](licenses/) and the [upstream manifest](modules/manifest.json). Council's local implementation is Apache-2.0. Reference upstream projects retain their own MIT/Apache-2.0 terms, notices and copyrights. Runtime artifacts and third-party packages are separately obtained; their licenses and notices remain applicable.

## Help Us Build New

If you found this project useful, you can buy me a coffee via UPI (India). It is completely optional; access to the project does not depend on contributing.

<img src=".github/upi-support.png" width="180" height="180" alt="UPI payment QR for voluntary support" />

**UPI ID:** `rvrai1998@oksbi` · **Recipient:** RAJ VAIBHAV RAI

Choose any amount and verify the recipient name in your UPI app before paying. [Support page](https://vedzora.com/#support).
