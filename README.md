# Daily Cricket fact verifier

The CLI checks which answers a Daily Cricket question can support. It starts with a local cricket snapshot, researches missing evidence, and produces a JSON report with verified answers and unresolved gaps.

## Setup

Use Python 3.11 or later and [uv](https://docs.astral.sh/uv/). From the project root, run the following in PowerShell.

```powershell
uv sync --locked
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

For live research, fill in `TAVILY_API_KEY`, `NEBIUS_API_KEY`, `NEBIUS_BASE_URL`, and a tool-capable `NEBIUS_MODEL` using [.env.example](.env.example). Keep `.env` private. The local-only 2024 sixes preset and the offline tests run without provider keys.

For optional LangSmith tracing, set `LANGSMITH_TRACING=true` and provide `LANGSMITH_API_KEY`. Set `LANGSMITH_PROJECT` to choose the trace project. Tracing is off by default.

## How verification works

1. **Local snapshot.** The verifier opens `data/fixtures.sqlite` read-only. The snapshot is built from `data/public_seed.json` and stores fixture metadata, verified batting rows, and presets. Bowling stats and auction data require research.
2. **Gap research.** One Deep Agent per question uses Nebius Token Factory through its OpenAI-compatible Chat Completions API. It generates Tavily searches and extracts only URLs returned by Search. Both tools share one hard request cap. For `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast`, the client sends `max_tokens=32768` and `reasoning_effort=low`.
3. **Evidence and player identity.** Python validates retrieved scorecards for both innings or checks auction sale and reserve records against their citations. It applies trusted aliases from `data/aliases_seed.json`. When researched match rows leave eligible identity pairs, one tool-free Nebius call judges them, and Python checks those verdicts for ambiguity. Local-only runs apply the seed aliases and skip adjudication.
4. **Report.** The CLI emits verified facts with provenance, distinct qualifying answers, unresolved gaps, alias decisions, and a Tavily call log. New evidence stays in the report. The snapshot remains read-only.

## CLI

Try a snapshot-only preset first. The CLI creates the report directory before verification.

```powershell
uv run python -m daily_cricket_facts verify --preset t20-2024-final-sixes --output runs/2024-sixes.json
uv run python -m daily_cricket_facts verify --help
uv run pytest
```

With Tavily and Nebius credentials configured, run a preset that requires research.

```powershell
uv run python -m daily_cricket_facts verify --preset t20-finals-35 --output runs/t20-finals-35.json
```

| Argument | Behavior |
| --- | --- |
| `--preset <key>` | Load one of the four presets listed below. |
| `--criteria <file.json>` | Load a custom question. Supply exactly one of `--preset` and `--criteria`. |
| `--output <file.json>` | Write JSON to a file and create missing parent directories before verification. Without it, the CLI writes JSON to stdout. Progress and errors go to stderr. The CLI protects the criteria, source data, code, tests, and designated docs and config files from overwrite. |
| `--max-tavily-requests <n>` | Set the shared Search and Extract cap. The default is five. Failures and retries count. Set it to zero for a snapshot-only check. |
| `--max-model-calls <n>` | Cap Nebius calls across research and alias adjudication. The default is 12. Failed calls count. Set it to zero to skip provider research. |

For match criteria, provide `competition`, `stage`, one `year` or a nonempty `years` array of distinct years, `stat` (`runs`, `sixes`, or `wickets`), and an inclusive integer `minimum`. Optional fields are `match_key` for a single year, `role` (`batter` for runs or sixes, `bowler` for wickets), and `aggregation` (`single innings`). This input asks for batters who scored more than 50 runs in the 2024 final.

```powershell
New-Item -ItemType Directory -Path runs -Force | Out-Null
@'
{
  "competition": "ICC Men's T20 World Cup",
  "stage": "Final",
  "year": 2024,
  "stat": "runs",
  "minimum": 51,
  "role": "batter",
  "aggregation": "single innings"
}
'@ | Set-Content -LiteralPath runs/example-2024-runs.json -Encoding utf8
uv run python -m daily_cricket_facts verify --criteria runs/example-2024-runs.json --output runs/example-2024-runs-report.json
```

The supported custom auction question uses the following fields.

```json
{
  "competition": "Indian Premier League",
  "event": "Player auction",
  "season": 2025,
  "player_category": "overseas",
  "auction_outcome": "sold",
  "price_condition": "sale price equals base price"
}
```

| Exit code | Meaning |
| ---: | --- |
| `0` | Complete coverage. `verify --help` also exits 0. |
| `1` | Invalid input or a CLI error, such as missing provider configuration, a protected output path, or a file error. |
| `2` | Partial coverage. The JSON report contains the verified answers and facts available so far, along with the remaining gaps. |

For partial results, read `gaps[].reason` for the coverage gap and `gaps[].research_stopped` when present. Examples include a reached Tavily budget, insufficient evidence, the agent step limit, a Nebius timeout, or `nebius_output_limit` when Nebius reports `finish_reason=length`. An empty answer list in a partial report leaves the question unresolved.

`model_call_limit` means the next Nebius call was blocked by the shared budget. The JSON `usage` block reports provider call counts, elapsed time, Tavily credits, and Nebius token counts. The cost estimate uses December 2026 USD list prices and amortizes Advanced Extract at two credits per five successful URLs. A local run costs zero. The estimate is `null` when a call's cost cannot be estimated or the configured model is unlisted.

## Offline comparison

From the repo root, run `uv run python -m evaluation` to print the replay results as JSON. The runner uses the committed SQLite snapshot and frozen fixtures. It makes zero live provider calls and requires no `.env` file.

The evaluation compares snapshot-only verification, raw parsing, and the full verifier. The raw mode uses the same match row parser, accepts auction proposals without citation checks, and does not resolve aliases. It marks coverage complete when it sees rows for both innings of each required match, or when it joins 182 distinct auction sales. The full mode uses recorded fixture inputs and scripted alias verdicts, including an uncertain verdict in a competing match.

Fact precision and recall score qualifying facts against the case labels and their evidence. Answer precision and recall score player identities. Extra spellings for the same identity, incorrect merges, unsupported facts, and false claims of complete coverage have separate counts. Summary precision and recall pool the case counts. A `null` ratio means its denominator was zero.

The cases mix source-attributed public records with deliberately altered and synthetic data. The 182-sale control is synthetic, and the public auction replay scores only the two included sale records. The JSON lists replay operations and reports zero live credits, tokens, and cost. [Offline evaluation summary](examples/offline-eval.json)

## Observed preset results

The December 6, 2026 submission pass used the default caps of five Tavily requests and 12 Nebius calls per question. Call counts can vary with the sources the agent finds. [Review packet and usage totals](examples/REVIEW.md)

| Preset | Question | Coverage | Answers | Tavily requests | Exit |
| --- | --- | --- | ---: | ---: | ---: |
| `t20-finals-35` | Batters with at least 35 runs in one innings across the nine selected Men's T20 World Cup finals | Complete | 21 | 2 | 0 |
| `t20-2012-final-wickets` | Bowlers with at least one wicket in the 2012 final | Complete | 8 | 2 | 0 |
| `t20-2024-final-sixes` | Batters with at least one six in the 2024 final | Complete | 7 | 0 | 0 |
| `ipl-2025-overseas-base` | Overseas players sold at base price in the IPL 2025 auction | Partial | 0 | 5 | 2 |

The live auction check confirmed the official totals of **182 sales, including 62 overseas sales**. The run spent its Tavily budget and verified zero player rows. The report keeps the auction open with `auction_not_reconciled` and `request_budget_reached`. [Full finals report](examples/t20-finals-35.json) · [Retrieval notes](RETRIEVAL_NOTES.md)
