"""Pre/post-write checks in scripts/ob_ingest.py (home-lab docs/checks-ledger.md).

Each was a documented rule that got skipped in practice: ingest from merged main, one current
row per component, fetch the row back, run the chunk integrity check. They now run inside the
ingest. Every test here is a case that must go RED - plus the green case beside it, so a check
that always fails is caught as well as one that never does.
"""
from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "ob_ingest", Path(__file__).resolve().parent.parent / "scripts" / "ob_ingest.py")
ob = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ob)


# --- one-row-per-component ---------------------------------------------------------------

def _plan(would=None, similar=()):
    return {"would_supersede": would,
            "current_state": {"similar_living_docs": [
                {"component_key": k, "system": s, "id": "abcdef12-x", "similarity": 0.97}
                for k, s in similar]}}


def test_component_current_in_other_system_stops():
    msg = ob.check_component_not_elsewhere(
        _plan(similar=[("qnap-gotchas", "SpectreNet")]), "qnap-gotchas", "StanzaLab")
    assert msg and "SpectreNet" in msg and "SECOND" in msg


def test_component_prefix_is_normalised():
    assert ob.check_component_not_elsewhere(
        _plan(similar=[("qnap-gotchas", "SpectreNet")]), "component:qnap-gotchas", "X")


def test_update_in_place_is_fine():
    assert ob.check_component_not_elsewhere(
        _plan(would={"id": "old"}, similar=[("qnap-gotchas", "SpectreNet")]),
        "qnap-gotchas", "SpectreNet") is None


def test_genuinely_new_component_is_fine():
    assert ob.check_component_not_elsewhere(
        _plan(similar=[("pki-gotchas", "SpectreNet")]), "brand-new-gotchas", "SpectreNet") is None


# --- ingest-from-merged-main -------------------------------------------------------------

@pytest.fixture
def repo(tmp_path):
    """A repo with an origin whose main holds doc.md."""
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    run = lambda *a, cwd=None: subprocess.run(a, cwd=cwd, check=True, capture_output=True)  # noqa: E731
    run("git", "init", "-q", "--bare", "-b", "main", str(origin))
    run("git", "clone", "-q", str(origin), str(work))
    # core.hooksPath: the global git template installs a pre-push hook that blocks pushing to
    # main - correct everywhere except this throwaway fixture, whose origin must have a main.
    for k, v in (("user.email", "t@t"), ("user.name", "t"), ("commit.gpgsign", "false"),
                 ("core.hooksPath", "/dev/null")):
        run("git", "config", k, v, cwd=work)
    (work / "doc.md").write_text("merged text\n")
    run("git", "add", "doc.md", cwd=work)
    run("git", "commit", "-q", "-m", "x", cwd=work)
    run("git", "push", "-q", "origin", "HEAD:main", cwd=work)
    return work


def test_file_identical_to_origin_main_passes(repo):
    ok, msg = ob.check_source_is_merged(str(repo / "doc.md"))
    assert ok, msg


def test_locally_edited_file_stops(repo):
    (repo / "doc.md").write_text("merged text\nplus an unmerged edit\n")
    ok, msg = ob.check_source_is_merged(str(repo / "doc.md"))
    assert not ok and "differs from origin/main" in msg


def test_file_not_on_origin_main_stops(repo):
    (repo / "new.md").write_text("never merged\n")
    ok, msg = ob.check_source_is_merged(str(repo / "new.md"))
    assert not ok and "does not exist on origin/main" in msg


def test_unreachable_origin_fails_closed(repo):
    subprocess.run(["git", "-C", str(repo), "remote", "set-url", "origin", "/nonexistent/x.git"],
                   check=True)
    ok, msg = ob.check_source_is_merged(str(repo / "doc.md"))
    assert not ok and "cannot fetch" in msg


def test_file_outside_any_repo_is_not_applicable(tmp_path):
    f = tmp_path / "loose.md"
    f.write_text("x")
    ok, _ = ob.check_source_is_merged(str(f))
    assert ok


def test_stdin_is_not_applicable():
    ok, _ = ob.check_source_is_merged(None)
    assert ok


# --- ingest-row-verified -----------------------------------------------------------------

@pytest.fixture
def vault(monkeypatch):
    """Fake vault: rows {id: [notes]} and which ids are current for the component."""
    v = {"rows": {}, "current": []}
    monkeypatch.setattr(ob, "fetch_notes", lambda base, tok, ids: v["rows"].get(ids[0], []))
    monkeypatch.setattr(ob, "current_component_rows",
                        lambda base, tok, body, system, comp: list(v["current"]))
    monkeypatch.setattr(ob.time, "sleep", lambda s: None)
    return v


def _notes(text, status="current"):
    parts = text.split("\n\n")
    return [{"chunk_index": i, "text": t, "status": status} for i, t in enumerate(parts)]


def _verify(body, superseded=None):
    return ob.verify_written("b", "t", body, "SpectreNet", "x-gotchas", superseded)


def test_new_row_with_exact_text_replacing_old_passes(vault):
    vault["rows"] = {"new": _notes("# T\n\nbody one\n\nbody two"),
                     "old": _notes("# T\n\nold", status="historical")}
    vault["current"] = ["new"]
    assert _verify("# T\n\nbody one\n\nbody two", "old") == ("new", [])


def test_accepted_but_nothing_current_fails(vault):
    new_id, probs = _verify("x")
    assert new_id is None and "nothing was written" in probs[0]


def test_old_row_still_the_current_one_fails(vault):
    """'accepted', but the component still points at the predecessor with the old text."""
    vault["rows"] = {"old": _notes("old text")}
    vault["current"] = ["old"]
    _, probs = _verify("new text", "old")
    assert any("did not replace it" in p for p in probs)


def test_text_mismatch_fails(vault):
    vault["rows"] = {"new": _notes("# T\n\ntruncated")}
    vault["current"] = ["new"]
    _, probs = _verify("# T\n\nthe full text")
    assert any("does not carry the text" in p for p in probs)


def test_two_current_rows_fails(vault):
    vault["current"] = ["a", "b"]
    _, probs = _verify("x")
    assert "2 current rows" in probs[0]


def test_predecessor_still_current_fails(vault):
    vault["rows"] = {"new": _notes("x"), "old": _notes("y")}
    vault["current"] = ["new"]
    _, probs = _verify("x", "old")
    assert any("still current" in p for p in probs)


def test_listed_current_but_unfetchable_fails(vault):
    vault["current"] = ["ghost"]
    _, probs = _verify("x")
    assert any("fetch returned nothing" in p for p in probs)


# --- chunk-integrity-after-ingest --------------------------------------------------------

@pytest.fixture
def fake_root(monkeypatch, tmp_path):
    """A repo root with the venv python and the check script present, so these tests exercise
    the subprocess result and not whether THIS machine has open-brain/.venv. CI has no .venv:
    the first version passed locally and failed in CI (openbrain#146)."""
    (tmp_path / ".venv" / "bin").mkdir(parents=True)
    (tmp_path / ".venv" / "bin" / "python3").write_text("")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "chunk_integrity_check.py").write_text("")
    monkeypatch.setattr(ob, "__file__", str(tmp_path / "scripts" / "ob_ingest.py"))
    return tmp_path


def test_chunk_check_failure_is_reported(monkeypatch, fake_root):
    monkeypatch.setattr(ob.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a, 1, stdout="chunk_integrity_check: FAIL 3 current rows have no chunks\n", stderr=""))
    msg = ob.run_chunk_integrity()
    assert msg and "FAILED" in msg and "no chunks" in msg


def test_chunk_check_pass(monkeypatch, fake_root):
    monkeypatch.setattr(ob.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a, 0, stdout="chunk_integrity_check: OK\n", stderr=""))
    assert ob.run_chunk_integrity() is None


def test_chunk_check_missing_venv_fails_closed(monkeypatch, tmp_path):
    monkeypatch.setattr(ob, "__file__", str(tmp_path / "scripts" / "ob_ingest.py"))
    msg = ob.run_chunk_integrity()
    assert msg and "cannot run" in msg


# --- brain-commit-timestamp --------------------------------------------------------------

def test_stamp_writes_utc_timestamp(monkeypatch, tmp_path):
    f = tmp_path / "last_brain_commit.txt"
    f.write_text("2026-11-01T22:04:01Z\n")
    monkeypatch.setenv("OB_LAST_BRAIN_COMMIT", str(f))
    assert ob.stamp_brain_commit() is None
    stamp = f.read_text().strip()
    assert stamp != "2026-11-01T22:04:01Z"
    assert ob.re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", stamp)


def test_stamp_unwritable_path_is_reported(monkeypatch, tmp_path):
    monkeypatch.setenv("OB_LAST_BRAIN_COMMIT", str(tmp_path / "no-such-dir" / "x.txt"))
    msg = ob.stamp_brain_commit()
    assert msg and "could not stamp" in msg
