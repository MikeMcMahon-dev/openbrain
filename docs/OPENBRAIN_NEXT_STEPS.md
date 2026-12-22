# OpenBrain Next Steps

This document tracks planned improvements for the OpenBrain system.

---

## Follow-ups from the ranking switch (2026-12-22)

- [ ] **Recency should key on `valid_from`, not ingest time.** A fact ingested late (with `--valid-from`
  in the past) currently looks fresh to the recency net. Measure how many current rows have
  `valid_from` well before `created_at` before changing anything.
- [ ] **Ad-hoc retrieval scripts default to the unchunked `knowledge` table.** Prod reads
  `knowledge_chunked`, so a probe without `OPENBRAIN_KNOWLEDGE_TABLE=knowledge_chunked` tests the wrong
  data and looks plausible doing it (it happened during the vote calibration). Make the default match
  prod, or refuse to run when it's unset.
- [ ] **(home-lab) `repo_guard.py` false positive on `gh api`.** It flagged a read-only `gh api` call.
  Lives in `claude-session-controls/hooks/`; noted here so it isn't lost.

## Tutoring-integrity trip-wire + Custom GPT retirement — follow-ups (2026-11-01)

Shipped: #142 (token-owner binding), #143 (trip-wire, fail-closed crons/report, migration 015),
#144 (env-backup gitignore). Probe lane `zz-integrity-probe` live (reports to Mike only). Design,
decisions and rules are private (`home-lab/openbrain-private/`).

- **Custom GPTs retire 2026-12-11.** Actions do not migrate to plugins; plugins use MCP + OAuth
  only. Every family GPT, including the student tutor, stops working that day unless replaced.
  Plan for the student (Mike, 2026-11-01): leave the Custom GPT in place until retirement; trial
  a plugin later (no time invested yet); a dedicated tutor-product is the likely long-term path.
  Free-tier ChatGPT did connect to `/mcp/messages` on 2026-09-13, so the plugin route is not ruled
  out by plan tier. Unverified: whether teen accounts may add custom connectors.
- **If a plugin is pursued: expose `integrity_event` on the hosted MCP surface.** Not there today
  (only the Action route). Owner from the OAuth token; same guards as `api/integrity_event.py`.
  Without it a plugin cannot self-report, which is the only path that sees no-tool-call turns.
- **Attempt signal** (proposed, not built): `query_log.had_student_attempt` (bool, migration
  016) + instruction to pass `student_attempt`; numbered-item sessions WITH attempts stop flagging.
  Fixes the main false-alarm source (honest item-by-item work, homework or practice alike).
- **Instruction overflow** (proposed): move tool-call mechanics to Action/tool descriptions and
  post-call presentation to the server `tutor_prompt`; Core Rule, assignment detection, when-to-log,
  safety and tone stay native (they govern turns with no tool call). Moot if plugins lift the limit.
- **Decommission at retirement, if the tutor GPT is not replaced:** drop the student from
  `INTEGRITY_RULES.monitored_owners` (events self-purge in 30 days); decide whether the nightly
  report for that owner continues (heartbeat emails would otherwise arrive daily forever).
- **Smoke harness gap:** the local comparison on 2026-11-01 grepped only `FAIL`-prefixed lines and
  missed `expected N, got M` failures. Make `smoke_checks.py` print one uniform failure prefix.
- **Live-smoke side effect, historical:** before #143 the unauthenticated cron smoke case ran the
  real nightly report on every live/preview smoke run (REPORT_CONFIGS set in both). Fixed; a
  Resend history check would confirm how many extra report emails went out.

---

## ChatGPT MCP connector — follow-ups (2026-09-13)

Shipped in #132/#133: OAuth login + dynamic registration + signed tokens; ChatGPT (free tier
included) connects at `/mcp/messages`. Left deliberately undone:

- **Connector icon** — nothing advertised; cosmetic.
- **Citation shape** — ChatGPT wants `search` results to carry `title` + `url` and `fetch` to take
  a single `id` and return `{id, title, text, url, metadata}`; ours are `{id, document_id,
  heading, snippet}` / `fetch(ids[])` in a text envelope. Tools work; citation chips do not
  render. Mike: hold until he has seen it in use.
- **Dedicated smoke owner** — `OPENBRAIN_OAUTH_SMOKE_USER` / `_PASSPHRASE` as GitHub secrets plus
  a matching hash in the preview's `OPENBRAIN_OAUTH_PASSPHRASES`, so `smoke_checks.py` runs the
  full sign-in → token → `tools/list` path instead of reporting `skipped`. Never a real owner.
- **`scripts/rotate_tokens.py` defect** — `get_env_var_id` takes the FIRST Vercel entry with the
  key and `update_vercel_env` forces `target: [production, preview, development]`. With per-
  environment entries that produces the duplicate/"Needs Attention" state seen 2026-09-13 and
  will do so again on the Jan 1 rotation. Handle every entry for the key; preserve each one's
  `target`.
- **Refresh tokens** — none issued; family re-signs in every 90 days. Fine for now.
- **`docs/CLAUDE.md` mentions `api/tutor.py` / SOCrATIC_RULES** — not on main. Either the file
  went missing or the doc is aspirational; find out before anyone builds Annie's tutor on it.

---

## Temporal / supersession redesign — ADR-018a (current)

**Full plan + P3 detail:** `docs/HANDOFF-P3-transition-records-2026-08-01.md`. P1 (recency net)
and P2 (metadata ownership) are **done + applied** — `knowledge_chunked` is content-only, all
metadata joins from the parent, `component_key` has a writer, `auto_supersede` keys on the column,
006 CHECK validated.

- [ ] **P3 — transition records (next).** `supersession_events` append-only table; `knowledge.status`
  as a trigger-maintained projection replacing the in-place `auto_supersede` UPDATE; `DEFERRABLE
  INITIALLY DEFERRED` guard at COMMIT; nightly reconciliation (recovery = replay, not restore);
  backfill the **5** `supersedes_id` chains as `reason_code='migration'`. Needs an ephemeral test
  schema for Suites A/B. (`environment='Archive'` reconciliation: RESOLVED — it's a sensitivity
  bucket, not retirement; P3 does nothing with it.)
- [ ] **P1.5 durable first-pass (parallel, AMBER).** *Partially done — counts restated 2026-08-22.*
  `durable` now has **8 members** (K8s 3, Network 3, Security 2), not 0. Still exposed to decay in the
  allowlisted domains: **57** plain rows (Network 36, K8s 18, Security 3) with neither `durable` nor a
  `component_key`. Mike marks the foundational set; Claude produces the candidate list (reason per row).
  **Open Q RESOLVED:** `component_key` does *not* need to imply `durable` — `_is_component_row()` is
  already its own exemption clause in `knowledge_retrieval.py:461`, so keyed rows never decay regardless
  of tags.

---

## Recency net — extend to `Personal` (2026-08-22)

`_RECENCY_DOMAINS = {"Network", "K8s", "Security"}` (`knowledge_retrieval.py:90`) is an allowlist, so
`Personal` never decays. That is correct for identity/family docs and wrong for the career pipeline
sharing the domain with them: a recruiter note from March still ranks as if written today. Surfaced
while diagnosing the FlightSim split-retrieval issue (PR #102/#103).

`Personal` current rows = 48 (2 component-keyed, 0 durable, 46 plain). The 46 are **three** populations,
not two:

| cluster | tags | ~rows | wanted |
|---|---|---|---|
| Identity / family | `Mike`, `Mental-health`, `Family` | 12 | never decay |
| Career pipeline | `Career`, `Interview` | 12 | decay fast |
| Health log | `Health`, `Nutrition`, `FoodLog` | 12 | dated records — decay likely desirable |

Ages: 7 rows <30d, 26 at 90–150d, 13 >150d — most of the corpus sits where a 90-day halflife bites,
so this has real teeth in both directions.

- [x] **P0 — baseline. DONE 2026-08-22 (`scripts/recency_baseline.py`).** Two findings, and together
  they argue **against** proceeding to P3 as scoped.

  **(a) Family-GPT risk is CLOSED.** `Personal` is 100% `created_by=mike.mcmahon67`. Annie owns only
  `Study` (65 rows), Beth 2. Owner scoping is a per-row `created_by` predicate independent of domain
  (`knowledge_retrieval.py:182`), so no allowlist change can reach the family tutor paths. The
  Annie/family content inside `Personal` is Mike's own: 5 identity/context rows (154d) + 5
  mental-health session rows (110–111d). None of Annie's school content is there.

  **(b) The intervention is aimed backwards.** Measured projected decay at halflife=90:

  | cluster | n | age min/median/max | projected factor |
  |---|---|---|---|
  | Career / Interview | 12 | 4 / **23** / 154d | **x0.84–0.97** — barely demoted |
  | Health / Nutrition / FoodLog | 12 | 130 / 131 / 132d | x0.37 — uniform, so internal order unchanged |
  | Mike / Family / Mental-health | 23 | 110 / **154** / 154d | **x0.31** — crushed |

  The career corpus *self-refreshes* (median 23 days), so recency barely touches the population it
  was meant to demote — only 1 of 12 rows is old enough to sink. Meanwhile every identity doc takes
  x0.31: "who is Annie and where does she go to school" drops its top hit 0.032266 → 0.009871. The
  health log is uniformly ~131d, so decay reorders nothing within it and merely sinks the cluster.

  **Conclusion: the career-pipeline problem is a LIFECYCLE problem, not a recency problem.** A filled
  or dead req should stop being `status='current'` — decay is a blunt proxy for "no longer live" and a
  poor one here precisely because the notes are recent. This also vindicates the original allowlist:
  it was scoped to "the domains where the stale-ranking bug was actually measured," and P0 has now
  measured `Personal` and not found that bug.

- [ ] **REVISED next step — retire closed career threads, don't decay them.** Give the pipeline notes a
  lifecycle: supersede or demote a req once it's filled/withdrawn/declined. Needs a status convention
  for "closed" (`historical` via an expiry event is the existing mechanism). Far better targeted than
  a domain-wide decay, and it leaves identity docs untouched with no tagging pass required.
- [ ] ~~P3 — enable for `Personal`~~ **NOT RECOMMENDED on current evidence.** Revisit only if the career
  corpus stops refreshing (median age climbs past ~90d) or P1 lands first.
- [x] **P1 — `durable` tagging pass. APPLIED 2026-08-22 (18 rows, `sql_trial` PASSED `UPDATE 18`).**
  Mental-health series (8) + clean identity/family (10). `durable` now has 26 members vault-wide
  (Personal 18, K8s 3, Network 3, Security 2). Mike's requirement: the mental-health set survives
  indefinitely — these rows are now exempt from any future recency tuning by tag, not by the accident
  that `Personal` is off the allowlist.

  **Deliberately NOT tagged — `durable` must mean "permanently TRUE", not "permanently kept":**
  - `7d401b92`, `87984bda`, `90112142` (Annie context), `be162393` — carry stale facts (`Las Vegas`;
    `be162393` also has Technitium + "5-node cluster"). Pinning them would make wrong data permanent.
    **These need content correction first, then tagging.**
  - `725e287e` — titled "Test save: …", a probable test artifact in the mental-health cluster.
    Needs Mike's call: keep, or retire as junk.
  - Duplication noted for later: ~5 rows all cover Betrayal Wound *Session 1*
    (`74fd0bd0`, `8d4a5ee3`, `da792a30`, `866e1fd2`, `14bbe0f7`). Not touched — consolidating
    someone's therapy record is not an agent's call.

- [x] **Health/food cleanup. APPLIED 2026-08-22 — 10 rows + 12 chunks deleted** (`sql_trial` PASSED
  `DELETE 12`; guard confirmed 0 events / 0 parents / 0 contradiction refs before executing; 0 orphan
  chunks after). A three-day burst from 2026-04-12..14, dead 130d, superseded by CarbManager as the
  system of record. Not a decay problem — these should never have been durable knowledge.

  **HELD, needs Mike's call (not deleted):**
  - `82b2416c` / `fcfdf235` — "Weight Loss Project Log — April 12" (+Updated). Contain behavioural
    strategy ("kitchen closed after dinner", "cravings are habit loops, not hunger"), not just intake
    numbers. Different in kind from the food logs; irreversible, so held.
  - `58ac3885` — *"User directive: Maintain a running daily food log."* A standing instruction that is
    now false. **Actively hazardous** — an agent reading this may resume food logging. Retire or
    correct it; do not just leave it.
  - `FOOD_LOG_FORMAT_SPEC.md` + `FOOD_LOG_IMPLEMENTATION_GUIDE.md` describe a feature that was never
    built — only the tag vocabulary landed (`canonical_tags.py`, `taxonomy_map.py`). Same dormant
    shape as the wiki. Give it a decomm date or drop the specs; unimplemented specs get mistaken for
    working features.
- [ ] **P2 — make the allowlist env-driven (cheap, do regardless).** `_RECENCY_DOMAINS` is hardcoded
  while halflife/floor are already `_env_float`. `OPENBRAIN_RECENCY_DOMAINS` makes any future change
  toggleable without a deploy, matching how the original net shipped behaviour-neutral.
- [ ] **P4 — `Study` / `OpenBrain`: decided.** **Neither joins.** `Study` is 494 rows at 151d average —
  Annie's curriculum; study notes do not become false with age, and that population is exactly what the
  allowlist was scoped to protect. `OpenBrain` is 127 plain rows of design history where age is not
  staleness either.

**Residual risks:** (1) Health logs may want `as_of` rather than decay — decide, don't default; P0 shows
decay reorders nothing within them anyway. (2) If P1 is skipped and a later change adds `Personal` to the
allowlist, identity docs take x0.31 immediately — P1 is the guardrail that makes any future tuning safe.

**Re-run the measurement:**
```bash
python scripts/recency_baseline.py --json baseline-pre.json     # capture
python scripts/recency_baseline.py --compare pre.json post.json # diff top-1 per query
```
Keep `QUERY_SET` stable — changing it invalidates comparison against an earlier capture.
- [ ] **Lint pass 2.** ~98 `E501` wraps + 4 minor (2 unused vars, 1 import placement, 1 semicolon).
  Pass 1 (#88) fixed a real bug (missing `BeautifulSoup` import) + 50 autofixes.
- [ ] **Process controls now MANDATORY:** `scripts/sql_trial.py` (rolled-back trial before any prod
  SQL — Mike rejects un-trialed SQL) + `scripts/preflight_migration.py`. See ADR-018a items 10d/10e.
- [ ] **Minor artifact:** 2 `component:adr-018` rows have the tag but null `component_key` (I cleared
  the column for the CHECK; left the tag). Harmless; strip the tag if ever tidying.

---

## Two-stage retrieval — Phase 3 rollout (2026-07-30, ADR-016)

Phases 0–2 shipped (de-dup, `/search` skim + `/fetch` endpoints, MCP `search`/`fetch`
tools). Per-query token cost measured down ~79% (12.7k → 2.6k for skim+fetch). Remaining:

- [ ] **Phase 3 — Custom GPT rollout (Mike).** Add `openbrain_search` + `openbrain_fetch`
  to `docs/CUSTOM_GPT_ACTION_SPEC.yaml`, re-import the Action schema into the 3 Custom
  GPTs, and update their instructions to skim-then-fetch. No API for GPT config — manual.
  (Claude I can produce the exact schema + instruction text on request.)
- [ ] **Phase 4 — measure end-to-end** token savings across real GPT/MCP traffic; retire
  the full-dump `query` path if it goes unused (keep as backstop otherwise).
- [ ] **Chunking** stays deferred (ADR-016): skim→fetch means full-text tokens are paid
  only for the chosen note, so chunking's case narrows to multi-topic precision — revisit
  only if the ADR-014 instrument flags a real precision miss.

---

## Migration / schema follow-ups (2026-09-23)

Surfaced while adding Data API grant checks ahead of Supabase's 2026-10-30 change (PR #135).

- **The migration set cannot rebuild this schema.** 10 tables are created by numbered migrations;
  **16 are live.** Six exist in production with no migration at all: `error_log`, `query_log`,
  `thoughts`, `open_brain_users`, `open_brain_tenants`, `open_brain_tenant_memberships`. A fresh
  project or preview branch built from `001`–`013` comes up missing them. Decide whether to
  backfill migrations for the six or to accept that the numbered series is not the rebuild path and
  say so in the log.
- **`migration_status.py` grant checks are in place but only assert the CURRENT policy**
  (`service_role` everything, `anon`/`authenticated` nothing). If a Data API client is ever added,
  that inverted check becomes wrong and must be revisited deliberately rather than deleted in
  frustration.
- **No mechanical check that a new migration carries its grants.** `TEMPLATE.sql` documents it and
  `migration_status.py` catches the *result* after apply, but nothing fails a grant-less
  `CREATE TABLE` at authoring time. A lint over `supabase/migrations/*.sql` would close that.
- **`sql_trial.py` hardening left one gap.** It now refuses transaction control (it was creating
  real prod tables while printing `TRIAL PASSED`), but a migration file legitimately containing
  `BEGIN`/`COMMIT` must therefore be trialled with those lines stripped. A `--strip-transaction`
  flag would make the gate frictionless instead of requiring a `grep -v` pipeline that someone will
  eventually skip.

---

## Retrieval ranking — boost component:*-keyed current-state (2026-07-19)

> **Update (2026-07-30): the boost shipped in PR #66 / ADR-014** — env-gated
> (`OPENBRAIN_COMPONENT_BOOST`, default off), status-gated to `current` rows,
> swept weight **2.0**. See the "Retrieval Signal Instrument — follow-ups" section
> below for what's left (enable in prod, re-point post-ingest validation).

`component:*` auto-supersession shipped (PR#63): living-doc current-state notes now replace in place
instead of piling up as duplicate `current` rows. But retrieval (RRF hybrid) is recency- and
status-blind at *ranking*, so obsolete **event** notes (session wraps, completed-migration notes —
especially any with a "Current State" heading) can still out-rank the canonical `component:*`-keyed
doc. Stopgap today was manual curation (retiring obsolete event notes to `status='historical'`).

**Backlog:**
- Make current-state queries prefer the keyed canonical doc — a retrieval boost for rows carrying a
  `component:*` tag (or a mild recency tiebreak in the RRF fusion) so a keyed current-state row wins
  over an unkeyed event note of similar lexical match. Decide vs. staying on manual curation.
- A periodic "current-state audit" (list all `component:*`-keyed rows + flag stale ones) to make
  curation cheap.
- Consider a domain/owner down-weight so cross-domain noise (e.g. Study/Personal chunks) stops
  appearing in operational current-state results.

**New evidence (2026-09-23) — the problem is worse than "event notes out-rank living docs".**
Measured on a direct "pmx-01 crash root cause" query: the row holding the CORRECT resolution
(faulty PSU, 2026-07-07) scored **0.018** while the stale 2026-07-03 investigation it corrects
scored **0.020+** — and the stale one won. From the `signals` block, the resolution carried
`recency_decay_applied: 0.553` and the stale document `1.0`.

The resolution is *older in ingest time* than the document it supersedes, so decay punished the
right answer and left the wrong one at full weight. `status` does not enter the score at all.

Why this is a sharper problem than the original framing:
- It is not event-vs-living-doc. **A correction is systematically disadvantaged against the thing
  it corrects**, whenever the correction was written first — which is common, because you record a
  fix before someone later re-ingests a stale summary.
- The per-instance remedy (retire the stale row) is **reactive**: it only works once someone has
  noticed the wrong answer winning, and the whole failure mode is that nobody notices. That row sat
  `status=current` with three wrong claims in it for **81 days**.

Two questions for the architecture session:
- Should `superseded`/`historical` take a hard ranking penalty, or drop out of default retrieval
  entirely and be reachable only via an explicit as-of read? (`component_boost_applied: 2.0`
  already exists, so the scoring function is clearly not untouchable.)
- Should `recency_decay` key off **valid-time** (`valid_from`, ADR-018 fact-onset) rather than
  ingest time, so a correction about a July fact is not penalised for being written in July?

---

## OpenBrain 2.0 — Status (2026-05-13)

Design complete. Stage 1 (ADR + Domain Discovery) done. Awaiting human sign-off before Stage 2.

### Stage 1 — ADR + Domain Discovery ✅ Complete
- **Branch:** `docs/ob2-architecture-decisions`
- ADR-007: Unified knowledge table
- ADR-008: Temporal lifecycle + `component:*` canonical tag deduplication
- ADR-009: Wiki layer — explicit compilation only
- ADR-010: Write safety — INSERT-only agents, two-step supersession
- Domain discovery: `docs/migrations/001_domain_discovery.md`

**HUMAN ACTION REQUIRED before Stage 2:**
1. Review the YAML mapping block in `docs/migrations/001_domain_discovery.md`
2. Verify the `engineering/notes` (391 rows) and `project/documentation` (113 rows) mappings
3. Confirm Supabase dashboard backups are enabled (Settings → Backups)
4. Sign off → Stage 2 can proceed

### Stage 2 — Database Migration ✅ Complete (2026-05-14)
- `public.knowledge` and `public.wiki_pages` applied to production
- `scripts/test_migration.py`: 5/5 passing
- `scripts/migrate_thoughts.py --execute` run: 699 rows migrated, COUNT verified
- All rows at `status='historical'` — no auto-promotion
- Rollback: `DELETE FROM public.knowledge WHERE source LIKE 'migration:thoughts:%'`

### Stage 3 — API Updates 🔜 Pending Stage 2
- Branch: `feat/ob2-api-endpoints`
- New endpoints: `/api/ingest_state`, `/api/propose_supersession`, `/api/confirm_supersession`,
  `/api/query_state`, `/api/compile_wiki`, `/api/wiki/{page_name}`

### Stage 4 — Portfolio Documentation 🔜 Pending Stage 3
- Branch: `docs/ob2-portfolio-documentation`
- Blog post: `project-openbrain-2-architecture.mdx` on mikemcmahon.dev
- OB2 user guide for Claude session startup protocol

### Key schema finding (Stage 1)
`public.thoughts` does NOT have direct `subject`/`topic` columns. They live in `metadata` JSONB.
Migration script must use `metadata->>'subject'` and `metadata->>'topic'`, not direct columns.
The OB2 design spec SQL queries need this adaptation.

---

## Historical Checks (2026-05-01)

> These results describe the pre-remediation OAuth deployment. OAuth discovery and issuance were
> retired on 2026-09-12; current authentication uses provisioned bearer tokens.

- Deployment smoke: `https://openbrain-rouge.vercel.app`
  - Live smoke: **30/30** (includes 4 new OAuth flow cases)
  - Vault queries returning real content — `kubernetes` high, `Talos` high, `openbrain` medium
- DB state: 668+ rows, writes confirmed under `mike.mcmahon67`
- Claude Code MCP adapter: **live** — provisioned bearer token, all 4 tools available
- SSH commit signing configured for `claude` OS user, verified on GitHub
- Git:
  - Latest merged commit: `67dd916` (main)
  - PRs shipped: #34 guardrails, #35 MCP routing, #36 notifications, #37 OAuth,
    #38 query-params, #39 URL-decode, #40 lint+dev-install

---

## Session Notes — 2026-05-01

### What shipped (historical — 2026-05-01)
- **Token rotation** — `opbr_*` bearer tokens rotated, `docs/MCP_SETUP.md` scrubbed of real token
- **Pre-commit guardrails** (`scripts/pre-commit`) — blocks direct commits to main and `opbr_` token patterns; `make install-hooks` / `make dev-install` wire it
- **MCP HTTP endpoint** — `/mcp/messages` route added to `vercel.json`; `notifications/initialized` handling added to `mcp_http.py`
- **OAuth 2.0 server** (`api/oauth.py`) — retired 2026-09-12; former discovery/authorization/token routes now return HTTP 410
- **Two routing bugs fixed** — `queryStringParameters` vs `query` key mismatch in `handle_authorize`; `urllib.parse.unquote_plus` missing from `index.py` query string parser (caused `redirect_uri` to arrive URL-encoded → garbled Location header)
- **OAuth retirement smoke tests** — current checks cover discovery, authorization, token, and trailing-slash variants returning HTTP 410
- **SSH commit signing** for `claude` OS user — ed25519 key at `~/.ssh/id_ed25519_signing`, global git config set, signing key on CC-mcmahon-dev GitHub account
- **SUPABASE_DB_URL trailing quote** — found in Vercel Shared Variables; trailing `"` made database name `postgres"` → all DB reads failed silently for ~2-3 weeks

### Key lessons learned
- **Vercel Shared Variables** don't appear in project-level env var listings (API or dashboard project view); look in the Shared Variables section separately
- **`retrieve_thoughts` swallows all DB exceptions** — a broken DB URL returns HTTP 200 with `results: []`, indistinguishable from "no matching content"; the smoke suite cannot detect this
- **`index.py` is a local approximation** of the Vercel runtime; use `vercel dev` to catch runtime-specific bugs (query param encoding, `queryStringParameters` key name) before pushing
- **Trailing quote in env var** — pasting a shell-quoted value (`"postgresql://...6543/postgres"`) into Vercel stores the quotes as literal characters; always paste the raw URL

### Pending backlog items added
- `/health` endpoint DB connectivity check — `SELECT 1` with non-200 on failure
- Canary ingest→query smoke test — write known phrase, verify retrieval, catch silent DB failures

---

## Step 1 – Supabase as Primary Storage (Complete)

Primary storage now targets Supabase with pgvector:

- `thoughts` is the canonical source for Slack capture
- `openai/text-embedding-3-small` is the single embedding model for all canonical writes
- ChromaDB references are retired from runtime; Supabase is canonical.

---

## Step 2 – Retrieval and Tutor Baseline (Complete)

Keep existing retrieval capabilities while routing to Supabase source:

- retrieval API contracts are now exercised through Vercel serverless handlers in `api/`
- tutor endpoints (`/query`, `/generate_quiz`, `/generate_flashcards`) are live on both legacy and `/api` routes
- keyword + vector hybrid ranking remains active in current query path.

---

## Step 3 – Tenant & Ownership Groundwork (Complete)

Stand up schema-level tenancy before Vercel rollout:

- tenant and durable identity fields have been added for row ownership and isolation.
- shared/private/public intent fields and deterministic source IDs are in place for policy + re-import idempotence.
- tenancy tables and RLS scaffolding are in place and migration-applied.

Files:

- `20260315193000_supabase_primary_schema_and_tenancy.sql`
- `20260315195000_add_user_identity_tenancy_fields.sql`
- `20260315200000_enable_thoughts_rls.sql`

Planned follow-up:

- validate and enforce tenant-aware auth context mapping (`supabase_user_id`, `email`, or `slack_user_id`)
- add tenancy-aware query filters in API handlers (deployed)

---

## Step 4 – Slack Ingestion (Complete)

Slack message ingestion now works end-to-end in Supabase:

- `supabase/functions/ingest-thought/index.ts` receives events
- signature verification is enforced for Slack callbacks
- startup guards block slash commands and non-user message events
- `slack_username` is captured and persisted
- `slack_user_id` and tenant metadata are now written on ingest
- inserts to `thoughts` table are confirmed
- function returns confirmation back in the Slack thread

Current operational state:

- Project: `edljijurbmcupawnjpfx`
- Function endpoint:
  - `https://edljijurbmcupawnjpfx.supabase.co/functions/v1/ingest-thought`
- Migration artifacts added:
  - `20260314193123_add_slack_username.sql`
  - `20260315193000_supabase_primary_schema_and_tenancy.sql`
  - `20260315195000_add_user_identity_tenancy_fields.sql`
  - `20260315200000_enable_thoughts_rls.sql`

---

## Step 5 – MCP Layer (Complete)

All target endpoints live and auth-gated on Vercel:

- `POST /openbrain_query` + `/tools/openbrain_query`
- `POST /openbrain_generate_quiz` + `/tools/openbrain_generate_quiz`
- `POST /openbrain_generate_flashcards` + `/tools/openbrain_generate_flashcards`
- `POST /openbrain_ingest` + `/tools/openbrain_ingest`
- `POST /claude_query`, `/claude_generate_quiz`, `/claude_generate_flashcards`, `/claude_ingest` (Claude tool_use envelope)

Claude Code MCP server: `mcp_server/openbrain.py` — registered via `.mcp.json`, exposes all four tools natively in Claude Code sessions.

Detailed contracts: `docs/MCP_CONTRACT.md`, `docs/API_CONTRACT_EXAMPLES.md`

---

## Step 6 – Vercel App Implementation (Complete, hardening ongoing)

- web interface for thought capture, query, and generation is deployed at `https://openbrain-rouge.vercel.app/`
- app routes now support both legacy and `/api` endpoints
- tenancy context is resolved from request headers (`x-openbrain-owner`, `x-openbrain-tenant-id`) for user separation
- next work: secure auth binding and production-grade tenancy enforcement

---

## Step 7 – Vercel Rollout + Obsidian Backfill (Execution)

Before defaulting reads to Supabase:

- Re-import Obsidian markdown corpus into Supabase with deterministic `source_chunk_id`
- Verify row/document counts and coverage against baseline
- Run rollout smoke checks in `docs/VERCEL_SMOKE_CHECKS.md`
- Proceed to manual filesystem import test as your next operational validation
- Gate default source flip on parity results and rollback readiness

## Step 8 – Agent Communication Layer (Complete)

### What is done
- `api/_openbrain_api.py` — agent-agnostic core: query, search, ingest, hybrid retrieval, preflight, tutor packet generation.
- `api/chatgpt.py` — thin adapter for ChatGPT tool_use envelope (`tool_input` / `input` / `arguments`). Handles per-user token → owner resolution via `OPENBRAIN_TOKEN_OWNER_MAP`.
- `api/claude.py` — thin adapter for Claude native `tool_use` format (`input` key).
- All routes live on Vercel, auth-gated, smoke-tested.
- `OPENBRAIN_TOKEN_OWNER_MAP` — JSON env var mapping per-user bearer tokens to owner strings. Three family members each have an isolated token and data scope.
- Custom GPT OpenAPI spec: `docs/CUSTOM_GPT_ACTION_SPEC.yaml` (OpenAPI 3.1.0)
- Three family Custom GPTs configured: Mike, Beth (snapple01), Annie (anneliesepaige)
- Text ingest (`source_type=text`) live and working. Word-count guard: 413 returned if payload exceeds `OPENBRAIN_TEXT_INGEST_MAX_WORDS` (default 6000).
- MCP server for Claude Code: `mcp_server/openbrain.py`

### Design constraints preserved
- `api/chatgpt.py` and `api/claude.py` stay thin platform adapters — all logic in `_openbrain_api.py`.
- Owner/tenant resolved from request headers, not request body.
- `ingest_id` is deterministic (md5) for idempotent retries.

## Session Handoff (2026-03-21)

What was done this session:

- Transaction pooler (port 6543) confirmed working end-to-end.
- Identity bridge deployed: per-user token → owner mapping for Mike, Beth, Annie.
- Tokens rotated after discovering prior tokens in git history.
- Custom GPT OpenAPI spec written and validated. Three family Custom GPTs created.
- Text ingest source_type fixed (was silently failing). Word-count guard added.
- Claude MCP adapter (`api/claude.py`) written and deployed.
- MCP server built and registered in Claude Code via `.mcp.json`.
- DB cleanup: 380 `default_user` duplicate rows deleted, 10 orphaned rows re-attributed.
- Git best practices doc written and ingested into brain.
- `gh` CLI installed.

Immediate next actions:
1. Annie's school content import (coordinate when she brings laptop post-Spring Break).
2. Ingest Custom GPT share URLs into brain once all three confirmed.
3. DB health automation — planned as K8s CronJob (separate project).

---

## Step 9 – Query Tuning + Confidence Scoring (Complete 2026-03-27)

Replaced naive keyword-first merge with Reciprocal Rank Fusion (RRF) + length penalty:

- **RRF fusion** (`k=60`): documents appearing in both keyword and vector lists get boosted; no channel unconditionally wins.
- **Length penalty**: docs with <30 words are down-weighted proportionally — eliminates short-message noise (Slack, instruction snippets) dominating results.
- **Confidence score**: every result carries `confidence: high | medium | low`. Top-level `query_confidence` added to query API response so GPTs and callers know when to caveat answers.
- **Test harness**: `scripts/test_query_harness.py` — 1000-query suite, vault + adversarial + naive queries. Pass criteria: ≥90% relevancy in position 1 or 2.
- **Results log**: `scripts/query_test_results.md` — timestamped per run, tracks improvement across iterations.
- Baseline result: **97% at 100 queries, 96.9% at 1000 queries**. Certified trustworthy.

## Step 10 – Production Hardening (Complete 2026-03-27)

- **Vercel runtime fix** (`api/index.py`): Vercel silently updated `@vercel/python` to detect ASGI/WSGI apps by name. Renamed `from api import app` → `from api.app import handler as _route` to eliminate the name collision. All Python functions were returning 500 until this was deployed.
- **Application-level error logging**: `log_error()` in `_openbrain_api.py` writes structured error records (path, method, exc_type, traceback, Vercel request_id) to `public.error_log` with autocommit. `api/index.py` wraps every request in try/except that calls `log_error` before re-raising. `scripts/error_log.py` provides CLI access (`--hours`, `--tail`, `--full`).
- **GPT confidence instructions**: All three Custom GPT system prompts updated to act on `query_confidence` field — high/medium/low each produce distinct user-facing behavior. Annie's prompt additionally enforces consistent tutor voice on web-sourced answers.
- **Supabase anon key lockdown**: `REVOKE ALL ON public.error_log FROM anon/authenticated` applied to match `thoughts` table lockdown.

---

## Step 11 – Dual-Judge Answer Fidelity Eval Harness (Complete 2026-03-26)

Built `scripts/test_answer_fidelity.py` — a 25-case eval harness that measures answer quality end-to-end, distinct from retrieval quality:

- **Generator**: `claude-haiku-4-5-20251001` simulates the GPT layer — generates answers from retrieved chunks only.
- **Judge A**: `claude-sonnet-4-6` (Anthropic) scores fidelity 0.0–1.0, hallucination true/false, confidence, reasoning.
- **Judge B**: `gpt-4o` (OpenAI, key loaded from agent-lab) provides independent second opinion.
- **Agreement logic**: both judges within 0.15 fidelity + matching hallucination flag = high-confidence result. Divergence beyond that threshold triggers human review flag.
- **Escalation rule**: if non-adversarial disagreement rate exceeds 30%, harness warns and documents before proceeding.
- **25 test cases**: 10 Mike infra (validated against vault + HashiCorp/RedHat docs), 10 Annie study (vault only), 5 adversarial hallucination traps (designed to detect made-up facts for questions not in brain).
- **Graceful degradation**: if OpenAI key unavailable, runs in single-judge mode with results flagged accordingly.
- **Shared eval history**: both harnesses append to `scripts/eval_history.md` for cross-run tracking.
- **Baseline results**: see `scripts/answer_fidelity_results.md`.
- **Methodology**: see `docs/EVAL_METHODOLOGY.md`.

Files added/modified:
- `scripts/test_answer_fidelity.py` — main harness
- `scripts/answer_fidelity_results.md` — per-run results
- `scripts/eval_history.md` — shared history log
- `scripts/test_query_harness.py` — updated to append to eval_history.md
- `docs/EVAL_METHODOLOGY.md` — dual-judge methodology documentation
- `.env.local` — annotation confirming OPENAI_API_KEY is consumed from agent-lab, not stored here
  *(Superseded 2026-09-25: the key is now stored in `.env.local`. Current locations:
  `docs/embedding-provider-decision.md`, "Where the keys live".)*

---

## Step 12 — PDF Ingestion (Complete 2026-03-31)

`source_type=pdf` now extracts and writes to Supabase. Previously returned `status: "queued"` and silently dropped content.

- `pypdf==6.9.2` added to `requirements.txt`
- `_extract_pdf(source)` added to `api/_openbrain_api.py` — local import, raises `ValueError` on failure
- Large PDFs (>6000 words) chunked into 1500-word segments and written separately
- Empty/image-only PDFs return `status: "failed"` with clear message
- `make pdf-unit` — 6/6 passing
- `make smoke` — 29/29 passing (includes 3 new PDF cases)

**Known limitation — ChatGPT action interface:**
ChatGPT Custom GPT actions cannot submit raw binary files. The `source_type=pdf` path is for **server-side batch ingest scripts only**. GPTs submit as `source_type=text` with verbatim extracted content.

**Required follow-up:**
- Deploy to Vercel and run `make smoke-live` / `make pdf-eval-live` to confirm ≥80% pass rate
- Apply updated system prompt and action spec to Beth's GPT config (repo is up to date)

---

## Step 13 — DOCX and URL Ingestion (Complete 2026-03-31)

`source_type=docx` and `source_type=url` now extract and write to Supabase.

- `python-docx==1.2.0` added to `requirements.txt`
- `_extract_docx(source)` added to `api/_openbrain_api.py` — local import, raises `ValueError` on failure
- `_fetch_url(source)` added to `api/_openbrain_api.py` — stdlib urllib + html.parser, User-Agent header, 15s timeout
- Both wired into `ingest_payload()` elif branches with chunking (1500-word chunks for docs >6000 words)
- `make docx-unit` — 6/6 passing
- `make url-unit` — 5/5 passing
- `make smoke` — 35/35 passing (includes 6 new DOCX + URL cases)

**URL ingestion limitations:**
URL ingestion uses stdlib urllib + html.parser (no requests/BeautifulSoup). Content quality depends
on site structure — navigation/boilerplate text will be included. Not suitable for JavaScript-rendered
pages (no headless browser). Sufficient for documentation and article URLs.

**Required follow-up:**
- Deploy to Vercel and run `make smoke-live` / `make docx-url-eval-live` to confirm ≥75% pass rate
- Apply updated GPT system prompts and action spec to all three GPT configs (repo is up to date)

---

## Step 14 — Structured Markdown Ingest Pipeline + Vision OCR (Complete 2026-04-02)

All four ingestors now produce structured markdown. Sliding-window chunking replaced by heading-split chunking with token ceiling. Vision OCR path added for scanned PDFs. (ADR-006)

### What shipped (PRs #23–27, merged to main)

- **PDF three-way classification** (`scripts/ingestors/pdf.py`): avg chars/page determines path
  - `text_dominant` (≥200 chars/page): pymupdf4llm → structured markdown
  - `mixed` (50–199 chars/page): pymupdf4llm → structured markdown
  - `image_dominant` (<50 chars/page): pymupdf page render → Pillow contrast(2.0x)/sharpen(1.5x) → Claude Haiku vision OCR → markdown
- **DOCX heading preservation** (`scripts/ingestors/docx.py`): `para.style.name` → `#/##/###/####` headers; `content_type="markdown"`
- **URL markdownify + boilerplate stripping** (`scripts/ingestors/url.py`): BeautifulSoup content extraction (main/article/role=main) + markdownify with nav/footer/header/aside strip; replaces raw `get_text()`
- **chunk_markdown() token ceiling** (`scripts/chunking/markdown.py`): 600-token sub-chunking — oversized sections split with parent heading inherited; eliminates 20% sliding-window overlap redundancy
- **Beth validation UX** (`docs/gpt_instructions/anneliesepaige.md`): post-ingest spot-check shows 3 sample items (start/middle/end) from GPT context window; no hidden folders, no DB query needed
- **A/B test harness** (`scripts/test_pdf_pipeline_ab.py`): baseline confirmed 20% overlap redundancy eliminated, 1→13 chunks on text-dominant fixture
- **Vercel bundle compliance**: pymupdf4llm/Pillow in `requirements-full.txt` only (local); Vercel API retains pypdf — stays under 250MB bundle constraint

### Environment variables added
- `OPENBRAIN_OCR_MODEL` — defaults to `claude-haiku-4-5-20251001`
- `OPENBRAIN_OCR_CONTRAST` — defaults to `2.0`
- `OPENBRAIN_OCR_SHARPEN` — defaults to `1.5`

### OCR eval (multi-agent-lab PR #4, merged)
OCR quality eval added to multi-agent harness (`agents/ocr_eval.py`). Two scenarios in `taskfiles/eval-scenarios.yaml`:
- `ocr-handwritten-biology` — 1-page handwritten notes, ground-truth phrase scoring, pass_threshold 0.80
- `ocr-geometry-degraded` — 40-page poor-quality scan, content-presence scoring, pass_threshold 0.50

**Required follow-up (Part 2):**
- Run OCR eval across all 5 models (Haiku/Sonnet/Opus/GPT-4o/GPT-4o-mini) — results pending, in progress
- chunk_markdown() evaluation against real Annie study PDFs with headings (needs OCR output to produce heading structure)
- markdownify boilerplate tuning — test against real URLs with heavy nav/footer
- Source channel tracking on ingest (ChatGPT action vs direct API — forensic value)

---

## Future Considerations

### Near-Term

- **`/health` DB connectivity check** — add `SELECT 1` to the health endpoint; return non-200 if DB is unreachable. Currently a broken `SUPABASE_DB_URL` is invisible — queries return HTTP 200 with empty results. A real health check makes this detectable by Vercel uptime monitoring and the smoke suite.

- **Canary ingest→query smoke test** — ingest a known test phrase, immediately query for it, assert at least one result returns. Closes the gap where `retrieve_thoughts` swallows DB exceptions and the smoke suite can't distinguish "no content" from "DB broken."

- **Weekly query eval automation** — schedule `scripts/test_query_harness.py` to run every Thursday (100-query pass first, then 1000). Results appended to `scripts/query_test_results.md`. Alert if pass rate drops below 90%. Currently manual; target: Claude Code scheduled agent, then K8s CronJob.

- **Study Buddy session auto-logging** — modify Annie's Custom GPT system prompt to automatically commit a structured session summary (topics covered, correct/incorrect/close items) to the brain at the end of every study session. Eliminates reliance on manual "commit to brain" prompts. Particularly important for test prep — captures performance data before memory fades.

- **NVIDIA ticket automation** — near-term project, high personal impact. Build automated pipeline for NVIDIA support ticket ingestion and tracking.

- **Annie's school content import** — ongoing, more material to ingest as school year continues. Coordinate when new content is available.

- **Ingest Custom GPT share URLs** — once all three GPTs are confirmed stable long-term, ingest their share URLs into the brain for reference.

### Medium-Term

- **RLS Phase 2 enforcement** — proper row-level security in Supabase. Immediate mitigation (anon/authenticated role revocation) is in place. Full RLS is a separate project.

- **DB health automation** — planned as K8s CronJob. Includes: duplicate detection, orphaned row cleanup, embedding coverage check. Separate project from OpenBrain core.

- **Slack `/brain ask` interface** — surface brain queries directly from Slack without switching to ChatGPT. Was an original use case; revisit once core system is stable.

### Long-Term / K8s Deployment Targets

When a Claude agent is running on a K8s/Linux VM node, the following scripts are candidates for automated scheduling:

- `scripts/rotate_tokens.py` — semi-annual bearer token rotation (Jan 1 / Jul 4). Only manual step remaining: update ChatGPT Custom GPT configs (no API available).
- `scripts/test_query_harness.py` — weekly retrieval quality eval.
- DB health checks — duplicate/orphan detection, embedding coverage.

---

## Open Investigation: Duplicate Nightly Reports (2026-04-03)

User receiving two identical session reports 7 minutes apart nightly. Confirmed: single vercel.json cron entry, single REPORT_CONFIGS, _send_email sends one call with all recipients in `to` array simultaneously. 7-minute gap is consistent with Vercel retrying a slow/timed-out cron invocation (Hobby tier behavior). Cannot confirm — Hobby logs only retained 1 hour.

**To investigate next time report fires:** check Vercel logs immediately after 9pm MDT. Look for two cron invocations vs. one invocation + one retry. If retry: add response time logging to cron_session_report.py, or optimize the report build to respond faster (Resend call is the likely slow path).

---

## Retrieval Signal Instrument — follow-ups (2026-07-30, PR #66 / ADR-014)

Instrument shipped (raw `signals` per result), boost + suppression added env-gated
and default-off. Remaining:

- [ ] **Enable the component boost in prod.** Set `OPENBRAIN_COMPONENT_BOOST=2.0` in
  Vercel env once PR #66 merges. Weight 2.0 is the swept minimum that lifts the
  contested `dns-current-state` current doc rank 3→0 with no over-promotion. Re-run
  `scripts/knowledge_signal_harness.py --sweep` against prod after enabling.
- [ ] **Re-point post-ingest validation at `vector_similarity`.** The queued
  validation enhancement must read `result["signals"]["vector_similarity"]`, not the
  fused ordinal (which is a constant reciprocal per rank).
- [ ] **Do NOT enable the suppression floor yet.** Measurement shows no safe static
  floor (min relevant 0.2271 vs max noise 0.1787). Revisit only after embedding/chunk
  quality improves.
- [ ] **Retriever coverage gap.** Harness found a legit K8s query (`etcd raft`)
  returning zero results and vector/lexical retrievers barely overlapping (0–2 of 5).
  Worth a look — the fused score hid this.
- [ ] **Chunking (spec Finding C)** remains future work; now has a signal baseline to
  measure against. If it lands, collapse multi-chunk living docs by `(system,
  component)` before return so the per-row boost doesn't flood results.

## Surfaced 2026-09-01 (silent-success session)

- [ ] **Audit the other silent-accept paths.** The ingest path returned `accepted` over a discarded
  write for a subject over 80 chars, and the comment described it as mirroring "the legacy
  SafeIngest silent-accept posture". If that posture exists elsewhere, the same class of loss is
  waiting there. Grep for handlers that return success without having written, not just this one.
- [ ] **`chunk_integrity_check` cannot see a missing parent.** It looks for chunks whose parent is
  gone, which is the right check for the failure it was built for and blind to a row that was never
  inserted. A count-based reconcile — ingest calls accepted vs rows written, over a window — would
  cover the gap. Low effort, and it is the check that would have caught 08-24 the same day.
- [ ] **Re-examine the 80-char subject rule itself.** Kept deliberately (Mike, 2026-08-25) and it
  was never the bug, but a legitimate descriptive subject clears 80 easily — the CA note's own
  subject would. Now that a drop is loud instead of silent, the cost of the rule being slightly
  wrong is a visible error rather than lost data, so this is lower priority than it was.
- [ ] **Add the pooler/prepared-statement class to the ingest smoke suite.** 2026-09-05: psycopg3
  prepares statements automatically and `SUPABASE_DB_URL` is the pooler on :6543 (transaction mode),
  so the SECOND insert in the chunk-writing loop died and rows landed unchunked - search-invisible
  while the API answered `accepted`. Fixed in PR#122 (`prepare_threshold=None` on all four connect
  sites). Nothing currently *tests* that class: a smoke case ingesting a document long enough to
  produce **two or more chunks**, asserting chunk count > 1, would have caught it and would catch the
  next variant. A single-chunk fixture passes whether or not the loop survives its second iteration,
  which is why the existing suite missed it.
- [ ] **`backfill_orphan_chunks.py` failed on the same error it exists to repair.** Detection
  (`chunk_integrity_check.py`) worked; repair did not, because both used the same connection path.
  So the problem read as unfixable rather than misdiagnosed, and the orphans survived several
  attempts. Worth a rule: the repair tool for a data-integrity failure should not share the code
  path that caused it, or should at least be exercised in CI against a seeded orphan.
- [ ] **Retirement airlock: nothing prunes `retirement_requests`.** Decided and executed requests
  accumulate with no TTL. Not urgent at current volume; worth a line in the runbook before it is.

---

## Long-Term Direction

OpenBrain becomes the family-facing, multi-user knowledge memory with:

- material ingestion (notes, PDFs, DOCX, URLs)
- retrieval and tutor support
- strong tenancy and privacy boundaries
- production-friendly maintenance and operations
