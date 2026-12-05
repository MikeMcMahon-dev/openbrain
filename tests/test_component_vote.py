"""Component vote (OPENBRAIN_COMPONENT_VOTE): an additive, rank-based lift for current living docs.

It replaces the multiplier (OPENBRAIN_COMPONENT_BOOST) because a multiplier scales with the
row's own score: in RRF's narrow band, x2.0 let a living doc that ranked 10th in both
retrievers overtake a plain note that ranked 1st in both (measured live, 2026-12-05). The vote
adds at most weight/(K+1): it overtakes a better-ranked row only when their gap is smaller
than that. Whether that protects a clear winner depends on the weight - which is why the
weight comes from the harness sweep (0.075 on 2026-12-05), not from this bound alone.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from api import knowledge_retrieval as kr

K = kr._RRF_K


def _row(rid, *, component=None, status="current", doc=None):
    tags = [f"component:{component}"] if component else []
    # 30+ words: under 30 the whole-doc table's length penalty scales the fused score before
    # the vote is added, which would test the penalty, not the vote.
    r = {"id": rid, "content": " ".join(["network"] * 40),
         "domain": "Network", "environment": "Production", "system": "SpectreNet",
         "tags": tags, "status": status}
    if doc:
        r.update(document_id=doc, chunk_index=0, heading=None)
    return r


def _run(rows, *, vote=0.0, boost=1.0, table="knowledge"):
    """Same order in both retrievers, so list position = rank in each."""
    cands = [dict(r) for r in rows]
    with patch.object(kr, "_COMPONENT_VOTE", vote), patch.object(kr, "_COMPONENT_BOOST", boost), \
         patch.object(kr, "_RECENCY_HALFLIFE_DAYS", 0.0), \
         patch.object(kr, "embedding_request", return_value=[0.1] * 8), \
         patch.object(kr, "search_knowledge_vector_candidates", return_value=cands), \
         patch.object(kr, "search_knowledge_keyword_candidates", return_value=cands):
        return kr.retrieve_knowledge("q", 20, owner=None, filters={"status": None}, table=table)


def _by_id(res):
    return {r["id"]: r for r in res}


def _plain_first_component_tenth():
    return [_row("exact")] + [_row(f"p{i}") for i in range(1, 10)] + [_row("living", component="x")]


def test_multiplier_lets_a_tenth_place_living_doc_overtake_a_double_first(monkeypatch):
    """The defect, pinned: x2.0 puts rank-10-in-both above rank-1-in-both."""
    res = _run(_plain_first_component_tenth(), boost=2.0)
    assert res[0]["id"] == "living"


def test_vote_at_the_tuned_weight_does_not_overtake_a_double_first():
    assert _run(_plain_first_component_tenth(), vote=0.075)[0]["id"] == "exact"


@pytest.mark.parametrize("vote", [0.075, 0.2, 0.5, 1.0])
def test_vote_overtakes_only_when_its_cap_exceeds_the_gap(vote):
    """Rank 1 vs rank 10 in both lists: the living doc wins iff vote/(K+1) > the gap."""
    gap = 2 / (K + 1) - 2 / (K + 11)
    winner = _run(_plain_first_component_tenth(), vote=vote)[0]["id"]
    assert winner == ("living" if vote / (K + 1) > gap else "exact")


def test_vote_settles_a_close_call():
    """Living doc 2nd in both, plain note 1st: the gap is 2/(K+1) - 2/(K+2), so a vote above
    that gap - and only above it - lifts the living doc."""
    rows = [_row("plain"), _row("living", component="x")]
    gap_weight = (2 / (K + 1) - 2 / (K + 2)) * (K + 1)   # vote weight that exactly closes it
    assert _run(rows, vote=gap_weight * 0.9)[0]["id"] == "plain"
    assert _run(rows, vote=gap_weight * 1.1)[0]["id"] == "living"


def test_vote_amount_is_weight_over_doc_rank():
    rows = [_row("a", component="x"), _row("plain"), _row("b", component="y")]
    got = _by_id(_run(rows, vote=0.1))
    assert got["a"]["signals"]["component_vote_added"] == pytest.approx(0.1 / (K + 1))
    assert got["b"]["signals"]["component_vote_added"] == pytest.approx(0.1 / (K + 2))
    assert got["plain"]["signals"]["component_vote_added"] == 0.0


def test_vote_off_changes_nothing():
    rows = [_row("plain"), _row("living", component="x")]
    off = _by_id(_run(rows, vote=0.0))
    assert all(r["signals"]["component_vote_added"] == 0.0 for r in off.values())
    assert [r["id"] for r in _run(rows, vote=0.0)] == ["plain", "living"]


def test_non_component_score_untouched_by_vote():
    rows = [_row("living", component="x"), _row("plain")]
    off, on = _by_id(_run(rows)), _by_id(_run(rows, vote=0.5))
    assert on["plain"]["score"] == pytest.approx(off["plain"]["score"])


def test_stale_component_gets_no_vote():
    """A superseded row keeps its component:* tag; voting for it would re-bury the live one."""
    rows = [_row("old", component="x", status="historical"), _row("live", component="x")]
    got = _by_id(_run(rows, vote=0.5))
    assert got["old"]["signals"]["component_vote_added"] == 0.0
    assert got["live"]["signals"]["component_vote_added"] > 0.0


def test_chunks_of_one_doc_share_its_vote_rank():
    """Ranked per document: a doc's second chunk must not take the next doc's vote rank."""
    rows = [_row("d1c0", component="x", doc="D1"), _row("d1c1", component="x", doc="D1"),
            _row("d2c0", component="y", doc="D2")]
    cands = [dict(r) for r in rows]
    with patch.object(kr, "_COMPONENT_VOTE", 0.1), patch.object(kr, "_COMPONENT_BOOST", 1.0), \
         patch.object(kr, "_RECENCY_HALFLIFE_DAYS", 0.0), \
         patch.object(kr, "embedding_request", return_value=[0.1] * 8), \
         patch.object(kr, "search_knowledge_vector_candidates", return_value=cands), \
         patch.object(kr, "search_knowledge_keyword_candidates", return_value=cands), \
         patch.object(kr, "collapse_chunks", side_effect=lambda rows: rows):
        got = _by_id(kr.retrieve_knowledge("q", 20, owner=None, filters={"status": None},
                                           table="knowledge_chunked"))
    assert got["d1c1"]["signals"]["component_vote_added"] == pytest.approx(0.1 / (K + 1))
    assert got["d2c0"]["signals"]["component_vote_added"] == pytest.approx(0.1 / (K + 2))
