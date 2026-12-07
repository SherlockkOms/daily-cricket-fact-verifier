# Technical Statement: Daily Cricket Fact Verifier

> **At a Glance**
>
> * **Problem:** Daily Cricket scores trivia answers by rarity, so a single missing innings, wrong-stage scorecard, or duplicate player name marks knowledgeable players wrong and breaks game credibility.
>
> * **Solution:** A read-only, local-first verification CLI built as a proof of concept for Daily Cricket's editorial database. It checks the game's SQLite facts snapshot first, routes missing gaps by question category to a bounded Nebius and Tavily research agent, and verifies every fact in plain Python before producing an auditable JSON report for owner review.
>
> * **What It Proves in Practice:** Locally verified presets return immediately with zero API calls (`$0.00`). Missing match scorecards and bowling stats are discovered, verified across both innings, and alias-merged end to end (completing 3 of 4 live presets for roughly `$0.02` per researched match, `$0.11877` across all four). On a high-volume IPL 2025 auction stress test where public pages cannot prove all 182 sales (62 overseas), the tool refuses to guess and exits with an explicit partial gap report instead of corrupting the answer bank.
>
> * **Stack:** Python 3.11+, `uv`, read-only SQLite, `deepagents`, Tavily Python SDK, and Nebius Token Factory (`DeepSeek-V4.1-Flash-1017-fast`).
>
> * **Verify Locally (Zero API Keys Required):** `uv run pytest` and `uv run python -m evaluation`.

## Daily Cricket, Question Categories, and the Problem

Daily Cricket asks players six open-ended cricket questions each day (for example, *"Name a batter who scored at least 35 runs in a Men's T20 World Cup final"*) and scores correct answers by **rarity**. The fewer other players who pick the same valid answer, the higher your score.

Because rarity scoring depends on knowing the **complete** set of valid answers, incomplete or noisy data breaks the game directly:

* **A missed fact destroys player trust.** If the game's database is missing the 2012 final, a knowledgeable player who picks Marlon Samuels (78 runs in that final) gets marked wrong. Telling a right player they are wrong kills a trivia game's credibility immediately.

* **A noisy or duplicated fact corrupts rarity scoring.** If a semi-final scorecard slips into a final question, or if `"MN Samuels"` (stored in a 2016 match record) and `"Marlon Samuels"` (from a 2012 scorecard) are counted as two separate players, the valid answer pool is wrong and rarity scores get distorted.

### Two Distinct Question Categories

Daily Cricket questions do not share a single source shape, which is why one generic search prompt fails. This verifier handles two structurally different categories:

1. **Match scorecard questions** (runs, sixes, or wickets in a single innings across one or more fixtures, such as Men's T20 World Cup finals). These are answered from structured two-innings match scorecards where batting totals, extras, dismissals, overs, and wickets can be mathematically reconciled.

2. **IPL auction reconciliation questions** (such as overseas players sold at their base price in the IPL 2025 auction). No single clean table answers this reliably: it requires joining a final franchise sales ledger (sold status, franchise, winning bid) against the official auction entry list (country and reserve price) and reconciling all **182 distinct sales, including 62 overseas sales**, against official totals.

### Verified Fact vs. Complete Coverage

To keep partial evidence from masquerading as a full answer bank, the tool tracks two separate claims:

* **Verified fact:** a specific player and statistic backed by inspectable local or extracted source evidence.

* **Complete coverage:**
  * For **match questions**, the local SQLite snapshot (`fixtures` table) defines the in-scope match inventory and marks which fixtures already have verified local rows versus which are missing evidence (or missing a stat like bowling wickets). Complete coverage means every fixture in that inventory has verified rows across **both innings** with reconciled totals, plus zero unresolved player-name ambiguities that could change the answer list.
  * For the **IPL 2025 auction**, while production tracks auction records, we intentionally omitted IPL 2025 rows from this public POC snapshot to stress-test how the verifier handles a high-volume lookup from scratch. Complete coverage therefore requires confirming the official 182 sold / 62 overseas totals on `iplt20.com` and reconciling all 182 distinct sales against reserve-price entries with zero unmatched or conflicting rows.

## Architecture, Workflow, and Tool Roles

![Daily Cricket Fact Verifier Architecture](architecture_diagram.png)

### 1. Local-First Read-Only Database Check

In production, Daily Cricket is powered by an internal facts database. To mirror that cleanly in a portable repository, `data/fixtures.sqlite` (built from `data/public_seed.json`) stores known fixture metadata, presets, and verified batting rows. The CLI always opens SQLite **read-only**. When the local snapshot already covers the question (such as the 2024 final sixes preset), the verifier returns all verified answers immediately with zero provider calls and `$0.00` spend, and no agent can ever mutate production tables.

### 2. Category Router and Domain-Restricted Retrieval

When local gaps exist (a missing fixture like the 2012 final batting rows, a missing stat like bowling wickets, or the intentionally empty IPL 2025 auction scope), the verifier routes the gap to a category-specific prompt, schema, and vetted domain allowlist:

* **Match scorecards:** restricted to `icc-cricket.com`, `espncricinfo.com`, `cricinfo.com`, and `cricbuzz.com`, with query guards that restrict searches to supplied fixture details (competition, stage, teams, year, date) and generic scorecard terms so the model cannot inject remembered scores into queries.
* **IPL 2025 auctions:** restricted to `iplt20.com`, `cricarcade.com`, `cricbuzz.com`, and `cricinfo.com`, targeting the November 24-25, 2024 auction dates, official totals, a franchise sales ledger, and the official reserve-price entry PDF.

Both paths enforce **Search-before-Extract**: Tavily Search only discovers candidate URLs, and Tavily Extract retrieves full page content strictly for URLs returned by Search.

### 3. Why Both Tavily and a Nebius Model Are Required

Tavily alone is not enough for this workflow, and an LLM alone cannot be trusted with the ground truth. Each layer handles the specific job it is built for:

* **Tavily (Search and Extract):** Discovers candidate pages on approved cricket domains and extracts full page text (`extract_depth="advanced"`) so verification works on complete scorecards and ledgers instead of truncated search snippets.
* **Nebius (`DeepSeek-V4.1-Flash-1017-fast`):** Provides reasoning in two places that deterministic code and search APIs cannot handle on their own:
  1. **Adaptive gap research:** Inside a single bounded Deep Agent (`write_todos` enabled, shell execution and subagent spawning disabled), the model turns structured criteria and gaps into targeted search queries, inspects returned URLs to choose full scorecards over commentary pages (retrying when a page is unusable), and extracts structured auction sale and reserve-price proposals with line citations from unstructured text.
  2. **Semantic player identity judgment:** After researching new match rows, Tavily cannot determine whether `"DPMD Jayawardene"` in the local database and `"Mahela Jayawardene"` on an extracted Cricbuzz scorecard are the same player. One tool-free Nebius call (given `data/aliases_seed.json` as few-shot examples) judges eligible cross-fixture pairs before Python validates whether each merge is safe.
* **Deterministic Python (Final Gate):** Never lets the model self-approve facts. Python parses extracted scorecards, validates math and citations, guards alias merges, enforces budgets, and decides whether coverage is `complete` or `partial`.

### 4. Verification Guardrails, Budgets, and Hygiene

* **Match scorecard checks:** Parsers handle desktop Cricbuzz (flattened single-line layout), mobile Cricbuzz (stacked cell-per-line layout), and Cricinfo tables. Every scorecard must match competition, stage (blocking semi-finals and quarter-finals from covering a final), year, date, and teams. Batting innings reconcile runs, extras, and dismissals so missing batters are caught; bowling innings reconcile legal balls and bowler wickets while allowing documented run-outs. An incomplete second scorecard cannot inject extra players into a fixture already verified by a complete card.
* **Auction citation checks:** Every proposed sale and entry must point to an exact line range (at most four adjacent lines) on an in-scope 2025 page, use one explicit INR price unit (`lakh` or `crore`), and match the specific player's row inside packed official PDF extracts.
* **Guarded alias resolution:** Known mappings in `data/aliases_seed.json` apply locally. When researched match rows leave eligible pairs, Python checks team, surname, initials or spelling, same-match co-occurrence (ensuring teammates like Ajantha Mendis and Jeevan Mendis are never merged), and competing candidates before accepting any model verdict. Original source spellings remain preserved in the evidence block.
* **Tunable budgets, stop reasons, and safety:** Both `--max-tavily-requests` (default 5) and `--max-model-calls` (default 12, shared across research and alias adjudication) are configurable CLI flags, counting failed attempts. These defaults were calibrated from early test runs to prevent runaway spend while developing on starter/trial credit allowances for both Tavily and Nebius, and can be raised for higher-volume production jobs. Reports separate coverage gaps (`auction_not_reconciled`, `incomplete_scorecard`) from execution stops (`request_budget_reached`, `model_call_limit`, `agent_step_limit`, `nebius_timeout`, `nebius_output_limit`). The CLI exits `0` (complete), `2` (partial), or `1` (CLI/input error), blocks `--output` from overwriting project code/data/docs/examples/evaluation files, creates missing parent directories before spending API calls, treats retrieved web text strictly as untrusted data (never instructions), and keeps `.env` secrets out of prompts, logs, traces, and reports.

## Evaluation and Live Preset Results

### Guardrail Proof: Offline Three-Mode Comparison

To prove the verification layer actually stops bad data instead of relying on manual spot checks, we built a deterministic 16-case evaluation harness (`uv run python -m evaluation`) using frozen fixtures. The suite mixes verified snapshot rows, public 2012 final scorecards, representative IPL 2025 auction rows, synthetic alias and 182-sale controls, and deliberate failure traps (a semi-final labeled as a final, a missing zero-run batter, contradictory wickets, neighboring-row auction citations, and unitless prices):

| Mode | Fact Precision | Fact Recall | Answer Precision | Answer Recall | False Approvals | False Complete Cases |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **SQLite only** | 100% | 14.9% | 100% | 15.9% | 0 | 0 |
| **Raw parsing (no guardrails or aliases)** | 83.3% | 85.1% | 97.8% | 100% | 8 | 5 |
| **Full verifier** | 100% | 80.9% | 100% | 79.5% | 0 | 0 |

The value is clear in the error columns: raw parsing looked strong on answer recall only because it accepted right-sounding names from invalid evidence, approving a semi-final as a final, accepting unitless and neighboring-row auction claims, and leaving three duplicate alias spellings. The full verifier dropped false approvals from **8 to 0**, dropped false completeness claims from **5 to 0**, and cut duplicate aliases from three to one (leaving the intentionally competing identity case open for review). Nine of the 47 labeled facts sat in cases with corrupted scorecards, wrong-stage pages, or invalid auction proposals where abstention on the supplied inputs was required; the full verifier recovered all **38 of 47 facts (80.9%)** verifiable from the replay inputs. Because the fixtures are frozen, anyone can reproduce this benchmark locally with zero API keys. [Full offline results](examples/offline-eval.json)

### Live Preset Pass and Cost Profile

On the December 6, 2026 submission pass (default caps of 5 Tavily requests and 12 Nebius calls, priced using December 2026 list rates: Tavily `$0.008` per credit PAYG with Advanced Extract amortized at 2 credits per 5 successful URLs, plus Nebius cached/uncached input and output rates), all four presets cost an estimated **$0.11877** combined:

| Preset | Coverage | Answers | Tavily Calls | Nebius Calls | Estimated USD | Exit |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `t20-finals-35` | Complete | 21 | 2 | 6 | $0.02126 | 0 |
| `t20-2012-final-wickets` | Complete | 8 | 2 | 3 | $0.01707 | 0 |
| `t20-2024-final-sixes` | Complete | 7 | 0 | 0 | $0.00000 | 0 |
| `ipl-2025-overseas-base` | Partial | 0 | 5 | 5 | $0.08044 | 2 |

The `t20-finals-35` run shows the whole pipeline recovering cleanly on live web data: when Cricinfo / ESPNcricinfo's extraction lost player names, Python automatically recorded `scorecard_player_names_lost_in_extraction`, rejected that page, and verified the Cricbuzz scorecard returned in the same extract batch. One tool-free Nebius call then resolved all 12 cross-final player aliases (such as `"MN Samuels"` to `"Marlon Samuels"`), and Nebius prompt caching covered 25,472 of 29,575 input tokens, keeping total LLM inference spend under a cent at **$0.00686**. [Review packet](examples/REVIEW.md) · [Full finals JSON](examples/t20-finals-35.json)

### Why the IPL 2025 Auction Intentionally Stays Partial in This POC

In the live submission run, the verifier confirmed the official totals of **182 players sold, including 62 overseas**, then stopped cleanly at `request_budget_reached` with `auction_not_reconciled` open and zero false approvals. Because `tavily_extract` already runs at `extract_depth="advanced"`, these gaps reflect a genuine public-source extraction boundary rather than a basic-mode misconfiguration: extracted sales tables on major cricket sites frequently drop player names, and flattened PDF extracts can displace reserve prices next to neighboring rows. Even in an offline check where 182 CricArcade ledger rows validated cleanly, joining against the packed official PDF initially exposed citation-line drift and duplicate price strings (such as `200 lakh (₹2.0 cr)`), which we caught and tightened in the auction prompt to require one amount and one explicit unit per field.

Once live runs showed that full 182-player reconciliation from scratch would require brittle site-specific scrapers or custom PDF parsers beyond a lightweight POC budget, we intentionally stopped short of over-engineering custom scraping. Keeping this preset cleanly on the Tavily SDK and exiting honestly as `partial` (`exit 2`) demonstrates how the verifier protects Daily Cricket's credibility by surfacing exact unresolved gaps instead of guessing. [Retrieval experiments](RETRIEVAL_NOTES.md)

## How This Improves on Tavily's Starter Agent

Tavily's starter CLI (`starter_agent.py`) runs an unbounded single-agent loop with unrestricted Tavily Search and trusts LLM summaries of search snippets. Every architectural choice above grew directly out of concrete failures we hit while adapting that starter pattern to Daily Cricket:

* **Open-web snippets failed accuracy checks:** Unrestricted search on the 2012 final truncated tables and returned a Wikipedia summary saying Marlon Samuels faced 55 balls when official scorecards show 56; open IPL 2025 searches returned 2026 articles and preregistration lists. Restricting domains by category and enforcing Search-before-Extract solved this.
* **Generic prompting leaked remembered scores:** An early match trace inserted guessed scores and an unapproved site into search queries. Splitting match and auction prompts with strict query-term rules stopped query drift.
* **Raw extraction layouts broke naive parsing:** Cricinfo / ESPNcricinfo dropped player names while desktop and mobile Cricbuzz used completely different layouts. Deterministic Python parsers and math checks turned brittle page text into verified facts or explicit rejections.
* **Cross-source names split valid answers:** Recovering the 2012 final initially produced 22 answers instead of 21 (`"MN Samuels"` vs. `"Marlon Samuels"`), while teammates Ajantha Mendis and Jeevan Mendis showed why blind fuzzy matching is unsafe. Guarded alias resolution fixed the count without false merges.
* **Unbounded inference caused silent truncation and budget surprises:** On IPL 2025, `DeepSeek-V4.1-Flash-1017-fast` initially spent all 8,192 default output tokens on reasoning and returned zero tool calls (`finish_reason=length`). Tuning `max_tokens=32768` and `reasoning_effort=low`, adding `nebius_output_limit`, raising the default `--max-model-calls` cap from 8 to 12 after a happy `t20-finals-35` run hit 8 of 8 calls, and adding per-call credit/token/USD telemetry (plus optional LangSmith tracing) made live runs predictable and inspectable.

| Area | Starter Agent (`starter_agent.py`) | Daily Cricket Fact Verifier |
| --- | --- | --- |
| **Starting point** | Searches the open web on every prompt | Opens Daily Cricket's SQLite facts snapshot (`read-only`) first; skips APIs when local evidence is complete |
| **Retrieval** | Unrestricted Tavily Search snippets | Domain-restricted **Search-before-Extract** tailored to match vs. auction publishers |
| **Prompting** | One generic prompt | Category-specific schemas, prompts, and query guards |
| **Verification** | Trusts LLM summary of snippets | Deterministic Python checks for fixture identity, innings math, bowling wickets, and line-anchored auction citations |
| **Player identity** | None | Seed aliases + 1 guarded tool-free Nebius call with Python co-occurrence and conflict checks |
| **Budgets & visibility** | Unbounded calls; no cost or stop tracking | Tunable caps (default 5 Tavily / 12 Nebius), distinct stop reasons, per-call latency/credit/token/USD telemetry, optional LangSmith tracing |
| **Evaluation** | Manual spot checks | Reproducible 16-case 3-mode comparison + 95 unit tests + checked-in review packet |

## Owner review and promotion

This CLI is a proof of concept that stops at an auditable JSON report; promoting verified facts into the game database remains a controlled manual workflow:

1. **Review the report and citations.** Inspect `criteria`, `coverage`, and `gaps`, then reopen each candidate source URL to confirm fixture or auction scope, original spelling, player identity, statistic or price, and units.
2. **Stage approved updates.** Record approval decisions and add accepted batting rows to [data/public_seed.json](data/public_seed.json) and reusable player mappings to [data/aliases_seed.json](data/aliases_seed.json), keeping unresolved gaps open for follow-up.
3. **Rebuild, test, and publish.** Build a candidate SQLite snapshot at a separate path using [data/build_fixtures.py](data/build_fixtures.py), review the diff, rerun `uv run pytest` and `uv run python -m evaluation`, re-check the affected preset, and publish through normal review.

### Connecting This POC to Production

Because the verifier already operates in read-only mode against SQLite and emits structured review packets, moving from this public POC to production requires plugging it into Daily Cricket's live workflow rather than rewriting the core engine:

* **Connect to the production database:** Point the read-only verifier at Daily Cricket's live production SQLite database so local-first checks cover production match, bowling, and auction records directly.
* **Schedule pre-publish daily checks:** Run the CLI on a daily schedule across all six upcoming Daily Cricket questions so missing fixtures, unverified stats, or newly surfaced aliases land in an owner review queue before the game goes live.
* **Optimize high-volume auction reconciliation:** For full-season auction audits, raise the CLI request/model budgets as needed, add a dedicated structured parser for official auction files, and extend the same guarded alias adjudication to reconcile player names across sales ledgers and entry lists.

[Setup and CLI reference](README.md) · [Retrieval notes](RETRIEVAL_NOTES.md)