"""Bounded, read-only repository checks with file and line evidence."""
import json
import posixpath
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

_MAX_BYTES = 128 * 1024
_MAX_WORKFLOWS = 20
_MAX_FINDINGS = 50
_CHECKS = (
    "readme-relative-links", "local-ci-references", "python-version-agreement",
    "node-version-agreement", "package-manager-lockfile",
)
_LOCKFILES = {
    "npm": ("package-lock.json", "npm-shrinkwrap.json"),
    "pnpm": ("pnpm-lock.yaml",),
    "yarn": ("yarn.lock",),
    "bun": ("bun.lock", "bun.lockb"),
}
_MARKDOWN_LINK = re.compile(r"(?<!!)\[[^\]\n]+\]\((?P<target><[^>]+>|[^\s()]+)(?:\s+\"[^\"]*\")?\)")
_CI_LOCAL = re.compile(r"""^\s*(?:-\s+)?uses:\s*['"]?(\./[\w./-]+)['"]?\s*(?:#.*)?$""")
_DOCKER_PYTHON = re.compile(r"^\s*FROM\s+(?:docker\.io/library/)?python:(\d+\.\d+)(?=[.\s-]|$)", re.I)
_NODE_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_PYTHON_VERSION = re.compile(r"^(\d+\.\d+)(?:\.\d+)?$")


def _read_lines(root: Path, relative: str, skipped: list[str]) -> list[str]:
    try:
        path = root / relative
        if path.is_symlink() or not path.resolve().is_relative_to(root) or not path.is_file():
            raise ValueError
        with path.open("rb") as handle:
            raw = handle.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise ValueError
        return raw.decode("utf-8-sig").splitlines()
    except (OSError, ValueError, RuntimeError):
        skipped.append(relative)
        return []


def _readme_links(lines: list[str]):
    fence = None
    for number, line in enumerate(lines, 1):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if marker:
            run, tail = marker.groups()
            if fence is None:
                fence = run
            elif run[0] == fence[0] and len(run) >= len(fence) and not tail.strip():
                fence = None
            continue
        if fence or line.startswith(("    ", "\t")):
            continue
        # Inline examples can contain Markdown syntax as literal code.
        for plain_text in re.split(r"`+[^`]*`+", line):
            for match in _MARKDOWN_LINK.finditer(plain_text):
                target = match.group("target").removeprefix("<").removesuffix(">")
                try:
                    parsed = urlsplit(target)
                except ValueError:
                    continue
                path = unquote(parsed.path)
                if not parsed.scheme and not parsed.netloc and path and not path.startswith("/"):
                    yield number, path



def _workflow_refs(lines: list[str]):
    scalar_indent = None
    for number, line in enumerate(lines, 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if scalar_indent is not None and indent > scalar_indent:
            continue
        scalar_indent = None
        scalar = re.match(r"^(\s*)(-\s+)?[\w-]+:\s*[|>][+0-9-]*\s*(?:#.*)?$", line)
        if scalar:
            scalar_indent = indent + len(scalar[2] or "")
            continue
        if match := _CI_LOCAL.fullmatch(line):
            yield number, match[1]


def health_report(repo_path: str, files: list[str]) -> dict:
    root = Path(repo_path).resolve()
    paths = {name.replace(chr(92), "/") for name in files}
    existing = paths | {parent for path in paths for parent in _parents(path)}
    findings = []
    skipped = []

    def add(rule, file, line, evidence, next_step):
        findings.append({"rule": rule, "file": file, "line": line,
                         "evidence": evidence[:200], "next_step": next_step})

    for readme in sorted(path for path in paths if "/" not in path and path.lower() == "readme.md"):
        for number, link in _readme_links(_read_lines(root, readme, skipped)):
            target = posixpath.normpath(link)
            if target not in existing and target != "." and not target.startswith("../"):
                add(_CHECKS[0], readme, number, link, "Update the relative link or add the intended file.")

    workflows = sorted(path for path in paths if path.startswith(".github/workflows/")
                       and path.endswith((".yaml", ".yml")))
    skipped.extend(workflows[_MAX_WORKFLOWS:])
    for file in workflows[:_MAX_WORKFLOWS]:
        for number, target in _workflow_refs(_read_lines(root, file, skipped)):
            ref = posixpath.normpath(target)
            if ref.startswith(".github/workflows/"):
                found = ref in paths
            else:
                found = any(f"{ref}/{manifest}" in paths for manifest in ("action.yaml", "action.yml"))
            if not found:
                add(_CHECKS[1], file, number, target,
                    "Point uses to a checked-in reusable workflow or action manifest.")

    if {".python-version", "Dockerfile"} <= paths:
        pinned = _read_lines(root, ".python-version", skipped)
        pin = _PYTHON_VERSION.fullmatch(pinned[0].strip()) if len(pinned) == 1 else None
        bases = [(n, match[1]) for n, line in enumerate(_read_lines(root, "Dockerfile", skipped), 1)
                 if (match := _DOCKER_PYTHON.match(line))]
        if pin and len({version for _, version in bases}) == 1 and pin[1] != bases[0][1]:
            line, version = bases[0]
            add(_CHECKS[2], "Dockerfile", line, f"Docker Python {version}; .python-version pins {pin[1]}",
                "Align the runtime versions or document the intentional difference.")

    if {".nvmrc", ".node-version"} <= paths:
        pins = {}
        for file in (".nvmrc", ".node-version"):
            lines = _read_lines(root, file, skipped)
            if len(lines) == 1 and (match := _NODE_VERSION.fullmatch(lines[0].strip())):
                pins[file] = ".".join(match.groups())
        if len(pins) == 2 and pins[".nvmrc"] != pins[".node-version"]:
            add(_CHECKS[3], ".node-version", 1,
                f".node-version pins {pins['.node-version']}; .nvmrc pins {pins['.nvmrc']}",
                "Use the same Node version in both files or document the difference.")

    if "package.json" in paths:
        lines = _read_lines(root, "package.json", skipped)
        try:
            manifest = json.loads("\n".join(lines)) if lines else None
        except (ValueError, RecursionError):
            skipped.append("package.json")
            manifest = None
        declared = manifest.get("packageManager") if isinstance(manifest, dict) else None
        match = re.fullmatch(
            r"(npm|pnpm|yarn|bun)@\d+\.\d+\.\d+(?:[-+][\w.+-]+)?", declared
        ) if isinstance(declared, str) else None
        present = {manager: sorted(paths.intersection(lockfiles))
                   for manager, lockfiles in _LOCKFILES.items() if paths.intersection(lockfiles)}
        line = next((number for number, content in enumerate(lines, 1)
                     if re.search(r'"packageManager"\s*:', content)), None)
        if match and line is not None and present and match[1] not in present:
            lockfiles = ", ".join(file for names in present.values() for file in names)
            add(_CHECKS[4], "package.json", line,
                f"packageManager declares {declared}; root contains {lockfiles}",
                "Confirm the intended package manager and commit its matching lockfile.")

    return {"schema_version": 1, "checks": list(_CHECKS), "findings": findings[:_MAX_FINDINGS],
            "omitted_findings": max(0, len(findings) - _MAX_FINDINGS), "skipped_files": skipped[:_MAX_FINDINGS],
            "skipped_count": len(skipped)}


def _parents(path: str):
    parent = posixpath.dirname(path)
    while parent and parent != ".":
        yield parent
        parent = posixpath.dirname(parent)
