# Cricket fact retrieval notes

## Latest live preset checks

| Preset | Coverage | Tavily requests | Observed result |
|---|---|---:|---|
| `t20-finals-35` | Complete | 2 of 5 | 21 distinct answers from 137 facts. Nebius resolved 12 alias pairs, including `MN Samuels` → Marlon Samuels. No unresolved aliases or gaps. [Report](runs/live-t20-finals-35-alias.json) |
| `t20-2012-final-wickets` | Complete | 2 of 5 | 8 qualifying bowlers from 12 bowling rows across both innings. [Report](runs/live-2012-wickets.json) |
| `t20-2024-final-sixes` | Complete | 0 of 5 | 7 answers from 18 verified local batting rows. No research or alias inference was needed. [Report](runs/live-2024-sixes.json) |
| `ipl-2025-overseas-base` | Partial | 5 of 5 | Nebius timed out after Tavily returned evidence for the official totals. The report verified zero sold rows and produced zero answers. This run predates the per-call trace. [Report](runs/live-ipl-2025.json) |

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

1. Start at the known season URLs. Use basic search for gaps and look separately for the final sales ledger and the entry list with country and reserve price. Check the competition, season, and event date on each candidate page.
2. Use Tavily Extract for the sales pages and the official entry PDF. If the extracted evidence omits columns or rows, leave a gap in the report. Join sales to auction entries by verified player name or alias, and keep sale status, overseas classification, both INR prices, and provenance.
3. For this question, reconcile the overseas rows to the official 62, then filter for sold players with equal winning bids and reserve prices. If collecting the full sales ledger, also reconcile it to 182. The tests located sources and checked extraction quality. A complete player-by-player reconciliation is still pending.

The saved timeout report confirms `nebius_timeout`, five Tavily dispatches, zero recorded Tavily failures, and `official_totals_confirmed: true`. It contains no per-call trace, so the request sequence and the exact cause of the slow inference are unconfirmed. Reproduce with the current CLI and save a fresh report before changing the timeout or request budget.

### Tavily request budget

The verifier shares one hard cap across Tavily Search and Extract for every question. It defaults to **five Tavily requests per question** and counts failed requests against the cap. Use `--max-tavily-requests <n>` to override the limit. The JSON report records usage and any unresolved gaps.

Run `uv run python -m daily_cricket_facts verify --preset ipl-2025-overseas-base` to generate an auction report. The same command accepts any saved preset or `--criteria <file.json>` for structured input. Verified local evidence is read directly from the SQLite snapshot.

The raw responses are local research artifacts under the Git-ignored `runs/` directory.
