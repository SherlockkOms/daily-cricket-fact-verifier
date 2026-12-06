# Cricket fact retrieval notes

## Final preset checks · December 6, 2026

| Preset | Coverage | Tavily requests | Observed result |
|---|---|---:|---|
| `t20-finals-35` | Complete | 4 of 5 | 21 distinct answers from 137 facts and 12 resolved alias pairs. The first extract lost player names on Cricinfo and failed the fixture check on a Cricbuzz live-scores page. A second search found a usable full scorecard. [Report](runs/final-t20-finals-35.json) |
| `t20-2012-final-wickets` | Complete | 2 of 5 | 8 qualifying bowlers from 12 bowling rows across both innings. [Report](runs/final-t20-2012-final-wickets.json) |
| `t20-2024-final-sixes` | Complete | 0 of 5 | 7 answers from 18 verified local batting rows with zero provider calls. [Report](runs/final-t20-2024-final-sixes.json) |
| `ipl-2025-overseas-base` | Partial | 5 of 5 | Three searches and two extracts found the official totals and entry PDF. Tavily recorded zero request failures. The agent reached its step limit with zero verified sales and left `auction_not_reconciled` open. [Report](runs/final-ipl-2025-overseas-base.json) |

The earlier [five-call match trace](runs/live-t20-finals-35_new.json) captured avoidable searches using remembered scores and an unapproved publisher. Match queries now enforce the fixture terms and allowed domains, and Tavily calls stop when Python verifies coverage. The [parser-fix report](runs/live-t20-finals-35-parser-fix.json) reached coverage in two requests but still counted 22 answers. The alias fix brought that down to 21 while keeping all 137 facts and their original source spellings.

## Match scorecards · 2012 Men's T20 World Cup final

**Question pattern.** Name a player who scored at least 35 runs in a single innings of a final. The local snapshot records the 2012 West Indies–Sri Lanka fixture as `missing_evidence` with zero batting rows.

| Test | What we observed |
|---|---|
| Unrestricted basic search for both teams, the match date, and the full batting scorecard | The five results included several scorecard URLs, but snippets dropped names and truncated tables. A Wikipedia summary said Marlon Samuels faced 55 balls, while scorecard snippets showed 56. |
| Basic search restricted to `cricbuzz.com`, `espncricinfo.com`, and `icc-cricket.com` | Twelve results included full Cricbuzz and ESPNcricinfo scorecards and ICC match coverage. Multiple links pointed to the same scorecard. |
| Advanced extraction of the two full scorecards and two ICC articles | Both scorecards agreed on all 19 batting rows (8 West Indies and 11 Sri Lanka) for player, team, innings, runs, balls, fours, and sixes. All three publishers confirmed Samuels scored 78 off 56. He was the only batter to reach 35 that day. |

The scorecards showed some differences in displayed rates. Samuels's strike rate appeared as 139.28 on ESPNcricinfo and 139.29 on Cricbuzz. The underlying counts matched. For rate questions, compute from the verified counts and apply the game's rounding rule. For threshold questions, check every relevant innings and retain the scorecard URLs with the extracted rows.

[Cricbuzz scorecard](https://www.cricbuzz.com/live-cricket-scorecard/11180/sl-vs-wi-final-icc-world-t20-2012-13) · [ESPNcricinfo scorecard](https://www.espncricinfo.com/series/icc-world-twenty20-2012-13-531597/sri-lanka-vs-west-indies-final-533298/full-scorecard) · [ICC report](https://www.icc-cricket.com/news/icc-world-t20-rivalries-west-indies-v-sri-lanka)

Local run files are the [restricted search](runs/2012-final-trusted-sources/search.json), [page extractions](runs/2012-final-trusted-sources/extract.json), and [19-row comparison](runs/2012-final-trusted-sources/comparison.json). The comparison covers the 2012 final only. It has not been imported into the SQLite snapshot.

The [parser replay](runs/scorecard-parser-replay.json) captured three Tavily extraction layouts. Desktop Cricbuzz flattened the scorecard into one line, with the match date in the later `INFO` section. Mobile Cricbuzz supplied one cell per line. Both formats now verify all 19 batting rows and all 12 bowling rows. The Cricinfo extract omitted player names and combined batting values, so verification reports `scorecard_player_names_lost_in_extraction`. Basic Markdown and advanced text returned the same missing-name problem. Readable ESPNcricinfo tables from the earlier extraction still verify.

## IPL auctions · 2025 overseas players sold at base price

**Question pattern.** Name an overseas player sold at their base price in the IPL 2025 auction. The 2025 season auction took place on **November 24–25, 2024, in Jeddah**. The official benchmark is **182 players sold, including 62 overseas players**. [Official IPL results](https://www.iplt20.com/auction/2025)

| Test | What we observed |
|---|---|
| [Basic search using the quiz wording](runs/ipl-2025-auction-basic/search.json) | Surfaced a base-price-only article, a table with both prices and sale status, and two copies of a report about the 2026 auction. |
| [Basic search with event dates and trusted domains](runs/ipl-2025-auction-basic/tuned-search.json) | Ranked the official IPL 2025 results first. Several other results were preregistration lists or wrong-season pages. |
| [Basic search for the full team-by-team sold-player list](runs/ipl-2025-auction-basic/sold-players-search.json) | Ranked Cricinfo's season-wide auction table first. Snippets dropped player names, and neither IPL nor Cricbuzz appeared in the top ten. |
| [IPL and Cricinfo extraction](runs/ipl-2025-auction-basic/auction-coverage-extract.json) and [Cricbuzz-only search](runs/ipl-2025-auction-basic/cricbuzz-auction-search.json) with [extraction](runs/ipl-2025-auction-basic/cricbuzz-auction-extract.json) | IPL extracted the headline totals and a few names. Cricinfo extracted price rows with blank names. Cricbuzz search found the tracker, player list, and a team page, but extraction mostly returned navigation and live scores. |
| [Same list-focused search with CricArcade added](runs/ipl-2025-auction-basic/sold-players-search-with-cricarcade.json) | CricArcade did not appear in the top ten. Cricinfo's full list, the Cricbuzz tracker, and an official reserve-price PDF occupied the first three positions. |

The browser inspection confirmed that [CricArcade's 2008–2026 archive](https://cricarcade.com/ipl/auctions) links to a [2025 season page](https://cricarcade.com/ipl/auctions/2025) with purchases by franchise, overseas markers, and winning bids. Its source list links to the [official IPL auction list with RTM](https://documents.iplt20.com/bcci/documents/1732248356511_TATA%20IPL%202025-%20Auction%20List%20with%20RTM%20-19.11.24.pdf). The [Cricbuzz tracker](https://www.cricbuzz.com/cricket-series/ipl-2025/auction) and [Cricinfo all-player table](https://www.cricinfo.com/auction/ipl-2025-auction-1460972/all-players) are also candidates for cross-checking.

1. Start with Tavily Search. Use the season and auction dates to discover the official totals, the final sales ledger, and the entry list with country and reserve price. Check the competition, season, and event date on each candidate page.
2. Use Tavily Extract for the sales pages and the official entry PDF. If the extracted evidence omits columns or rows, leave a gap in the report. Join sales to auction entries by verified player name or alias, and keep sale status, overseas classification, both INR prices, and provenance.
3. Reconcile all 182 distinct sales and 62 overseas sales, then filter for equal winning bids and reserve prices. A complete player-by-player reconciliation is still pending.

### Auction diagnostics

- The original run recorded `nebius_timeout` after five Tavily requests. It confirmed the official totals and verified zero sale rows. The exact model call that timed out is unknown because this run predates the per-call trace. [Original report](runs/live-ipl-2025.json)
- A later instrumented run received 35,573 input tokens and used all 8,192 output tokens for reasoning. Nebius finished after 29.9 seconds with `finish_reason=length` and returned zero tool calls. The verifier now reports this stop as `nebius_output_limit` when coverage is partial. A timeout remains `nebius_timeout`. [Provider trace](runs/live-ipl-2025-provider-trace.jsonl)
- Search-before-Extract replaced the starter URLs. It found the official totals and an entry PDF in three requests. The Cricinfo sales tables returned blank player names. The verifier accepts evidence from trusted domains after checking the auction scope. [Search-first report](runs/live-ipl-2025-search-first.json)
- The client now sends `max_tokens=32768` and `reasoning_effort=low` for `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast`. A controlled, single-call replay returned 24 sale proposals and 24 entry proposals using 16,083 output tokens, including 12,403 reasoning tokens. The live run reached `agent_step_limit` after repeated tool calls, with its largest model response using 3,460 output tokens. [Live trace](runs/live-ipl-2025-low-reasoning-trace.jsonl) · [Single-call replay](runs/live-ipl-2025-low-reasoning-replay.jsonl)
- Tracking the enclosing ledger heading let all 182 CricArcade sale rows pass the offline ledger check across all ten franchises. The verifier now checks packed official PDF extracts against the individual player's record inside the cited lines. In a fresh replay, all 24 proposed sales passed. All 24 entry proposals used duplicate price representations such as `200 lakh (₹2.0 cr)`. An offline check using one amount from each equivalent pair joined eight verified entries to their sales. The other 16 cited the wrong PDF lines. The prompt now requires exactly one amount and one explicit unit per price field. [Row-level replay](runs/live-ipl-2025-verifier-fix-rows.json)
- Extract requires the exact URL returned by Search. A live trace showed that dropping `?platform=amp` from an ESPNcricinfo result triggered the discovery guard before dispatch. Those tool calls can consume graph steps without using Tavily requests. The later live traces again reached `agent_step_limit` with zero verified auction rows. [Extraction attempts](runs/live-ipl-2025-extract-attempts.jsonl) · [Earlier-prompt rerun](runs/live-ipl-2025-extract-attempts-baseline.jsonl)

### Tavily request budget

The verifier shares one hard cap across Tavily Search and Extract for every question. It defaults to **five Tavily requests per question** and counts dispatched failures and retries against the cap. Provider-level errors count as failures and can be retried. For Extract, only per-URL failures and empty URL results make that URL unavailable. Use `--max-tavily-requests <n>` to override the limit.

Run `uv run python -m daily_cricket_facts verify --preset ipl-2025-overseas-base` to generate an auction report. The same command accepts any saved preset or `--criteria <file.json>` for structured input. Verified local evidence is read directly from the SQLite snapshot.

The raw responses are local research artifacts under the Git-ignored `runs/` directory.

## Custom criteria and output safety

The standalone 2024 final criteria used an inclusive minimum of 51 runs. The CLI exited 0 with a valid JSON report, two answers, and zero provider calls. Attempts to write the report over the criteria file and `pyproject.toml` both exited 1. SHA-256 checks confirmed that both files were unchanged. [Criteria](runs/2024-t20-final-batters-over-50-criteria.json) · [Report](runs/2024-t20-final-batters-over-50-report.json)
