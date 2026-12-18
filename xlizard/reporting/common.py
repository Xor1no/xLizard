"""Formatting primitives shared by report renderers."""

from __future__ import annotations

import html
import json
import os
import tempfile
from pathlib import Path
from typing import Any


def normalize_slashes(path: str) -> str:
    return path.replace("\\", "/")


def basename(path: str) -> str:
    return normalize_slashes(path).rstrip("/").rsplit("/", 1)[-1]


def dirname(path: str) -> str:
    normalized = normalize_slashes(path).rstrip("/")
    parent = normalized.rsplit("/", 1)[0] if "/" in normalized else ""
    return parent or "."


def terminal_safe(value: object) -> str:
    """Escape control and terminal escape characters from untrusted names."""
    text = str(value)
    out: list[str] = []
    for char in text:
        code = ord(char)
        if char == "\n":
            out.append("\\n")
        elif char == "\r":
            out.append("\\r")
        elif char == "\t":
            out.append("\\t")
        elif code < 32 or code == 127 or 128 <= code < 160 or 0xD800 <= code <= 0xDFFF:
            out.append(f"\\x{code:02x}")
        else:
            out.append(char)
    return "".join(out)


def html_escape(value: object) -> str:
    cleaned: list[str] = []
    for char in str(value):
        code = ord(char)
        if code < 32 or code == 127 or 128 <= code < 160 or 0xD800 <= code <= 0xDFFF:
            cleaned.append(f"\\x{code:02x}")
        else:
            cleaned.append(char)
    return html.escape("".join(cleaned), quote=True)


def json_for_script(data: Any) -> str:
    """Serialize JSON so it cannot terminate the surrounding script element."""
    encoded = json.dumps(data, ensure_ascii=True, separators=(",", ":"))
    return (encoded.replace("&", "\\u0026").replace("<", "\\u003c")
            .replace(">", "\\u003e").replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029"))


def atomic_write_text(path: str | os.PathLike[str], text: str, encoding: str = "utf-8") -> None:
    target = Path(path)
    parent = target.parent if str(target.parent) else Path(".")
    parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(parent))
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
