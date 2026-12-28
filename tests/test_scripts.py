"""A4: scripts are described from what they say, never by running them."""
from __future__ import annotations

from pathlib import Path

from shelf_app import readers, demo


def read(tmp_path: Path, name: str, text: str | bytes, kind: str = "python"):
    path = tmp_path / name
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    return readers.read(path, kind)


def texts(ev, field):
    return [c.text for c in ev.claims if c.field == field]


def test_docstring_gives_purpose_and_operation_with_line_numbers(tmp_path):
    ev = read(tmp_path, "whatever.py", demo.WHATEVER_PY)
    purpose = ev.first("purpose")
    assert (purpose.text, purpose.basis, purpose.line) == ("Rename photos by date", "module_docstring", 1)
    op = next(c for c in ev.claims if c.field == "operation")
    assert op.text == "Can rename or move files (os.rename)" and op.line == 14
    assert ev.cover.label == "Illustration"


def test_sentinel_is_never_executed(tmp_path):
    marker = tmp_path / "executed.marker"
    ev = read(tmp_path, "boom.py", f'open({str(marker)!r}, "w").write("ran")\nraise SystemExit("must not run")\n')
    assert not marker.exists()
    assert "Can write files (open for writing)" in texts(ev, "operation")


def test_commands_in_comments_and_strings_do_not_count(tmp_path):
    ev = read(tmp_path, "quiet.py", '# os.remove("x")\nNOTE = "os.remove(path)"\nprint(NOTE.replace("a", "b"))\n')
    assert texts(ev, "operation") == []


def test_imported_names_resolve_but_unknown_receivers_stay_literal(tmp_path):
    ev = read(tmp_path, "mix.py", "from os import rename\nrename('a', 'b')\ndf.rename(columns={})\n")
    assert texts(ev, "operation") == ["Can rename or move files (os.rename)", "Contains a .rename() call"]


def test_dynamic_code_is_flagged_not_analysed(tmp_path):
    ev = read(tmp_path, "dyn.py", "exec(open('x').read())\n")
    assert any("dynamic code" in t for t in texts(ev, "operation"))


def test_command_line_options_and_functions_are_listed(tmp_path):
    src = 'import argparse\ndef main(): pass\np = argparse.ArgumentParser()\np.add_argument("--dry-run")\n'
    ev = read(tmp_path, "cli.py", src)
    assert texts(ev, "options") == ["Command-line options: --dry-run"]
    assert texts(ev, "functions") == ["Defines: main"]


def test_syntax_error_keeps_comments_and_names_with_a_warning(tmp_path):
    ev = read(tmp_path, "bad.py", "# Sort the inbox\ndef sort_inbox(:\n    pass\n")
    assert ev.outcome == "partial" and any("Could not parse" in w for w in ev.warnings)
    assert ev.first("purpose").text == "Sort the inbox" and ev.first("purpose").basis == "leading_comment"
    assert texts(ev, "functions") == ["Defines: sort_inbox"]


def test_script_without_description_claims_no_purpose(tmp_path):
    ev = read(tmp_path, "test.py", 'print("hi")\n')
    assert ev.first("purpose") is None


def test_latin1_encoding_cookie_is_honoured(tmp_path):
    ev = read(tmp_path, "old.py", "# -*- coding: latin-1 -*-\n\"\"\"Caf\xe9 report.\"\"\"\n".encode("latin-1"))
    assert ev.first("purpose").text == "Café report"


def test_oversized_script_is_read_only_up_to_the_budget(tmp_path):
    ev = read(tmp_path, "big.py", '"""Big."""\n' + "x = 1\n" * 200_000)
    assert any("first 512 KiB" in w for w in ev.warnings)


def test_powershell_comment_help_and_operations(tmp_path):
    src = ("<#\n.SYNOPSIS\nTidy the downloads folder.\n#>\nparam([string]$Path)\n"
           "# Remove-Item in a comment does not count\nRename-Item $Path -WhatIf\nrm old.txt\niex $cmd\n")
    ev = read(tmp_path, "tidy.ps1", src, "powershell")
    purpose = ev.first("purpose")
    assert (purpose.text, purpose.basis, purpose.line) == ("Tidy the downloads folder", "comment_help", 3)
    ops = texts(ev, "operation")
    assert "Can rename or move files (Rename-Item with -WhatIf)" in ops
    assert "Contains the alias rm, which was not resolved" in ops
    assert not any("Remove-Item" in t for t in ops)
    assert any("dynamic code" in t for t in ops)
    assert texts(ev, "parameters") == ["Parameters: Path"]


def test_powershell_leading_comment_is_a_modest_purpose(tmp_path):
    ev = read(tmp_path, "t.ps1", "# Tidy the desktop\nMove-Item a b\n", "powershell")
    assert ev.first("purpose").basis == "leading_comment"


def test_powershell_parse_trouble_is_reported_but_help_survives(tmp_path):
    ev = read(tmp_path, "odd.ps1", "<#\n.SYNOPSIS\nList things.\n#>\nparam([int]$Top = 10)\n", "powershell")
    assert ev.outcome == "partial" and any("could not be parsed" in w for w in ev.warnings)
    assert ev.first("purpose").text == "List things"


def test_powershell_utf16_file_with_bom(tmp_path):
    src = "# List drives\nGet-PSDrive\n".encode("utf-16")
    ev = read(tmp_path, "u16.ps1", src, "powershell")
    assert ev.first("purpose").text == "List drives"


def test_demo_powershell_parses_cleanly(tmp_path):
    ev = read(tmp_path, "trial.ps1", demo.TRIAL_PS1, "powershell")
    assert ev.outcome == "ok" and not ev.warnings
