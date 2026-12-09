"""Lightweight Valve KeyValues (VDF / ACF) text format parser."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def _tokenize_vdf(text: str) -> list[str]:
    tokens: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
            continue
        # skip // line comments
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i = text.find("\n", i + 2)
            if i == -1:
                break
            continue
        if ch in "{}":
            tokens.append(ch)
            i += 1
            continue
        if ch == '"':
            # quoted string with basic escape handling
            i += 1
            buf: list[str] = []
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    if nxt == "n":
                        buf.append("\n")
                    elif nxt == "t":
                        buf.append("\t")
                    elif nxt == '"':
                        buf.append('"')
                    elif nxt == "\\":
                        buf.append("\\")
                    else:
                        buf.append(nxt)
                    i += 2
                    continue
                if c == '"':
                    i += 1
                    break
                buf.append(c)
                i += 1
            tokens.append("".join(buf))
            continue
        # rare, but some older VDF files have unquoted tokens
        start = i
        while i < n and text[i] not in ' \t\r\n{}"':
            i += 1
        tokens.append(text[start:i])
    return tokens


def parse_vdf(text: str) -> dict[str, Any]:
    """Parse a Valve VDF/ACF string into nested Python dicts."""
    tokens = _tokenize_vdf(text)
    pos = 0
    length = len(tokens)

    def parse_object() -> dict[str, Any]:
        nonlocal pos
        obj: dict[str, Any] = {}
        while pos < length:
            tok = tokens[pos]
            if tok == "}":
                pos += 1
                return obj
            key = tok
            pos += 1
            if pos >= length:
                break
            if tokens[pos] == "{":
                pos += 1
                val = parse_object()
            else:
                val = tokens[pos]
                pos += 1
            # Steam occasionally repeats a block key in the same file, so merge dicts instead of clobbering
            if key in obj and isinstance(obj[key], dict) and isinstance(val, dict):
                obj[key].update(val)
            else:
                obj[key] = val
        return obj

    return parse_object()


def parse_vdf_file(path: Path) -> dict[str, Any]:
    """Read and parse a VDF/ACF file, returning an empty dict on error."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        return parse_vdf(text)
    except OSError:
        return {}
