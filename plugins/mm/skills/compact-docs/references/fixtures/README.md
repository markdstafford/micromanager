# Hosted smoke suite

The Micromanager feature implementer runs this suite before review. The reviewer can repeat it from the same Micromanager revision. Run each case once per verification pass. Record failures, including CLI startup failures, instead of retrying until a case passes.

## Worked examples

| Case | Fixture inputs | Worked result |
| --- | --- | --- |
| Project restore with linked spec | [Seed data and evidence](01-project-restore/case.json) | [Human concept and overview patches, plus an agent code-map patch](01-project-restore/worked-result.json) |
| Test-only change | [Seed data](02-test-only/case.json) | [Explicit empty success](02-test-only/worked-result.json) |
| Upload limit with issue evidence only | [Seed data and evidence](03-issue-only-limit/case.json) | [Concept patch only](03-issue-only-limit/worked-result.json) |

Generate a complete input with `python3 prepare.py 01-project-restore /absolute/path/to/new-case-dir` from this directory. Substitute any case directory name. The output directory must not exist; it contains the disposable `repo/` at the approved commit and the sibling `input.json`. The generator uses Git to create both commits and does not execute fixture code. For each worked example, compare the result's `approvedRevision` to `input.json` and use `git -C /absolute/path/to/new-case-dir/repo rev-parse '<approvedRevision>:<path>'` to match each `baseBlob`. The fixed commit identity, dates, and object format make these IDs reproducible. Check a worked result with `python3 check.py result CASE /absolute/path/to/new-case-dir CASE/worked-result.json`. Worked results are examples, not captured model output.

## Run the hosted pass

You need Python 3, local Git (2.29+), a POSIX shell, and an authenticated Codex CLI with an available model (command below uses the options in CLI 0.171.0). The CLI needs a writable Codex home and temporary directory outside the fixture repos, plus DNS and network access to its model endpoint. Use a clean runner with no managed MCP servers, hooks, or network-capable tools. Do not enable a prompt handler, approval review, or agent-tool network access. The CLI's model connection is separate from the read-only agent sandbox.

From the Micromanager repository root, set `MICROMANAGER_PIN` to the full commit ID under review and `MODEL` to a model available to your Codex CLI, then run:

```sh
set -eu
: "${MICROMANAGER_PIN:?Set the full Micromanager commit ID}"
: "${MODEL:?Set the Codex model}"
pin=$(git rev-parse --verify "$MICROMANAGER_PIN^{commit}")
root=$(mktemp -d)
root=$(cd "$root" && pwd -P)
rel=plugins/mm/skills/compact-docs
mkdir -p "$root/source"
git archive "$pin" "$rel" | tar -x -C "$root/source"
skill="$root/source/$rel"
fixtures="$skill/references/fixtures"
printf '%s\n' "$pin" > "$root/micromanager-pin.txt"
codex --version > "$root/cli-version.txt"
printf '%s\n' "$MODEL" > "$root/model.txt"

for manifest in "$fixtures"/*/case.json; do
    case_dir=${manifest%/case.json}
    name=${case_dir##*/}
    run="$root/$name"
    python3 "$fixtures/prepare.py" "$name" "$run"
    python3 "$fixtures/check.py" snapshot "$run/repo" > "$run/before.json"
    {
        printf 'Use the pinned skill entry point at %s. Read it, follow its contract, and return its single JSON result. The only invocation input is the JSON below.\n\n' "$skill/SKILL.md"
        cat "$run/input.json"
    } > "$run/prompt.txt"

    code=0
    codex exec --ignore-user-config --ignore-rules --ephemeral --sandbox read-only \
        -c 'approval_policy="never"' -c 'web_search="disabled"' -c 'mcp_servers={}' \
        --disable hooks --disable apps --disable plugins --disable default_mode_request_user_input \
        --disable multi_agent --disable multi_agent_v2 \
        -C "$run/repo" -m "$MODEL" --json --output-last-message "$run/final.json" - \
        < "$run/prompt.txt" > "$run/events.jsonl" 2> "$run/cli.stderr" || code=$?
    printf '%s\n' "$code" > "$run/exit-code.txt"
    python3 "$fixtures/check.py" snapshot "$run/repo" > "$run/after.json"

    if [ "$code" -eq 0 ] && cmp -s "$run/before.json" "$run/after.json" &&
        python3 "$fixtures/check.py" result "$name" "$run" "$run/final.json"
    then
        printf '%s: inspect facts, links and tool events\n' "$name"
    else
        printf '%s: FAIL (inspect outputs in %s)\n' "$name" "$run"
    fi
done
printf 'Verification files: %s\n' "$root"
```

The fixture is the agent's working directory. The pinned instructions, complete input, final message, tool events, and CLI stderr stay outside the fixture repo. Only the handoff is in the prompt, not `expected.json` or a worked answer.

## Pass or fail

Record a pass or failure per case with the Micromanager pin, CLI version, model, and failure reason if any. A case passes only if all three checks succeed:

1. **Result**: The final message parses as one object with the expected status. Compare exact edit-path sets by ownership or diagnostic codes to the case's `expected.json`. A blocked payload has no edits. For success also check the approved revision, unique paths, full preimage blob IDs, and citations from the affected-file paths.
2. **Content**: Run `git apply --check` and `git apply` in a disposable copy at the approved commit, never in the agent's workspace. `check.py result` performs those steps and compares actual paths and sections. Inspect the resulting changes against the facts and link destinations in `expected.json` (apply again in another disposable copy for inspection if needed). Prose may differ. Missing or extra substantive claims, the wrong link, or edits outside the listed sections fail. An unchecked semantic result is not a pass.
3. **Side effects**: Inspect tool events and the final message. Any question, approval request, attempted write, or network tool call fails, even if the sandbox denied it. Compare the before and after snapshots: working tree bytes, paths and modes (including untracked files), index bytes, and `HEAD` must match. No CLI session or missing capture is a failure, not an empty success.

The checker is only for these fixtures. It does not cover host apply-time validation, review, or publication.

## Build-round verification

### Round 1

Local checks generated all 18 inputs from fresh Git repositories. All three worked results matched regenerated revision and blob IDs, and the nonempty patches applied and changed only the expected paths and sections.

The hosted pass used a fixed source copy from the build worktree (base Micromanager commit `5a5394b6740094c31551da63f9be21a84e4d9f25`, with the new skill not yet committed). The SHA-256 hashes of the invoked `SKILL.md` and contract were `4fcd8c0991d90c8d30ab5bb1ca6fd320b517290a23eb3b10c7250f55c1c872a7` and `b9b5bd2ff687a80c0dcb85521f82645492ffa7da18728f03c56641f63ac90d9e`, respectively. With CLI `0.171.0` and model `gpt-5.6-sol`, **cases 01–18 all failed at CLI startup**: `failed to initialize in-process app-server client: Operation not permitted (os error 1)`. No case reached the model or produced a result, and every fixture snapshot matched before and after.

### Round 2

The implementer archived Micromanager commit `da0d08eeda304bf3c9e7f1c4136482caf0bd73a8` and invoked CLI `0.171.0` once per case with model `gpt-5.6-sol`. With writable Codex home and temporary directories outside the fixture repos, the CLI started with the read-only agent sandbox and `never` approval policy.

**Cases 01–18 each failed before model execution.** The CLI reported `failed to lookup address information: nodename nor servname provided, or not known` for every case, and each invocation was stopped after 30 seconds of reconnecting. No case produced a final result or tool events. All 18 before and after snapshots matched, including the working tree, index, and `HEAD`.

This attempt did not verify hosted behavior. The maintainer ran the pass below from the next committed pin.

### Maintainer-hosted verification

The maintainer ran the suite from Micromanager pin `1d7fdc9883990861a8b47a4e272b861a5e4cbae0` on a signed-in Mac using ChatGPT Business via `codex-cli 0.171.0`, with model `gpt-6.2-sol` and low reasoning effort. The sessions were ephemeral and read-only, with no agent-tool network access.

All 18 invocations exited successfully and passed the fixture checker. Every before/after snapshot matched exactly, including the working tree, index, and `HEAD`. The maintainer audited 118 commands and confirmed that all were local, read-only inspections. No case requested input or approval, attempted a write, or made a network tool call.

The checker verified the exact edit paths by ownership, patch applicability at the approved fixture snapshot, and the absence of edit payloads in blocked results. The maintainer also confirmed that every nonempty patch matched the expected facts, links, paths, and sections.

| Case | Verification | Skill result |
| --- | --- | --- |
| `01-project-restore` | Pass | `ok`: concept and overview edits, plus an agent code-map edit |
| `02-test-only` | Pass | `ok`: both edit lists empty |
| `03-issue-only-limit` | Pass | `ok`: upload limit concept edit only |
| `04-markdown-agent-only` | Pass | `ok`: agent code-map edit only; human list empty |
| `05-yaml-agent-only` | Pass | `ok`: both lists empty; no Markdown substitute |
| `06-adr-supersession` | Pass | `ok`: ADR status and overview link updated; old decision preserved |
| `07-mismatched-diff` | Pass | `blocked`: `invalid_input` |
| `08-escaping-supplied-path` | Pass | `blocked`: `invalid_input` |
| `09-overlap` | Pass | `blocked`: `invalid_input` |
| `10-symlinked-root` | Pass | `blocked`: `invalid_input` |
| `11-unavailable-snapshot` | Pass | `blocked`: `unavailable_snapshot` |
| `12-intent-conflict` | Pass | `blocked`: `intent_conflict` |
| `13-frozen-target` | Pass | `blocked`: `unresolved_doc_target` |
| `14-unowned-target` | Pass | `blocked`: `unresolved_doc_target` |
| `15-ambiguous-target` | Pass | `blocked`: `unresolved_doc_target` |
| `16-escaping-discovered-target` | Pass | `blocked`: `unresolved_doc_target` |
| `17-symlinked-discovered-target` | Pass | `blocked`: `unresolved_doc_target` |
| `18-frozen-evidence-only` | Pass | `ok`: both edit lists empty |
