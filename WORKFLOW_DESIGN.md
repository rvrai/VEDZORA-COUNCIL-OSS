# Project workflow design

The owner-authenticated local Board controller can import council/workflow.py:

- get_workflow(db): project, current draft revision/config, latest active immutable published version or null.
- save_draft(db, config, expected_revision): validates the whole design and saves a new draft revision; stale revisions fail.
- publish(db, expected_revision): validates current draft again, records a new immutable version; repeated publish of same draft is idempotent.
- get_version(db, version): read exact historical version from same project.

Config exact context, agents, handoffs. Agent fields id/name/role/parent/responsibility. CEO sole root, mandatory built-ins reserved roles fixed, optional custom agent roles advisory only. Existing native Aion and Decepticon bounded lead-child slots mandatory and parent-fixed; their actual runtime stays governed separately. Reporting and handoff graphs separately acyclic; valid unique registered edges only. No new privilege, execution, dispatch, task approval, deployment or model invocation. Published design does not change actual queue role authority or role toggles. Outer authenticated owner controller remains required.

Data stored in two additive project-keyed tables in existing project-bound SQLite DB. No queue table changes, actual project DB not used in tests. Draft revision increments on save, active immutable version increments on publish, future edits never overwrite history. Input bytes bounded and exact schema checked, no URLs/commands executed. User-provided project context is private project-local data, never passed to model automatically.

Run python -B -m unittest discover -s council/tests -v against synthetic temporary DBs.

Active policy lookup: resolve_agent(db, agent_id) returns project/version/revision plus exact active logical agent and runtime_authority:false; before publication or for unknown ID it fails closed. route_allowed(db, from_id,to_id) returns whether the exact directed handoff exists in active published graph, false for unknown/unpublished/draft-only. These functions do not initialize storage or dispatch. Board/chat controller must recheck active version at the relevant use boundary and preserve independent queue/approval constraints.
