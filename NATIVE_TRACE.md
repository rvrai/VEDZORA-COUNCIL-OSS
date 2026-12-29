# Native review-stage trace

The existing NativeStack.review_assigned API accepts an optional trusted controller callback observer(event), keyword-only. Existing receipt unchanged; no model/runtime calls added. Call stage is mapped only from the fixed trusted orchestrator's prompt prefixes, never from source/model output; ordinals start at 1 for each bounded review. These are logical lead/child/synthesis stages, not separate autonomous upstream agents.

Events:
- provider_start: preflight passed, provider invocation about to be attempted. model_called_reported false. Before invocation, recheck current scope when observer is present; denial produces provider_fail with provider_invoked false.
- provider_return: actual provider returned matching validated receipt and assignment still holds; model_called_reported true does not mean model content or proposed findings have passed stage validators.
- provider_fail: attempted provider/receipt/assignment failure; fixed boolean provider_invoked, no raw error or claim of model completion.
- review_held: provider returned checked receipt but the orchestration or final assignment check held the review; no validated proposal.
- proposal_validated: after strict role-specific final validators and assignment check, emits only typed child IDs/focus/categories/recommendation IDs/finding IDs and final priority/accept/manual-review classification. Validated is format/scope/evidence validation, not correctness, security verification, or implementation authorization.

Every event includes project/task/role/stage/ordinal. No raw prompts, source, model text, credentials, artifact contents, path, worker or lease. No events on preflight denial or zero-model-call review. Observer is trusted display/recording callback, not a permission gate; observer exceptions cannot change review behavior. The callback does not persist automatically. Board may persist bounded events under its own authenticated project scope. No actual model calls in these tests.

Run python -B -m unittest discover -s council/tests -v.
