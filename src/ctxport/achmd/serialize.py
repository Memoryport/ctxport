"""Whole-line serialization with an exact character count.

Layout:
    <header line>                       (optional, counted)
    <group header>                      (once per group with at least one chosen fact, counted)
    - [YYYY-MM] fact line               (chosen representation)
    ...
    <unknown-information line>          (optional, counted)

Characters are Unicode code points (`len(str)`), the convention of the CHMD paper. Every line ends with "\n" except
that the final newline is stripped; costs in the optimizer include one newline per line, so the rendered text is never
longer than the capacity the optimizer was given. No line is ever cut.
"""
from __future__ import annotations

GROUP_LABELS = {"identity": "Identity", "work": "Work", "study": "Study", "preference": "Preferences",
                "project": "Projects", "tooling": "Tools", "goal": "Goals", "constraint": "Constraints",
                "general": "Other"}
HEADER = "About the user (each line is about the user unless another person is named):"
ABSTAIN_LINE = "If something is not stated here, it is unknown."


def group_header(g: str) -> str:
    return f"## {GROUP_LABELS.get(g, g.title())}"


def header_cost(g: str) -> int:
    return len(group_header(g)) + 1


def render(lines_by_group: list, header: str = "", footer: str = "") -> str:
    """lines_by_group: [(group, [line, ...]), ...] in output order; groups with no lines are skipped."""
    out = [header] if header else []
    for g, lines in lines_by_group:
        if lines:
            out.append(group_header(g))
            out.extend(lines)
    if footer:
        out.append(footer)
    return "\n".join(out)
