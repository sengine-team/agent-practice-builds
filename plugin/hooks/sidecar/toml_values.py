"""Read quoted strings, arrays and comments for the TOML fallback used before Python 3.11."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .errors import SidecarError

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


def _scan_quotes(text: str) -> Iterator[tuple[int, str, bool]]:
    """Yield each character with its position and whether it is inside a quoted string."""
    quote = ""
    escaped = False
    for idx, ch in enumerate(text):
        yield idx, ch, bool(quote)
        if escaped:
            escaped = False
        elif quote == '"' and ch == "\\":
            escaped = True
        elif quote:
            quote = "" if ch == quote else quote
        elif ch in {'"', "'"}:
            quote = ch


def strip_toml_comment(line: str) -> str:
    start = next((idx for idx, ch, quoted in _scan_quotes(line) if ch == "#" and not quoted), len(line))
    return line[:start]


def _unescape_double(raw: str, source: Path) -> str:
    out: list[str] = []
    idx = 0
    escapes = {"\\": "\\", '"': '"', "n": "\n", "r": "\r", "t": "\t"}
    while idx < len(raw):
        ch = raw[idx]
        if ch == "\\":
            if idx + 1 >= len(raw) or raw[idx + 1] not in escapes:
                raise SidecarError(f"invalid escape in {source}")
            out.append(escapes[raw[idx + 1]])
            idx += 2
        else:
            out.append(ch)
            idx += 1
    return "".join(out)


def _parse_toml_string(raw: str, source: Path) -> str:
    text = raw.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return _unescape_double(text[1:-1], source)
    if len(text) >= 2 and text[0] == "'" and text[-1] == "'":
        return text[1:-1]
    raise SidecarError(f"expected quoted string in {source}: {text!r}")


def _split_array_items(inner: str) -> list[str]:
    commas = [idx for idx, ch, quoted in _scan_quotes(inner) if ch == "," and not quoted]
    items = [inner[start + 1 : end].strip() for start, end in zip([-1, *commas], [*commas, len(inner)], strict=True)]
    return [item for item in items if item]


def parse_toml_value(raw: str, source: Path) -> str | tuple[str, ...]:
    text = raw.strip()
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return ()
        return tuple(_parse_toml_string(item, source) for item in _split_array_items(inner))
    return _parse_toml_string(text, source)
