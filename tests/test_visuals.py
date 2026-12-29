"""The visual layer: file families and colours, how long since a card was touched, the overview of the whole shelf, and the
plain-words "why you might have it" and "how you could use it". Synthetic files only."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime

import pytest

from conftest import view_of
from shelf_app import compose, query, visuals

NOW = datetime(2026, 12, 28, 12).timestamp()
DAY = 86400


def ago(days):
    return NOW - days * DAY


# ------------------------------------------------------------------ families and ages

def test_every_kind_belongs_to_one_family_and_unknown_kinds_are_other():
    kinds = [k for f in visuals.FAMILIES for k in f.kinds]
    assert len(kinds) == len(set(kinds))
    assert set(compose.KIND_LABELS) - {"file"} <= set(kinds)
    assert visuals.family_of("python").key == visuals.family_of("powershell").key == "code"
    assert visuals.family_of("psd").key == visuals.family_of("pack").key == "design"
    assert visuals.family_of("file") is visuals.OTHER and visuals.family_of("nonsense") is visuals.OTHER
    assert all(k in visuals.KIND_CODE for k in compose.KIND_LABELS)


@pytest.mark.parametrize("days,key,text,short", [
    (0.2, "week", "today", "today"), (1.5, "week", "yesterday", "1d"), (6, "week", "6 days ago", "6d"),
    (20, "month", "2 weeks ago", "2w"), (60, "quarter", "2 months ago", "2mo"), (200, "year", "7 months ago", "7mo"),
    (400, "old", "13 months ago", "13mo"), (800, "ancient", "2 years ago", "2y"), (3000, "ancient", "8 years ago", "8y")])
def test_age_words_and_buckets_follow_the_days_since_it_was_touched(days, key, text, short):
    assert visuals.bucket_of(ago(days), NOW).key == key
    assert visuals.age_text(ago(days), NOW) == text and visuals.short_age(ago(days), NOW) == short


def test_an_unknown_date_is_said_to_be_unknown_and_a_future_date_counts_as_today():
    assert visuals.bucket_of(None, NOW) is None and visuals.age_text(None, NOW) == "date unknown"
    assert visuals.short_age(None, NOW) == "" and visuals.age_text(NOW + 5 * DAY, NOW) == "today"


# ------------------------------------------------------------------ filtering by family and age

def test_the_age_filter_keeps_only_cards_touched_in_that_window(scanned):
    store = scanned[0]
    views = [compose.compose(c) for c in store.cards()]
    old = [replace(v, touched=ago(900)) for v in views[:3]] + [replace(v, touched=ago(2)) for v in views[3:]]
    in_window = query.select(old, query.Filter("library", show_individual=True, age="ancient"), NOW)
    assert {v.id for v in in_window} == {v.id for v in old[:3]}
    unknown = [replace(v, touched=None) for v in views]
    assert query.select(unknown, query.Filter("library", show_individual=True, age="week"), NOW) == []
    assert len(query.select(unknown, query.Filter("library", show_individual=True), NOW)) == len(views)


# ------------------------------------------------------------------ the overview

def _views(scanned, **changes):
    return [replace(compose.compose(c), **changes) for c in scanned[0].cards()]


def test_the_overview_counts_families_and_ages_and_agrees_with_the_shelf(scanned):
    views = [v for v in _views(scanned, touched=ago(10)) if not v.parent_id]
    data = visuals.overview(views, NOW)
    assert data.total == len(views) == sum(c.count for c in data.families) == sum(c.count for c in data.ages)
    assert [c.count for c in data.families] == sorted((c.count for c in data.families), reverse=True)
    assert [c.key for c in data.ages] == [b.key for b in visuals.AGE_BUCKETS]  # every bucket, newest first, zeros included
    assert next(c for c in data.ages if c.key == "month").count == data.total


def test_the_overview_lists_what_is_half_done_forgotten_and_new(scanned):
    views = [v for v in _views(scanned) if not v.parent_id]
    first, second, third = views[0], views[1], views[2]
    changed = [replace(first, next_action="Add the --top flag", touched=ago(5)),
               replace(second, purpose="Resizes pictures", touched=ago(800)),
               replace(third, inbox=True, touched=ago(1))] + [replace(v, purpose=None, touched=ago(3)) for v in views[3:]]
    data = visuals.overview(changed, NOW)
    assert [p.card_id for p in data.unfinished] == [first.id] and data.unfinished[0].line == "Add the --top flag"
    assert [p.card_id for p in data.forgotten] == [second.id] and "Resizes pictures" in data.forgotten[0].line
    assert "2 years ago" in data.forgotten[0].line
    assert [p.card_id for p in data.arrivals] == [third.id]


def test_an_empty_shelf_has_an_empty_overview():
    data = visuals.overview([], NOW)
    assert (data.total, data.families, data.unfinished, data.forgotten, data.arrivals) == (0, (), (), (), ())


# ------------------------------------------------------------------ why and how

def test_a_script_says_how_to_run_it_and_what_it_takes(scanned):
    store = scanned[0]
    ps = replace(view_of(store, "Downloads/trial.ps1"), touched=ago(400))
    advice = visuals.guidance(ps, NOW, siblings=3)
    assert advice.how[0] == "To run it: .\\trial.ps1 -Path <value> -Top <value>"
    assert any("Path, Top" in line for line in advice.how)
    assert advice.why[0].startswith("It lives in “Downloads”, beside 3 other things.")
    assert any("Downloads folder" in line for line in advice.why)
    assert any("13 months ago" in line for line in advice.why)
    py = visuals.guidance(view_of(store, "Downloads/whatever.py"), NOW)
    assert py.how[0] == 'To run it: python "whatever.py"' and any("rename_all" in line for line in py.how)


def test_each_kind_gets_a_how_built_from_what_was_read(scanned):
    store = scanned[0]
    how = {rel: visuals.guidance(view_of(store, rel), NOW).how for rel in (
        "Downloads/Untitled-7.psd", "Downloads/portable_x64.zip", "Downloads/setup_2.1.exe", "Experiments/LED clock build",
        "Experiments/Weekend scripts")}
    assert "480×640" in how["Downloads/Untitled-7.psd"][0] and "3 layers" in how["Downloads/Untitled-7.psd"][0]
    assert "4 files" in how["Downloads/portable_x64.zip"][0] and "Start with cutout/README.md" in how["Downloads/portable_x64.zip"][1]
    assert "unknown" in how["Downloads/setup_2.1.exe"][0] and "Check where it came from" in how["Downloads/setup_2.1.exe"][0]
    assert "6 files" in how["Experiments/LED clock build"][0] and "mostly Python" in how["Experiments/LED clock build"][0]
    assert "9 loose scripts" in how["Experiments/Weekend scripts"][0]


def test_the_folders_around_a_file_say_what_it_is_part_of(scanned):
    base = replace(view_of(scanned[0], "Downloads/whatever.py"), touched=None)
    node = replace(base, rel_path="ComfyUI/custom_nodes/Comfy_Nodes/__init__.py")
    why, how = visuals.guidance(node, NOW, siblings=4).why, visuals.guidance(node, NOW).how
    assert "“ComfyUI” is ComfyUI, an image-generation tool." in why
    assert any("“custom_nodes” is where ComfyUI keeps its add-ons" in line for line in why)
    assert "So it is probably part of an add-on you installed: “Comfy_Nodes”." in why
    assert any(line.startswith("__init__.py only marks its folder") and "“Comfy_Nodes” as a whole" in line for line in why)
    assert why[-1].startswith("Shelf is guessing from the folders")
    assert how[0].startswith("On its own it does little") and "Use “Comfy_Nodes” as a whole" in how[1]
    assert visuals.guidance(node, NOW).folder == "ComfyUI/custom_nodes/Comfy_Nodes"
    assert visuals.guidance(replace(base, rel_path="a/b/c/tool.py"), NOW).folder == "a/b/c"
    assert visuals.guidance(replace(base, rel_path="tool.py"), NOW).folder == ""
    lib = replace(base, rel_path="proj/.venv/Lib/site-packages/requests/api.py")
    assert visuals.support_reason(lib) and "something installed, not something you made" in " ".join(visuals.guidance(lib, NOW).why)
    assert visuals.support_reason(replace(base, rel_path="tools/psmod/Admin.psd1", kind="powershell"))


def test_install_markers_match_whole_folder_names_only(scanned):
    base = view_of(scanned[0], "Downloads/whatever.py")
    for rel in (".github/scripts/check.py", "venv-tools/run.py", "my.gitignore/x.py", "node_modules_notes/a.py"):
        assert visuals.support_reason(replace(base, rel_path=rel)) == "", rel
    for rel in (".git/hooks/pre.py", "p/.venv/x.py", "p/node_modules/a/b.py", "p/venv/x.py", "p/site-packages/y/z.py"):
        assert visuals.support_reason(replace(base, rel_path=rel)), rel
    assert any("ComfyUI_windows_portable" in line for line in
               visuals.guidance(replace(base, rel_path="ComfyUI_windows_portable/x.py"), NOW).why)  # tool names may be a prefix


def test_the_folder_filter_matches_the_folder_and_what_is_under_it_not_look_alikes(scanned):
    base = view_of(scanned[0], "Downloads/whatever.py")
    root = base.abs_path.parents[1]
    names = ("tools/a.py", "tools/sub/b.py", "tools-backup/c.py", "notes/tools.py")
    views = [replace(base, id=n, rel_path=n, abs_path=root / n) for n in names]
    other_root = replace(base, id="other", rel_path="tools/d.py", abs_path=root.parent / "elsewhere" / "tools" / "d.py")
    chosen = visuals.folder_path(views[0], "tools")
    assert chosen == root / "tools"
    got = {v.id for v in query.select([*views, other_root], query.Filter(folder=chosen), NOW)}
    assert got == {"tools/a.py", "tools/sub/b.py"}


def test_a_real_script_is_not_a_support_file_and_your_own_marks_are_never_overridden(scanned):
    base = view_of(scanned[0], "Downloads/whatever.py")
    assert visuals.support_reason(base) == ""
    plain = replace(base, rel_path="ComfyUI/custom_nodes/Comfy_Nodes/nodes.py")
    assert visuals.support_reason(plain) == ""  # an add-on's own code is not a support file, only a hint about where it came from
    init = replace(base, rel_path="pkg/__init__.py")
    assert visuals.support_reason(init)
    for mark in ({"saved": True}, {"work_state": "in_progress"}, {"note": "I wrote this"}):
        assert visuals.support_reason(replace(init, **mark)) == ""


def test_hide_support_files_filters_them_in_the_library_only(scanned):
    base = view_of(scanned[0], "Downloads/whatever.py")
    init = replace(base, id="x1", rel_path="pkg/__init__.py")
    kept = replace(base, id="x2", rel_path="pkg/sub/__init__.py", saved=True)
    views = [base, init, kept]
    ids = lambda **kw: {v.id for v in query.select(views, query.Filter(**kw), NOW)}  # noqa: E731
    assert ids() == {base.id, "x1", "x2"}
    assert ids(hide_support=True) == {base.id, "x2"}
    assert ids(section="saved", hide_support=True) == {"x2"}


def test_guidance_admits_it_cannot_tell_why_and_uses_only_what_the_owner_did(scanned):
    view = replace(view_of(scanned[0], "Downloads/whatever.py"), touched=None)
    assert any("cannot tell why you kept it" in line for line in visuals.guidance(view, NOW).why)
    kept = visuals.guidance(replace(view, saved=True, work_state="in_progress"), NOW, linked=2).why
    assert "You saved it." in kept and "You marked it in progress." in kept and "You linked it to 2 other cards." in kept
    assert not any("cannot tell" in line for line in kept)
    missing = replace(view, status="missing")
    assert visuals.guidance(missing, NOW).how[0].startswith("The original is missing")
