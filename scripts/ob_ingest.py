#!/usr/bin/env python3
"""ob_ingest.py — ingest a note DIRECTLY into OpenBrain, bypassing the claude.ai
MCP connector edge.

WHY: the MCP path (mcp__claude_ai_OpenBrain__ingest) traverses Anthropic's
connector edge, whose Cloudflare WAF blocks request bodies containing
shell-command / system-path tokens (sudo, /etc/..., unix://..., etc.) as a
command-injection false positive — a bad fit for an SRE knowledge vault. This
hits OpenBrain's own Vercel API instead, so exact commands are preserved verbatim.
Proven 2026-07-19: identical command-heavy body -> WAF-blocked via MCP, HTTP 200
via this direct path.

TOKEN (never hardcoded): read at runtime from $OPENBRAIN_TOOL_ACCESS_TOKEN, else
the OPENBRAIN_TOOL_ACCESS_TOKEN line in <repo>/.env.local (gitignored).

USAGE:
  echo "note text" | python scripts/ob_ingest.py --subject session-context --topic session-wrap
  python scripts/ob_ingest.py --file wrap.md --subject session-context --topic session-wrap \
      --domain Network --environment Production --tags SpectreNet,Ops

LIVING DOCS vs EVENT NOTES (ADR-008):
  A "living" current-state doc (topology, inventory, config-of-record) should carry a
  --component IDENTITY so a re-ingest REPLACES the prior current row in place instead of
  piling up a second competing 'current' note. Everything else (session wraps, incident
  reports) omits --component and is append-only history.

    # living doc — replaces the prior SpectreNet DNS current-state row:
    python scripts/ob_ingest.py --file dns-state.md --subject spectrenet-dns \
        --domain Network --environment Production --component dns-current-state

PLAN/APPLY (ADR ingest airlock):
  Every ingest now plans FIRST, automatically. The plan is read-only; it returns the living docs
  already in scope plus a short-lived `plan_token` bound to this exact content, and the token is
  folded into the ingest so the write is provably the thing that was planned.

  When living docs are in scope you must say which this is. There is no default:
    --component <name>          this UPDATES that living doc (supersedes it in place)
    --ack-not-updating          this is an append-only note; declines every candidate BY NAME
    --decline-reason "<why>"    additionally required when a candidate scores at or above the
                                plan's decline_reason_threshold

  The script deliberately does NOT auto-fill the decline list from the plan it just fetched —
  that would be rubber-stamping its own output. It stops with exit code 2 and prints the plan.

  --plan alone previews and exits, writing nothing. --no-plan is an escape hatch for when
  /api/plan_ingest is unreachable; it sends no token and will be rejected once
  OPENBRAIN_REQUIRE_INGEST_PLAN is on.

  The vault can change inside the token's TTL, so the server re-derives candidates at apply time.
  If one appeared since the plan, the apply 409s naming it — re-run and decide again.

TAGS ARE PRE-CHECKED (ADR-012):
  Ingest folds tags to the controlled vocabulary and silently parks anything unknown in
  tag_proposals — the write succeeds, the JSON echo looks tagged, and the tags are not on the
  row. The plan now reports which of --tags are canonical and which would be parked, and this
  script STOPS (exit 2) on any unknown tag BEFORE writing. Get them decided first:

    .venv/bin/python scripts/tag_review.py --approve <TAG> --yes      # new canonical tag
    .venv/bin/python scripts/tag_review.py --list                     # see what exists to reuse
    (or just drop the tag from --tags)

  then re-run. If an agent is driving this for Mike, SURFACE the unknown tags to him as a
  choice per tag (approve / reuse an existing tag / drop) — do not approve on his behalf and
  do not pass --allow-unknown-tags to make the stop go away. That flag exists for the case
  where parking in the queue is the intent.

CHECKS ARE PART OF THE INGEST (home-lab docs/checks-ledger.md):
  Each was a documented rule that got skipped in practice, so it now runs on every ingest.
  Before writing (exit 2, nothing written), for --component ingests:
    - the --file must be byte-identical to origin/main (after a fetch). --unmerged-ok "<why>"
      overrides, and prints the reason.
    - the component must not already be current under a DIFFERENT --system (that would create
      a second current row instead of updating).
  After writing (exit 3 = written but NOT verified):
    - --component: exactly one current row for the component, carrying the exact text sent,
      and the superseded predecessor no longer current.
    - every ingest: chunk_integrity_check.py (needs open-brain/.venv).
  Known gap: an append-only note (no --component) cannot be fetched back - the response
  carries no row id - so only the chunk check runs for it.

  Every accepted write also stamps ~/.claude/last_brain_commit.txt, which session_guard reads to
  decide whether to nag about committing to the Brain. Only the MCP ingest tool's PostToolUse
  hook used to write it, so ingests through this script left the nag firing.

  --component X  adds the tag `component:X` (ADR-008 identity key). The (system, component:X)
  pair is the supersession identity, so `--system` is REQUIRED with --component — a null
  system is what made the identity unsatisfiable on purpose (ADR-018 P2 / ADR-019).
  --no-supersede disables the auto-retire (append even if a current row exists — rarely wanted).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_BASE = os.getenv("OPENBRAIN_API_BASE", "https://openbrain-rouge.vercel.app")


def load_token(explicit: str | None = None) -> str | None:
    if explicit:
        return explicit
    env = os.getenv("OPENBRAIN_TOOL_ACCESS_TOKEN")
    if env:
        return env.strip()
    # script lives in <repo>/scripts/ ; token is in <repo>/.env.local (gitignored)
    env_local = Path(__file__).resolve().parent.parent / ".env.local"
    if env_local.is_file():
        for line in env_local.read_text().splitlines():
            line = line.strip()
            if line.startswith("OPENBRAIN_TOOL_ACCESS_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def fetch_plan(base: str, token: str, body: str,
               system: str | None, component: str | None,
               tags: list[str] | None = None) -> dict:
    """POST the plan. Read-only on the server — writes nothing, returns current state plus a
    short-lived token bound to this exact content."""
    req = urllib.request.Request(
        base.rstrip("/") + "/api/plan_ingest",
        data=json.dumps({"source": body, "system": system, "component": component,
                         "tags": tags or []}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as exc:
        sys.exit(f"plan failed: HTTP {exc.code} {exc.read().decode()[:400]}")
    except urllib.error.URLError as exc:
        sys.exit(f"plan failed: {exc}")


def print_plan(plan: dict, system: str | None) -> None:
    state = plan.get("current_state", {})
    living = state.get("living_docs_in_system") or []
    print(f"Living docs in system={system or '(none declared)'}:")
    for d in living:
        print(f"  - {d['component_key']:<34} ({d['age_days']}d)  {str(d['title'])[:44]!r}")
    if not living:
        print("  (none)")
    similar = state.get("similar_living_docs") or []
    if similar:
        print("\nSimilar living docs (suggestion only — similarity cannot tell an update "
              "from a note):")
        for d in similar:
            print(f"  - {d['similarity']:.3f}  {d['component_key']}")
    ws = plan.get("would_supersede")
    print(f"\nWould supersede: {ws['id']} ({ws['component_key']})" if ws
          else "\nWould supersede: nothing (this would be a NEW row)")
    tr = plan.get("tags")
    if tr is not None:
        print(f"\nTags (vocabulary: {tr.get('vocabulary_source')}):")
        print(f"  canonical: {', '.join(tr.get('canonical') or []) or '(none)'}")
        print(f"  UNKNOWN:   {', '.join(tr.get('unknown') or []) or '(none)'}")


def close_matches(plan: dict) -> tuple[list[dict], bool]:
    """(candidates whose decline costs a written reason, whether the server declared the bar).

    The threshold is read FROM the plan rather than copied here, so this script never carries a
    second, drifting copy of a tuned constant. If the server is too old to send one we CANNOT
    evaluate the rule — and a gate that cannot evaluate its own rule must fail CLOSED, not wave
    the write through. (It failed open once, against a server that predated the field, and a
    0.777 near-duplicate went straight into the vault unchallenged.) With no bar declared, every
    suggested doc counts as close; they are already above the server's 0.50 suggestion floor, so
    the set stays bounded.
    """
    similar = (plan.get("current_state") or {}).get("similar_living_docs") or []
    threshold = plan.get("decline_reason_threshold")
    if threshold is None:
        return similar, False
    return [d for d in similar if (d.get("similarity") or 0) >= threshold], True


def unknown_tags(plan: dict, requested: list[str]) -> tuple[list[str], bool]:
    """(tags ingest would park instead of write, whether the server actually said so).

    Namespaced tags (shape:*, component:*) are never vocabulary and are never unknown. For
    the rest, the plan's `tags` block is the authority. A server too old to send it cannot be
    evaluated here, and a gate that cannot evaluate its rule fails CLOSED: every descriptive
    tag is treated as unverified so the caller has to look, same rule as close_matches().
    """
    descriptive = [t for t in requested if ":" not in t]
    report = plan.get("tags")
    if report is None:
        return descriptive, False
    return list(report.get("unknown") or []), True


# --- Checks that are part of the ingest, not steps after it (home-lab docs/checks-ledger.md) ---
# Each of these was a documented rule that got skipped: an agreed check that someone has to
# remember is a doc with extra steps. Here they run on every ingest, and a failure is an exit code.

def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def fetch_notes(base: str, token: str, ids: list[str]) -> list[dict]:
    req = urllib.request.Request(
        base.rstrip("/") + "/api/fetch",
        data=json.dumps({"ids": ids}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode()).get("notes") or []


def check_source_is_merged(path: str | None) -> tuple[bool, str]:
    """Living docs come from merged main. (ok, message). Not a file, or not in a git repo = ok:
    there is nothing to be stale against. In a repo, the file must be byte-identical to
    origin/main's copy after a fresh fetch. Fails CLOSED if git cannot answer.
    Ledger: ingest-from-merged-main (2026-12-04 a re-ingest ran from a main without the fix)."""
    if not path:
        return True, "source is stdin - merged-main check not applicable"
    f = Path(path).resolve()

    def git(*a: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(f.parent), *a], capture_output=True, text=True)

    top = git("rev-parse", "--show-toplevel")
    if top.returncode != 0:
        return True, f"{f.name} is not in a git repo - merged-main check not applicable"
    root = Path(top.stdout.strip())
    rel = f.relative_to(root).as_posix()
    if git("fetch", "-q", "origin", "main").returncode != 0:
        return False, f"cannot fetch origin/main in {root} to confirm {rel} is merged"
    shown = subprocess.run(["git", "-C", str(root), "show", f"origin/main:{rel}"],
                           capture_output=True)
    if shown.returncode != 0:
        return False, f"{rel} does not exist on origin/main - merge its PR first"
    if shown.stdout != f.read_bytes():
        return False, (f"{rel} differs from origin/main - ingest from merged main (check "
                       f"`gh pr view N --json state` says MERGED, then pull)")
    return True, f"{rel} matches origin/main"


def check_component_not_elsewhere(plan: dict, component: str, system: str | None) -> str | None:
    """None = ok. A --component ingest that would supersede nothing, while the same component
    is current under ANOTHER system, would create a second current row instead of updating.
    Ledger: one-row-per-component (wrong --system on the first qnap-gotchas attempt, 2026-12-03)."""
    if plan.get("would_supersede"):
        return None
    comp = component.removeprefix("component:")
    for d in (plan.get("current_state") or {}).get("similar_living_docs") or []:
        if d.get("component_key") == comp:
            return (f"component:{comp} is already current under system={d.get('system')!r} "
                    f"(row {str(d.get('id'))[:8]}), not {system!r}. This would create a SECOND "
                    f"current row. Re-run with --system {d.get('system')}.")
    return None


def current_component_rows(base: str, token: str, body: str, system: str | None,
                           component: str) -> list[str]:
    """Ids of the current living docs for (system, component), via the read-only plan."""
    comp = component.removeprefix("component:")
    plan = fetch_plan(base, token, body, system, comp, [])
    return [d["id"] for d in (plan.get("current_state") or {}).get("living_docs_in_system") or []
            if d.get("component_key") == comp]


def verify_written(base: str, token: str, body: str, system: str | None, component: str,
                   superseded_id: str | None) -> tuple[str | None, list[str]]:
    """(new row id, problems). [] = ok. After the write there must be exactly ONE current row for
    the component, carrying the exact text sent, and a superseded predecessor must no longer be
    current. 'accepted' has meant 'nothing written' (2026-09-05). Ledger: ingest-row-verified.

    The ingest response does not carry the row id (ingest_id is a content hash; the row's
    document id is assigned by the database), so the row is found through its component. An
    append-only note has no component and cannot be found this way - see the ledger gap."""
    want = _norm(body)
    rows: list[str] = []
    for _ in range(6):                             # allow ~30s for the write to become visible
        rows = current_component_rows(base, token, body, system, component)
        if len(rows) == 1 and rows[0] != superseded_id:
            break
        time.sleep(5)
    if not rows:
        return None, [f"no current row for component:{component} 30s after 'accepted' - "
                      f"nothing was written"]
    if len(rows) > 1:
        return None, [f"{len(rows)} current rows for component:{component} - expected exactly 1"]
    new_id, problems = rows[0], []
    notes = sorted(fetch_notes(base, token, [new_id]), key=lambda n: n.get("chunk_index") or 0)
    if not notes:
        return new_id, [f"row {new_id} is listed as current but fetch returned nothing"]
    if _norm("\n\n".join(n.get("text") or "" for n in notes)) != want:
        problems.append(f"current row {new_id[:8]} does not carry the text that was sent - "
                        f"the write did not replace it")
    if superseded_id and superseded_id != new_id:
        old = fetch_notes(base, token, [superseded_id])
        if any(n.get("status") == "current" for n in old):
            problems.append(f"predecessor {superseded_id[:8]} is still current - two current rows")
    return new_id, problems


def stamp_brain_commit() -> str | None:
    """Record this write for session_guard. None = stamped, else why not.

    $OB_LAST_BRAIN_COMMIT overrides the path (test hook). A failed stamp does not fail the
    ingest: the write happened, and an unstamped file only makes session_guard keep nagging.
    """
    p = Path(os.environ.get("OB_LAST_BRAIN_COMMIT")
             or Path.home() / ".claude" / "last_brain_commit.txt")
    try:
        p.write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n")
    except OSError as exc:
        return f"could not stamp {p}: {exc}"
    return None


def run_chunk_integrity() -> str | None:
    """None = ok. Runs open-brain's chunk_integrity_check.py with the venv that has psycopg.
    Fails CLOSED if the venv or script is missing. Ledger: chunk-integrity-after-ingest
    (documented in docs/gotchas/README.md, skipped on four ingests 2026-12-05)."""
    root = Path(__file__).resolve().parent.parent
    py, script = root / ".venv" / "bin" / "python3", root / "scripts" / "chunk_integrity_check.py"
    if not py.exists() or not script.exists():
        return f"cannot run the chunk integrity check: {py} or {script} missing"
    r = subprocess.run([str(py), str(script)], capture_output=True, text=True, cwd=root)
    last = (r.stdout.strip().splitlines() or [""])[-1]
    if r.returncode != 0:
        return (f"chunk integrity check FAILED (exit {r.returncode}): {last}\n"
                f"   fix: .venv/bin/python3 scripts/backfill_orphan_chunks.py --execute")
    return None


def main() -> None:
    p = argparse.ArgumentParser(description="Direct OpenBrain ingest (bypasses the MCP-edge WAF).")
    p.add_argument("--file", help="file containing the note body; default: stdin")
    p.add_argument("--source-type", default="text", choices=["text", "url"])
    p.add_argument("--subject", default="session-context")
    p.add_argument("--topic", default="session-wrap")
    p.add_argument("--domain", help="Network|K8s|Security|Study|OpenBrain|Personal")
    p.add_argument("--environment", help="Production|Lab|Study|Archive")
    p.add_argument("--system", help="namespace (SpectreNet|PMX-01|OpenBrain|Annie|...); "
                                    "REQUIRED with --component (the supersession pivot)")
    p.add_argument("--tags", help="comma-separated tags")
    p.add_argument("--component",
                   help="ADR-008 living-doc identity: adds tag component:<val> so a re-ingest "
                        "replaces the prior current row for this (system, component) in place")
    p.add_argument("--no-supersede", dest="supersede", action="store_false",
                   help="disable living-doc auto-supersede (append even if a current row exists)")
    p.set_defaults(supersede=True)
    p.add_argument("--valid-from", dest="valid_from",
                   help="ADR-018 P5 fact-onset (valid-time), ISO-8601 e.g. 2026-07-15 — set it "
                        "when the fact predates ingest; default is now(). Also becomes the "
                        "retired predecessor's fact-offset (contiguous lifespans).")
    p.add_argument("--plan", action="store_true",
                   help="PREVIEW only: show the living docs already in scope and what a commit "
                        "would supersede, then exit. Writes nothing. Run before any living-doc "
                        "ingest — it is the only way to see what exists before deciding whether "
                        "this is an update.")
    p.add_argument("--ack-not-updating", dest="ack_not_updating", action="store_true",
                   help="declare that this is an append-only note and NOT an update to any of "
                        "the living docs the plan surfaced. Acknowledges every candidate by "
                        "name. Required on a --component-less ingest when living docs are in "
                        "scope — the answer is never assumed on your behalf.")
    p.add_argument("--decline-reason", dest="decline_reason",
                   help="why this is a new record rather than an update. Required with "
                        "--ack-not-updating when a candidate scores at or above the plan's "
                        "decline_reason_threshold.")
    p.add_argument("--allow-unknown-tags", dest="allow_unknown_tags", action="store_true",
                   help="proceed even if some --tags are not in the vocabulary; they are "
                        "queued for review and NOT written to the row (ADR-012). Default is "
                        "to stop so they can be approved/remapped/dropped first.")
    p.add_argument("--no-plan", dest="do_plan", action="store_false",
                   help="ESCAPE HATCH: skip the automatic plan round-trip. Only for when "
                        "/api/plan_ingest is unreachable and a wrap still has to land. This "
                        "sends no plan_token, so it will be REJECTED once "
                        "OPENBRAIN_REQUIRE_INGEST_PLAN is on.")
    p.set_defaults(do_plan=True)
    p.add_argument("--unmerged-ok", dest="unmerged_ok", metavar="REASON",
                   help="living-doc ingest from a file that is NOT identical to origin/main. "
                        "Requires a reason, which is printed. The default refuses: living docs "
                        "are ingested from merged main.")
    p.add_argument("--endpoint", default="/api/ingest")
    p.add_argument("--base", default=DEFAULT_BASE)
    p.add_argument("--token", help="override; else $OPENBRAIN_TOOL_ACCESS_TOKEN or .env.local")
    args = p.parse_args()

    body = Path(args.file).read_text() if args.file else sys.stdin.read()
    if not body.strip():
        sys.exit("error: empty source body")

    token = load_token(args.token)
    if not token:
        sys.exit("error: no token — set OPENBRAIN_TOOL_ACCESS_TOKEN or add it to .env.local")

    payload = {
        "source_type": args.source_type,
        "source": body,
        "subject": args.subject,
        "topic": args.topic,
    }
    if args.domain:
        payload["domain"] = args.domain
    if args.environment:
        payload["environment"] = args.environment
    if args.system:
        payload["system"] = args.system
    tags = [t.strip() for t in (args.tags or "").split(",") if t.strip()]
    if args.component:
        comp = args.component.strip()
        comp_tag = comp if comp.startswith("component:") else f"component:{comp}"
        if comp_tag not in tags:
            tags.append(comp_tag)
    if tags:
        payload["tags"] = tags
    if not args.supersede:
        payload["auto_supersede"] = False
    if args.valid_from:
        payload["valid_from"] = args.valid_from

    # Plan first, always. The plan is read-only, so this costs one round-trip and buys the
    # token that proves this exact content was planned. --plan stops here; otherwise the token
    # rides along on the ingest.
    plan = None
    if args.do_plan:
        plan = fetch_plan(args.base, token, body, args.system, args.component, tags)

    # Pre-write checks for living docs. Shown in --plan; they STOP a real ingest (exit 2).
    pre_problems: list[str] = []
    if args.component:
        ok, msg = check_source_is_merged(args.file)
        if not ok:
            if args.unmerged_ok:
                print(f"!! source not merged ({msg}) - proceeding: --unmerged-ok "
                      f"{args.unmerged_ok!r}")
            else:
                pre_problems.append(msg)
        if plan is not None:
            dup = check_component_not_elsewhere(plan, args.component, args.system)
            if dup:
                pre_problems.append(dup)

    if args.plan:
        if plan is None:
            sys.exit("error: --plan and --no-plan are contradictory")
        print("PLAN — nothing written.\n")
        print_plan(plan, args.system)
        print(f"\n{plan.get('decision_required', '')}")
        for prob in pre_problems:
            print(f"\n!! a real ingest would STOP: {prob}")
        print(f"\nplan_token (valid {plan.get('expires_in')}s):\n{plan.get('plan_token')}")
        return

    if pre_problems:
        print("STOPPED — pre-write check failed. Nothing written.\n")
        for prob in pre_problems:
            print(f"  - {prob}")
        sys.exit(2)

    if plan is not None:
        payload["plan_token"] = plan["plan_token"]

        # Tags first: a parked tag is a silent partial write, and re-ingesting to attach it
        # later means a duplicate row (there is no content-hash dedupe on knowledge).
        unknown, server_said = unknown_tags(plan, tags)
        if unknown and not args.allow_unknown_tags:
            if server_said:
                print("STOPPED — these tags are not in the vocabulary and would be parked for "
                      "review instead of written. Nothing written.\n")
            else:
                print("STOPPED — this server did not report tag status, so none of the "
                      "descriptive tags can be verified here. Nothing written.\n")
            for t in unknown:
                print(f"  - {t}")
            print("\nDecide each one, then re-run:")
            print("  .venv/bin/python scripts/tag_review.py --list              # reuse an "
                  "existing tag")
            print("  .venv/bin/python scripts/tag_review.py --approve <TAG> --yes")
            print("  (or drop it from --tags; --allow-unknown-tags queues them and writes "
                  "the row without them)")
            sys.exit(2)

        # The decision the gate exists to force. --component IS the decision ("update that one"),
        # so it needs nothing further. Without one, every candidate the plan surfaced has to be
        # declined BY NAME. Auto-filling that list from the plan's own output would make this
        # script rubber-stamp its own plan, which is the exact failure the airlock is for.
        candidates = plan.get("candidates") or []
        if not args.component and candidates:
            if not args.ack_not_updating:
                print("STOPPED — living docs are in scope and no decision was declared. "
                      "Nothing written.\n")
                print_plan(plan, args.system)
                print("\nRe-run with ONE of:")
                print("  --component <name>        update that living doc in place "
                      "(--system is required with it)")
                print("  --ack-not-updating        write an append-only note, declining all "
                      f"{len(candidates)} candidate(s) above")
                sys.exit(2)

            payload["acknowledged_not_updating"] = candidates
            close, threshold_known = close_matches(plan)
            reason = (args.decline_reason or "").strip()
            if close and not reason:
                print("STOPPED — declining a close match costs a written reason. "
                      "Nothing written.\n")
                print_plan(plan, args.system)
                top = close[0]
                if threshold_known:
                    print(f"\n{top['component_key']} scores {top['similarity']:.3f}, at or above "
                          f"the threshold of {plan['decline_reason_threshold']}.")
                else:
                    print(f"\nThis server did not declare decline_reason_threshold, so the bar "
                          f"cannot be checked here and every suggested doc is treated as close. "
                          f"Closest: {top['component_key']} at {top['similarity']:.3f}.")
                print("Re-run with --decline-reason \"<why this is a new record, not an "
                      "update to it>\"")
                sys.exit(2)
            if reason:
                payload["decline_reason"] = reason

    req = urllib.request.Request(
        args.base.rstrip("/") + args.endpoint,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode()
            print(raw)
            # The JSON above echoes the whole document back, so a one-line note buried in
            # `details` is not something anyone reads. Tags queued for review are exactly
            # the thing that gets missed - the write succeeds, the note looks tagged, and
            # the tags are actually parked in an approval queue nobody is working. Say it
            # again, on its own, after the wall of JSON.
            try:
                queued = [d for d in (json.loads(raw).get("details") or [])
                          if "queued for review" in str(d)]
            except Exception:
                queued = []
            for line in queued:
                print(f"\n!! {line}")
    except urllib.error.HTTPError as e:
        err = e.read().decode(errors="replace")[:500]
        if "Cloudflare" in err or "you have been blocked" in err:
            sys.exit(f"error: HTTP {e.code} — WAF block (unexpected on the direct path)\n{err}")
        sys.exit(f"error: HTTP {e.code}\n{err}")
    except urllib.error.URLError as e:
        sys.exit(f"error: {e}")

    # Post-write checks. The write has happened; these decide whether it can be called done.
    # Exit 3 = written but NOT verified - look before trusting it.
    try:
        resp = json.loads(raw)
    except ValueError:
        resp = {}
    post: list[str] = []
    notes_out: list[str] = []
    superseded = (plan or {}).get("would_supersede") or {}
    if resp.get("status") == "accepted":
        stamp_err = stamp_brain_commit()
        notes_out.append(stamp_err or "last_brain_commit stamped")
    if resp.get("status") != "accepted":
        post.append(f"response status={resp.get('status')!r} - not accepted")
    elif args.component:
        try:
            new_id, probs = verify_written(args.base, token, body, args.system, args.component,
                                           superseded.get("id"))
            post += probs
            if new_id and not probs:
                notes_out.append(f"row {new_id[:8]} is the one current component:"
                                 f"{args.component.removeprefix('component:')} row, exact text"
                                 + (f"; predecessor {superseded['id'][:8]} retired"
                                    if superseded.get("id") else ""))
        except (urllib.error.URLError, ValueError, SystemExit) as e:
            post.append(f"could not read the row back to verify it: {e}")
    else:
        notes_out.append("row NOT verified: append-only notes have no component and the response "
                         "carries no row id (known gap, checks-ledger ingest-row-verified)")
    chunk = run_chunk_integrity()
    if chunk:
        post.append(chunk)
    else:
        notes_out.append("chunk integrity OK")
    print("\n" + "-" * 60)
    if post:
        print("INGEST NOT VERIFIED — written, but these checks failed:")
        for prob in post:
            print(f"  - {prob}")
        sys.exit(3)
    head = "VERIFIED: " if args.component else "ACCEPTED, PARTLY VERIFIED: "
    print(head + "; ".join(notes_out))


if __name__ == "__main__":
    main()
