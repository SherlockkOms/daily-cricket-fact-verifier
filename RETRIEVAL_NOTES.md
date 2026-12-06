# Cricket fact retrieval notes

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
2. If extraction misses columns or rows, use a published download or the rendered team tables. Join sales to auction entries by player ID where available, otherwise by a verified player name or alias. Keep sale status, overseas classification, both INR prices, and provenance for each row.
3. For this question, reconcile the overseas rows to the official 62, then filter for sold players with equal winning bids and reserve prices. If collecting the full sales ledger, also reconcile it to 182. The tests located sources and checked extraction quality. A complete player-by-player reconciliation is still pending.

### Tavily request budget

Enforce a shared, configurable request cap per auction question in the tool wrapper. Count each dispatched search or extract call, including failed calls and retries. Check the remaining budget before dispatch so repeated queries or SDK retries cannot run past the cap. Prefer known season URLs, deduplicate candidate pages, and avoid rerunning an equivalent query. Stop once coverage is verified, the remaining sources cannot fill a gap, or the budget runs out. Report the remaining missing fields or rows and the reason research stopped.

A starting POC limit to test is **five Tavily requests per auction question**. Tune it against replayed cases for coverage and cost before treating it as a default. No budget is enforced yet because the research agent has not been built.

The raw responses are local research artifacts under the Git-ignored `runs/` directory.
