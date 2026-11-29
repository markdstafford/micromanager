# Hosted contract: version 1

Provision `SKILL.md` and its references from the same pinned Micromanager source revision. The pin identifies the instructions and examples. The version identifies the JSON format. The caller invokes the skill once, with read-only local access to the target repository and a single input object. No service or UI is required.

## Input

All fields are required. Empty arrays are valid where noted.

| Field | Meaning |
| --- | --- |
| `version` | Integer `1`. |
| `baseRevision`, `approvedRevision` | Full local Git commit IDs defining the before and after trees. Compare those trees directly; do not infer a merge base or resolve a ref in their place. |
| `implementationDiff` | Unified Git diff text, with changed-file headers and mode or binary change records as applicable. An empty string is valid only for identical trees. |
| `affectedFiles` | Array of `{ "oldPath": string or null, "newPath": string or null }` entries matching the diff. A modification (including a mode change) uses the same path on both sides; a rename uses both paths. Use `null` for the absent side of an add or delete. |
| `evidence` | Array of `{ "kind": "spec" or "issue", "source": string, "text": string }` entries, or `[]`. The source is a stable reference; the text is the supplied content or excerpt. A reference alone is not evidence and never triggers a fetch. |
| `docConventions` | Object with `overviewPath` (a file path or `null`), `conceptRoots`, `adrRoots`, `frozenSpecRoots`, `agentRoots` (arrays of directory paths, possibly empty), and `rules` (array of editorial and lifecycle rule strings, possibly empty). |

### Snapshot checks

Validate shape and paths before using them in tools. Read commit, tree, and blob objects by ID, for example with `git cat-file` and `git ls-tree`. Disable replace objects and lazy fetching (e.g. `GIT_NO_REPLACE_OBJECTS=1 GIT_NO_LAZY_FETCH=1`). Treat paths as literal arguments; do not interpolate repository data into shell code. Disable external diff and text conversion when inspecting tree diffs (`--no-ext-diff --no-textconv`). Do not check out either tree.

Use the actual tree changes to check that all and only changed entries are represented, including both sides of renames or equivalent add/delete pairs if rendered separately. Compare supplied hunks with the before and after bytes, including the hunk context and line endings. Check modes, binary records, and any object IDs in the diff against the trees as applicable. A locally generated diff (e.g. `git diff --no-ext-diff --no-textconv --binary --full-index --find-renames BASE APPROVED --`) can confirm a match directly; allow equivalent representations such as different context lengths rather than requiring byte-for-byte diff text equality. If the rendering differs, verify that the supplied patch describes the same change using in-memory comparisons, not by writing or applying it to the repository. Path agreement alone is insufficient. If a required object cannot be read, report `unavailable_snapshot`, not an empty proposal.

### Ownership and guards

All supplied paths must be canonical and repository-relative. Reject absolute paths, empty segments, and `.` or `..` segments rather than normalizing them. Match roots on directory boundaries, not string prefixes. The caller supplies the mapping from repository guidance, including **all** frozen roots relevant to the run. For example:

| Mapping | ADR-029 layout | Example legacy layout |
| --- | --- | --- |
| `overviewPath` | `context-human/spec.md` | `.eng-docs/spec.md` |
| `conceptRoots` | `["context-human/concepts"]` | `[".eng-docs/wiki"]` |
| `adrRoots` | `["context-human/adrs"]` | `[".eng-docs/adrs"]` |
| `frozenSpecRoots` | `["context-human/specs"]` | `[".eng-docs/specs"]` |
| `agentRoots` | `["context-agent"]` | `[]` if no mapping exists |

Frozen roots override every editable mapping. After excluding frozen paths, the human mapping (overview, concepts, ADRs) and agent mapping must not overlap. Unmapped paths are not editable. A wiki is not agent-owned by name alone. Editorial rules can guide placement within a mapping but cannot grant ownership or override a guard.

Check mappings and candidate paths component by component in the **approved** tree. The overview is a regular file or absent; roots and parent directories are trees or absent. Do not follow symlinks or submodules. A discovered link may legitimately use a relative destination: resolve it lexically from the referring file's directory to determine whether it names an in-repository path; do not follow it on disk or return it as a target unless the resulting repository-relative path passes all guards.

| Condition | Status and code |
| --- | --- |
| Unsupported version, malformed input, noncanonical supplied path, inconsistent diff or affected paths, or overlapping editable human and agent mappings | `blocked` / `invalid_input` |
| A supplied mapping names or traverses a symlink, submodule, or other incompatible entry | `blocked` / `invalid_input`. A missing mapped directory is not itself invalid. |
| Required local commit, tree, or blob is unavailable | `blocked` / `unavailable_snapshot` |
| Material in-scope claim or decision conflicts with the implementation and the evidence does not resolve it | `blocked` / `intent_conflict` |
| A required change has only a frozen or unowned destination, no convention-backed destination, or multiple equally plausible eligible destinations | `blocked` / `unresolved_doc_target` |
| A required candidate discovered in repository content escapes the repository or targets or traverses a symlink, submodule, or other incompatible entry, with no safe convention-backed destination | `blocked` / `unresolved_doc_target` |
| No supported edit is needed | `ok` with empty lists. An evidence-only frozen reference does not require an edit. Incidental unsafe references are ignored, not followed. |

Only Markdown agent updates are supported. A stale YAML, JSON, TOML, or other non-Markdown agent file is omitted without blocking; do not create a Markdown substitute. This omission does not suppress a required human edit or excuse invalid input. Any blocker discards **all** drafts.

## Result

Return exactly one JSON object through the caller's result transport, with no surrounding prose.

```text
Success: { version: 1, status: "ok", approvedRevision, humanProposal: { edits: Edit[] }, agentUpdates: Edit[] }
Blocked: { version: 1, status: "blocked", diagnostics: [{ code, message, path? }, ...] }
Edit:    { path, baseBlob, patch, reason, evidencePaths: string[] }
```

- `approvedRevision` echoes the input ID. A blocked result contains at least one diagnostic and no edit payload. Use the codes above and a short, nonblank `message`; include `path` only if it is safe to report as a canonical repository-relative path.
- `path` is one canonical `.md` file path. Each path occurs at most once across both lists. Only regular file creation and content modification are supported. Do not delete or rename a file or change its mode. For creation, use a convention-backed path with directory or absent parents.
- `baseBlob` is the full Git blob ID at the approved commit, or `null` for creation. `patch` is a nonempty unified diff that applies cleanly to those exact bytes (or to absence) and makes a real content change. Use headers matching `path`, with `/dev/null` on the absent side for creation. Include no changes to any other path.
- `reason` is a nonblank explanation of why the implementation warrants the edit. `evidencePaths` lists at least one path from either side of `affectedFiles`; cite only paths from that set.
- Always include `humanProposal: {"edits": []}` on success when no human edit is needed, even when agent edits exist. An empty success is not a blocked, malformed, or failed result.

The caller independently validates shape, revision, targets, ownership, and patch applicability. It maps `humanProposal` to its `DocDiffProposal` and handles eligible agent edits without a human gate. At application time the caller checks the actual target and its parents and verifies the bytes against `baseBlob` (or verifies absence for creation). Stale bytes require a fresh result, not fuzzy application. Application, approval, feedback, and publication are outside this skill.
