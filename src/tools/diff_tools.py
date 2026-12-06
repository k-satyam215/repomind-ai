import difflib


def generate_diff(old: str, new: str, filename: str = "file") -> str:
    """Generate a unified diff, including markers for missing final newlines."""
    diff = difflib.unified_diff(
        old.splitlines(keepends=True),
        new.splitlines(keepends=True),
        fromfile=f"a/{filename}",
        tofile=f"b/{filename}",
        lineterm="\n",
    )
    lines = []
    for line in diff:
        lines.append(line.removesuffix("\n"))
        if not line.endswith("\n"):
            lines.append(r"\ No newline at end of file")
    return "\n".join(lines)
