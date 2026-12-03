"""Small GitHub Markdown helpers for collapsed report sections."""

from html import escape

HARDWARE_NOTE = (
    "Benchmark results depend on hardware (CPU, RAM and storage), operating "
    "system, SQLite/Python versions, cache state and concurrent load. "
    "These measurements describe the tested environment, not guaranteed performance."
)


def details_start(title: str, anchor: str | None = None) -> list[str]:
    lines = [""]
    if anchor:
        lines.extend([f'<a name="{escape(anchor, quote=True)}"></a>', ""])
    lines.extend(["<details>", f"<summary>{escape(title)}</summary>", ""])
    return lines


def details_end() -> list[str]:
    return ["", "</details>", ""]
