"""Python and PowerShell scripts, described statically. Nothing is imported, run or installed."""
from __future__ import annotations

import ast
import io
import re
import tokenize
from functools import lru_cache
from pathlib import Path

from ..model import Claim, Cover, Evidence
from ..policy import KIB, POWERSHELL_SUFFIXES, Limits
from . import tiles

PY_READER = "python-static/1"
PS_READER = "powershell-ts/1"
MAX_PURPOSE = 120

VERBS = {
    "rename": "Can rename or move files", "delete": "Can delete files", "copy": "Can copy files",
    "write": "Can write files", "network": "Can make network requests",
    "run": "Can start other programs", "dynamic": "Runs dynamic code that was not analysed",
}
PY_KNOWN = {
    "os.rename": "rename", "os.renames": "rename", "os.replace": "rename", "shutil.move": "rename",
    "os.remove": "delete", "os.unlink": "delete", "os.rmdir": "delete", "os.removedirs": "delete",
    "shutil.rmtree": "delete", "send2trash.send2trash": "delete",
    "shutil.copy": "copy", "shutil.copy2": "copy", "shutil.copyfile": "copy", "shutil.copytree": "copy",
    "urllib.request.urlopen": "network", "requests.get": "network", "requests.post": "network",
    "requests.put": "network", "requests.delete": "network", "http.client.HTTPSConnection": "network",
    "subprocess.run": "run", "subprocess.Popen": "run", "subprocess.call": "run",
    "subprocess.check_output": "run", "subprocess.check_call": "run", "os.system": "run",
    "eval": "dynamic", "exec": "dynamic", "compile": "dynamic", "__import__": "dynamic",
}
# Method names that are only suggestive: the receiver is unknown, so the claim stays literal.
PY_LOOSE = ("rename", "unlink", "rmtree", "write_text", "write_bytes")
PS_KNOWN = {
    "rename-item": "rename", "move-item": "rename", "remove-item": "delete", "copy-item": "copy",
    "set-content": "write", "add-content": "write", "out-file": "write", "new-item": "write",
    "export-csv": "write", "invoke-webrequest": "network", "invoke-restmethod": "network",
    "start-bitstransfer": "network", "start-process": "run", "invoke-command": "run",
    "invoke-expression": "dynamic", "iex": "dynamic",
}
PS_ALIASES = frozenset({"rm", "del", "ri", "erase", "rd", "rmdir", "mv", "move", "mi", "ren", "rni", "cp", "copy", "cpi"})


def _decode(data: bytes, python: bool) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    if python:
        try:
            encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
        except (SyntaxError, LookupError):
            encoding = "utf-8"
        return data.decode(encoding, errors="replace")
    return data.decode("utf-8-sig", errors="replace")


def _trim(text: str) -> str:
    text = " ".join(text.split()).rstrip(".")
    return text if len(text) <= MAX_PURPOSE else text[: MAX_PURPOSE - 1].rstrip() + "…"


def _leading_comment(lines: list[str]) -> tuple[str, int] | None:
    """First line of the first comment block at the top, ignoring shebang, encoding cookies and #Requires."""
    for number, raw in enumerate(lines[:30], start=1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#!") or re.match(r"#.*coding[:=]", line) or line.lower().startswith("#requires"):
            continue
        if line.startswith("#") and not line.startswith("#>"):
            text = line.lstrip("#").strip()
            if text:
                return text, number
            continue
        return None
    return None


def _tile(path: Path, tag: str, purpose: str | None, claims: list[Claim]) -> Cover:
    ops = [c.text for c in claims if c.field == "operation"]
    extra = [c.text for c in claims if c.field in ("options", "functions", "commands", "parameters")]
    lines = (ops + extra)[:3] or ([] if purpose else ["No description found in this script."])
    png = tiles.summary_tile(purpose or path.name, lines, tag)  # the Illustration label is drawn by the UI
    return Cover(png, "a summary drawn from what the script says about itself; not a screenshot of its output", "Illustration")


# ----------------------------------------------------------------------------- Python

def _imports(tree: ast.AST) -> dict[str, str]:
    table: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                table[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for alias in node.names:
                table[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return table


def _dotted(node: ast.AST, imports: dict[str, str]) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(imports.get(node.id, node.id))
        return ".".join(reversed(parts))
    return None


def _writes_open(call: ast.Call) -> bool:
    mode = call.args[1] if len(call.args) > 1 else next((k.value for k in call.keywords if k.arg == "mode"), None)
    return isinstance(mode, ast.Constant) and isinstance(mode.value, str) and any(c in mode.value for c in "wax+")


def _python_claims(tree: ast.Module) -> tuple[list[Claim], str | None]:
    imports = _imports(tree)
    claims: list[Claim] = []
    purpose: str | None = None
    doc = ast.get_docstring(tree)
    if doc and doc.strip():
        first = doc.strip().splitlines()[0]
        purpose = _trim(first)
        line = tree.body[0].lineno if tree.body else None
        claims.append(Claim("purpose", purpose, "module_docstring", line))

    seen: set[str] = set()
    options: list[str] = []
    option_line: int | None = None
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        dotted = _dotted(node.func, imports)
        text: str | None = None
        if dotted in PY_KNOWN:
            text = f"{VERBS[PY_KNOWN[dotted]]} ({dotted})"
        elif dotted == "open" and _writes_open(node):
            text = "Can write files (open for writing)"
        elif isinstance(node.func, ast.Attribute) and node.func.attr in PY_LOOSE:
            text = f"Contains a .{node.func.attr}() call"
        elif isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument":
            first = node.args[0] if node.args else None
            if isinstance(first, ast.Constant) and isinstance(first.value, str) and first.value.startswith("-"):
                options.append(first.value)
                option_line = option_line or node.lineno
        if text and text not in seen:
            seen.add(text)
            claims.append(Claim("operation", text, "ast_call", node.lineno))
    if options:
        claims.append(Claim("options", "Command-line options: " + ", ".join(options[:6]), "ast_call", option_line))

    defs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("_")]
    if defs:
        claims.append(Claim("functions", "Defines: " + ", ".join(n.name for n in defs[:5]), "ast_def", defs[0].lineno))
    return claims, purpose


def _read_python(path: Path, text: str, warnings: list[str]) -> Evidence:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError) as exc:
        line = getattr(exc, "lineno", None)
        warnings.append(f"Could not parse this script{f' (line {line})' if line else ''}. Showing comments and names only.")
        lines = text.splitlines()
        claims: list[Claim] = []
        purpose = None
        comment = _leading_comment(lines)
        if comment:
            purpose = _trim(comment[0])
            claims.append(Claim("purpose", purpose, "leading_comment", comment[1]))
        names = [(m.group(1), i) for i, text in enumerate(lines, 1) if (m := re.match(r"\s*(?:async\s+)?def\s+(\w+)", text))]
        if names:
            claims.append(Claim("functions", "Defines: " + ", ".join(n for n, _ in names[:5]), "text_scan", names[0][1]))
        return Evidence(PY_READER, "partial", tuple(claims), _tile(path, "Python", purpose, claims), {"kind": "Python"}, tuple(warnings))

    claims, purpose = _python_claims(tree)
    return Evidence(PY_READER, "ok", tuple(claims), _tile(path, "Python", purpose, claims), {"kind": "Python"}, tuple(warnings))


# ----------------------------------------------------------------------------- PowerShell

@lru_cache(maxsize=1)
def _ps_parser():
    try:
        import tree_sitter_powershell as grammar
        from tree_sitter import Language, Parser
        return Parser(Language(grammar.language()))
    except ImportError:
        return None


def _help_synopsis(comment: str, first_row: int) -> tuple[str, int] | None:
    """Text under .SYNOPSIS (or .DESCRIPTION) in a <# #> block, with its source line."""
    lines = comment.splitlines()
    for keyword in (".SYNOPSIS", ".DESCRIPTION"):
        for i, line in enumerate(lines):
            if line.strip().upper() == keyword:
                for j in range(i + 1, len(lines)):
                    body = lines[j].strip()
                    if body.startswith(".") or body.startswith("#>"):
                        break
                    if body:
                        return body, first_row + j + 1
    return None


def _walk(node):
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.children))


def _read_powershell(path: Path, text: str, warnings: list[str]) -> Evidence:
    claims: list[Claim] = []
    purpose: str | None = None
    parser = _ps_parser()
    root = parser.parse(text.encode("utf-8")).root_node if parser else None
    if root is None:
        warnings.append("The PowerShell parser is unavailable. Showing comments only.")
    elif root.has_error:
        warnings.append("Parts of this script could not be parsed. Operations may be incomplete.")

    # The grammar can reject a whole file; the leading help block still reads fine. Plain find() keeps this linear.
    body = text.lstrip()
    end = body.find("#>") if body.startswith("<#") else -1
    if end != -1:
        found = _help_synopsis(body[: end + 2], text[: len(text) - len(body)].count("\n"))
        if found:
            purpose = _trim(found[0])
            claims.append(Claim("purpose", purpose, "comment_help", found[1]))
    if purpose is None:
        comment = _leading_comment(text.splitlines())
        if comment:
            purpose = _trim(comment[0])
            claims.append(Claim("purpose", purpose, "leading_comment", comment[1]))

    if root is not None:
        params: list[str] = []
        for node in _walk(root):
            if node.type == "script_parameter":
                match = re.search(rb"\$(\w+)", node.text)
                if match:
                    params.append(match.group(1).decode("utf-8", "replace"))
        if params:
            claims.append(Claim("parameters", "Parameters: " + ", ".join(params[:6]), "ts_param", None))
        seen: set[str] = set()
        commands: list[str] = []
        for node in _walk(root):
            if node.type != "command" or not node.children or node.children[0].type != "command_name":
                continue
            name = node.children[0].text.decode("utf-8", "replace")
            lower = name.lower()
            line = node.start_point.row + 1
            if lower in PS_KNOWN:
                suffix = " with -WhatIf" if re.search(rb"-WhatIf\b", node.text, re.I) else ""
                label = f"{VERBS[PS_KNOWN[lower]]} ({name}{suffix})"
            elif lower in PS_ALIASES:
                label = f"Contains the alias {name}, which was not resolved"
            else:
                if name not in commands:
                    commands.append(name)
                continue
            if label not in seen:
                seen.add(label)
                claims.append(Claim("operation", label, "ts_command", line))
        if commands:
            claims.append(Claim("commands", "Uses: " + ", ".join(commands[:6]), "ts_command", None))

    outcome = "partial" if root is None or root.has_error else "ok"
    return Evidence(PS_READER, outcome, tuple(claims), _tile(path, "PowerShell", purpose, claims), {"kind": "PowerShell"}, tuple(warnings))


# ----------------------------------------------------------------------------- entry point

def read(path: Path, limits: Limits) -> Evidence:
    with path.open("rb") as handle:
        data = handle.read(limits.text_bytes + 1)
    warnings: list[str] = []
    if len(data) > limits.text_bytes:
        data = data[: limits.text_bytes]
        warnings.append(f"Only the first {limits.text_bytes // KIB} KiB were analysed.")
    powershell = path.suffix.lower() in POWERSHELL_SUFFIXES
    text = _decode(data, python=not powershell)
    if powershell:
        return _read_powershell(path, text, warnings)
    return _read_python(path, text, warnings)
