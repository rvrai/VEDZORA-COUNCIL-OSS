"""Inactive, source-only provider selection for the existing AionCore Codex backend.

No credential lookup, imports of upstream runtime, network, shell, prompts,
or queue transitions. Configuration is owner-attested metadata, never proof
of an actual client login or effective sandbox.
"""
from pathlib import Path
from importlib.util import spec_from_file_location, module_from_spec

_spec = spec_from_file_location("codex_provider_binding", Path(__file__).with_name("vedzora_binding.py"))
binding = module_from_spec(_spec)
_spec.loader.exec_module(binding)

CORE_REF = "47e66d0d151123e973b3fd1e77afcb5671b3f8c5"
DEFAULT = {"provider": "disabled", "runtime": False}
# Explicit opt-in for *selection* only. This cannot enable a runtime.
SELECTION = {
    "provider": "openai_codex",
    "backend": "aioncore_codex",
    "runtime": False,
    "deployment": "owner_local_machine",
    "owner_authorized_selection": True,
    "auth": "owner_chatgpt_subscription",
    "sandbox_required": "read-only",
    "approval_required": "never",
    "mcp": False,
    "scope": "public_design_review_only",
}
HOLDS = (
    "owner-controlled local computer not connected",
    "official Codex installation and subscription login not verified",
    "effective fresh-thread read-only sandbox and approval-never not verified",
    "isolated environment and absent MCP/tool grants not verified",
    "separate bounded inference approval required",
)
USAGE_URL = "https://chatgpt.com/settings/usage"
AUTH_DOC = "https://learn.chatgpt.com/docs/auth"

class ProviderError(Exception):
    pass

def _exact(value, expected):
    return type(value) is dict and set(value) == set(expected) and all(
        type(value[k]) is type(v) and value[k] == v for k, v in expected.items()
    )

def preflight(db, worker, lease, attempt, refs, config=None):
    """Validate existing bound public Designer lease; return inactive metadata only."""
    config = DEFAULT if config is None else config
    if not (_exact(config, DEFAULT) or _exact(config, SELECTION)):
        raise ProviderError("unsupported or unsafe provider selection")
    # Snapshot without any external transport. The existing bound project,
    # role, worker, registered references, branch, base and lease are verified.
    if type(refs) is not list:
        raise ProviderError("registered opaque references required")
    refs = list(refs)
    try:
        binding._check(db, worker, lease, refs, attempt)
    except (binding.BindingError, binding.q.QueueError, TypeError, ValueError):
        raise ProviderError("exact active public design lease required") from None
    selected = config["provider"] != "disabled"
    return {
        "provider": config["provider"],
        "selection_accepted": selected,
        "backend": "aioncore_codex" if selected else None,
        "core_ref": CORE_REF,
        "project": binding.PROJECT,
        "task": binding.TASK,
        "base": binding.BASE,
        "runtime_ready": False,
        "auth_verified": False,
        "effective_permissions_verified": False,
        "dispatch": False,
        "model_called": False,
        "agent_executed": False,
        "decision": "not_reviewed",
        "holds": list(HOLDS) if selected else ["provider selection disabled"],
        "manage_usage_url": USAGE_URL,
        "authentication_documentation": AUTH_DOC,
    }
