import re


HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def annotate(files: list[dict]) -> tuple[str, dict[str, set[int]], list[str]]:
    """
    Convert GitHub file patches into numbered diffs.

    Returns:
        text: Formatted diff for the AI model.
        added: Added line numbers for each file.
        skipped: Files without an available patch.
    """

    text = []
    added = {}
    skipped = []

    for file in files:
        name = file["filename"]
        patch = file.get("patch")

        if not patch:
            skipped.append(name)
            continue

        text.append(f"### FILE: {name}")
        added[name] = set()

        line_no = 0

        for line in patch.splitlines():
            hunk = HUNK.match(line)

            if hunk:
                line_no = int(hunk.group(1))
                text.append(line)

            elif line.startswith("-"):
                text.append(f"                 {line}")

            elif line.startswith("\\"):
                continue

            elif line.startswith("+"):
                added[name].add(line_no)
                text.append(f"{line_no:6} {line}")
                line_no += 1

            elif line.startswith(" "):
                text.append(f"{line_no:6} {line}")
                line_no += 1

    return "\n".join(text), added, skipped
