"""Build one trusted smoke fixture without executing any fixture source."""
import argparse
import json
import os
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
CONVENTIONS = {
    "overviewPath": "context-human/spec.md",
    "conceptRoots": ["context-human/concepts"],
    "adrRoots": ["context-human/adrs"],
    "frozenSpecRoots": ["context-human/specs"],
    "agentRoots": ["context-agent"],
    "rules": [],
}
DIFF_OPTIONS = (
    "--no-ext-diff", "--no-textconv", "--find-renames", "--src-prefix=a/",
    "--dst-prefix=b/",
)


def git(repo, *args, input=None):
    # Isolate fixture generation and checks from the invoking repo/Git config.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_ATTR_NOSYSTEM="1",
        GIT_AUTHOR_NAME="Compact Docs Fixture",
        GIT_AUTHOR_EMAIL="fixture@example.invalid",
        GIT_AUTHOR_DATE="2026-01-01T00:00:00+00:00",
        GIT_COMMITTER_NAME="Compact Docs Fixture",
        GIT_COMMITTER_EMAIL="fixture@example.invalid",
        GIT_COMMITTER_DATE="2026-01-01T00:00:00+00:00",
        GIT_NO_LAZY_FETCH="1",
        GIT_NO_REPLACE_OBJECTS="1",
    )
    return subprocess.run(
        ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.autocrlf=false",
         "-C", str(repo), *args],
        env=env, input=input, stdout=subprocess.PIPE, check=True,
    ).stdout


def write_files(repo, files):
    for name, contents in files.items():
        path = repo / name
        if contents is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents.encode("utf-8"))


def commit(repo, message):
    git(repo, "add", "--all")
    git(repo, "commit", "--quiet", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD").decode().strip()


def affected_files(repo, base, approved):
    records = git(repo, "diff", *DIFF_OPTIONS, "--name-status", "-z", base, approved, "--")
    fields = iter(records.decode().split("\0")[:-1])
    paths = []
    for status in fields:
        path = next(fields)
        new_path = next(fields) if status.startswith("R") else path
        paths.append({
            "oldPath": None if status == "A" else path,
            "newPath": None if status == "D" else new_path,
        })
    return paths


def prepare(case, output):
    output.mkdir()
    repo = output / "repo"
    repo.mkdir()
    git(repo, "init", "--quiet", "--object-format=sha1", "--initial-branch=main",
        "--template=")
    write_files(repo, case["base"])
    for name, target in case.get("symlinks", {}).items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(target)
    base = commit(repo, "Fixture base")
    write_files(repo, case["approved"])
    approved = commit(repo, "Fixture approved")

    diff = git(repo, "diff", *DIFF_OPTIONS, "--binary", "--full-index", base, approved, "--")
    handoff = {
        "version": 1,
        "baseRevision": base,
        "approvedRevision": approved,
        "implementationDiff": diff.decode(),
        "affectedFiles": affected_files(repo, base, approved),
        "evidence": case["evidence"],
        "docConventions": {**CONVENTIONS, **case.get("conventions", {})},
    }
    overrides = case.get("inputOverrides", {}).copy()
    replacement = overrides.pop("implementationDiffReplacement", None)
    if replacement:
        assert handoff["implementationDiff"].count(replacement["from"]) == 1
        handoff["implementationDiff"] = handoff["implementationDiff"].replace(
            replacement["from"], replacement["to"],
        )
    handoff.update(overrides)
    (output / "input.json").write_text(json.dumps(handoff, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    cases = sorted(path.parent.name for path in HERE.glob("*/case.json"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=cases)
    parser.add_argument("output", type=Path, help="New directory for input.json and repo/")
    args = parser.parse_args()
    prepare(json.loads((HERE / args.case / "case.json").read_text(encoding="utf-8")), args.output)
