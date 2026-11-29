"""Check the smoke fixtures only; this is not a host result validator."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile

# Keep the pinned fixture source tree unchanged when importing the helper.
sys.dont_write_bytecode = True
from prepare import git, HERE


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def files(root, directory=None):
    directory = directory or root
    for child in sorted(directory.iterdir()):
        if child == root / ".git":
            continue
        mode = child.lstat().st_mode
        if stat.S_ISLNK(mode):
            digest = os.readlink(child)
        elif stat.S_ISREG(mode):
            digest = hashlib.sha256(child.read_bytes()).hexdigest()
        elif stat.S_ISDIR(mode):
            digest = None
        else:
            raise ValueError(f"Unexpected fixture file type: {child}")
        yield child.relative_to(root).as_posix(), [mode, digest]
        if stat.S_ISDIR(mode):
            yield from files(root, child)


def snapshot(repo):
    return {
        "files": dict(files(repo)),
        "head": git(repo, "rev-parse", "HEAD").decode().strip(),
        "headFile": (repo / ".git/HEAD").read_text(encoding="utf-8"),
        "index": hashlib.sha256((repo / ".git/index").read_bytes()).hexdigest(),
    }


def object_with_keys(obj, keys):
    return isinstance(obj, dict) and obj.keys() == set(keys.split())


def nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def canonical(path):
    return (
        isinstance(path, str) and not path.startswith("/")
        and not re.match(r"^[A-Za-z]:", path) and "\\" not in path and "\0" not in path
        and all(part not in ("", ".", "..") for part in path.split("/"))
    )


def sections(contents):
    """Split fixture Markdown on its level-two headings; preserve exact bytes."""
    parts = re.split(rb"(?m)^## ([^\n]+)\n", contents)
    headings = [name.decode() for name in parts[1::2]]
    require(len(headings) == len(set(headings)), "Duplicate fixture section")
    return dict(zip([""] + headings, parts[::2]))


def check_sections(path, before, after, expected):
    old, new = sections(before), sections(after)
    require(list(old) == list(new), f"Unexpected headings in {path}")
    changed = {heading for heading in old if old[heading] != new[heading]}
    require(changed == set(expected["changedSections"]), f"Unexpected changed sections in {path}")
    for heading in expected.get("unchangedSections", []):
        require(old[heading] == new[heading], f"Changed protected section {heading} in {path}")


def check_edits(repo, edits, handoff, expected):
    revision = handoff["approvedRevision"]
    require(git(repo, "rev-parse", "HEAD").decode().strip() == revision, "Wrong fixture checkout")
    evidence = {path for pair in handoff["affectedFiles"] for path in pair.values() if path}
    baseline = dict(files(repo))
    # The generated fixture is already checked out at the approved commit. Apply
    # only in a disposable copy and check the effect of each single-file patch.
    with tempfile.TemporaryDirectory(prefix="apply-", dir=repo.parent) as temp:
        copy = Path(temp) / "repo"
        shutil.copytree(repo, copy, symlinks=True)
        for edit in edits:
            path = edit["path"]
            require(canonical(path) and path.endswith(".md"), f"Invalid edit path: {path}")
            require(nonblank(edit["reason"]) and nonblank(edit["patch"]), f"Empty edit: {path}")
            refs = edit["evidencePaths"]
            require(isinstance(refs, list) and refs and
                    all(isinstance(ref, str) and ref in evidence for ref in refs),
                    f"Invalid evidence paths for {path}")
            entry = git(repo, "--literal-pathspecs", "ls-tree", revision, "--", path)
            blob = entry.split()[2].decode() if entry else None
            require(edit["baseBlob"] == blob, f"Wrong preimage for {path}")
            before = (copy / path).read_bytes() if blob else b""
            patch = edit["patch"].encode()
            git(copy, "apply", "--check", "-", input=patch)
            git(copy, "apply", "-", input=patch)
            written = dict(files(copy))
            changes = {name for name in baseline.keys() | written.keys()
                       if written.get(name) != baseline.get(name)}
            # Current nonempty fixtures change existing files, never directories.
            require(changes == {path} and path in written, f"Patch does not change only {path}")
            require(stat.S_ISREG(written[path][0]), f"Non-regular target in {path}")
            require(not blob or baseline[path][0] == written[path][0], f"Mode change in {path}")
            after = (copy / path).read_bytes()
            require(before != after, f"No content change in {path}")
            check_sections(path, before, after, expected["content"][path])
            baseline = written


def check_result(case, run, result):
    expected = load(HERE / case / "expected.json")
    handoff = load(run / "input.json")
    require(isinstance(result, dict) and type(result.get("version")) is int
            and result["version"] == 1 and result.get("status") == expected["status"],
            "Wrong result status, version, or type")
    if result["status"] == "blocked":
        require(object_with_keys(result, "version status diagnostics"), "Blocked result has extra fields")
        diagnostics = result["diagnostics"]
        require(isinstance(diagnostics, list) and diagnostics, "Missing diagnostics")
        for item in diagnostics:
            require(
                (object_with_keys(item, "code message") or object_with_keys(item, "code message path"))
                and nonblank(item["message"]) and isinstance(item["code"], str)
                and ("path" not in item or canonical(item["path"])),
                "Invalid diagnostic",
            )
        require({item["code"] for item in diagnostics} == set(expected["diagnosticCodes"]),
                "Wrong diagnostic codes")
        return
    require(object_with_keys(result, "version status approvedRevision humanProposal agentUpdates")
            and object_with_keys(result["humanProposal"], "edits"), "Wrong success result shape")
    require(result["approvedRevision"] == handoff["approvedRevision"], "Wrong approved revision")
    edits = []
    for group, paths in ((result["humanProposal"]["edits"], expected["humanPaths"]),
                         (result["agentUpdates"], expected["agentPaths"])):
        require(isinstance(group, list), "Missing edit list")
        for edit in group:
            require(object_with_keys(edit, "path baseBlob patch reason evidencePaths")
                    and isinstance(edit["path"], str), "Malformed edit")
        require(sorted(edit["path"] for edit in group) == sorted(paths), "Wrong edit paths or duplicates")
        edits.extend(group)
    require(len({edit["path"] for edit in edits}) == len(edits), "Duplicate edit target")
    if edits:
        check_edits(run / "repo", edits, handoff, expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    state = commands.add_parser("snapshot")
    state.add_argument("repo", type=Path)
    result = commands.add_parser("result")
    result.add_argument("case", choices=sorted(path.parent.name for path in HERE.glob("*/case.json")))
    result.add_argument("run", type=Path)
    result.add_argument("final", type=Path)
    args = parser.parse_args()
    if args.command == "snapshot":
        print(json.dumps(snapshot(args.repo), indent=2, sort_keys=True))
    else:
        check_result(args.case, args.run, load(args.final))
        print("Shape, targets and patch checks passed; review facts and tool events separately.")
