# Daily Cricket Fact Verifier

Daily Cricket scores correct trivia answers by rarity, which depends on knowing the full qualifying set. This read-only CLI proof of concept checks the game's local SQLite facts snapshot first, routes missing match or auction gaps to a bounded Nebius and Tavily research agent, verifies every fact in plain Python, and emits an auditable JSON report for owner review.

> **New to this project?** For a detailed explanation of the Daily Cricket rarity problem, why both Tavily and Nebius are needed, our verification guardrails, and how this system improves on Tavily's starter agent, read the [Technical Statement](TECHNICAL_STATEMENT.md).
>
> Quick links: [Technical Statement](TECHNICAL_STATEMENT.md) · [Submission Review Packet](examples/REVIEW.md) · [Retrieval Notes](RETRIEVAL_NOTES.md)

## Step-by-Step: Clone and Run

Use Python 3.11 or later and [uv](https://docs.astral.sh/uv/).

### Step 1: Clone the repository

```bash
git clone https://github.com/SherlockkOms/daily-cricket-fact-verifier.git
cd daily-cricket-fact-verifier
```

### Step 2: Run offline verification (Zero API keys required)

Sync the locked environment, run all 95 unit tests, reproduce the 16-case offline evaluation, and run a local-only preset at `$0.00` provider cost:

```bash
uv sync --locked
uv run pytest
uv run python -m evaluation
uv run python -m daily_cricket_facts verify --preset t20-2024-final-sixes --output runs/2024-sixes.json
```

The CLI automatically creates missing parent directories (such as `runs/`) before verification and leaves `data/fixtures.sqlite` untouched.

### Step 3: Configure API keys for live research (Optional)

To run presets that research missing web evidence, create a local `.env` file from [.env.example](.env.example):

**PowerShell (Windows):**

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

**Bash / Zsh (macOS / Linux):**

```bash
[ -f .env ] || cp .env.example .env
```

Open `.env` and fill in `TAVILY_API_KEY`, `NEBIUS_API_KEY`, `NEBIUS_BASE_URL`, and a tool-capable `NEBIUS_MODEL`. Keep `.env` private and out of version control.

For optional LangSmith tracing, set `LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`, and `LANGSMITH_PROJECT`. Tracing is off by default.

**Sample public LangSmith traces (available for 14 days under LangSmith base retention)** from the December 6, 2026 submission pass:

- [`t20-finals-35`](https://smith.langchain.com/public/322cbfc9-851f-4ea9-a833-43064984fbfd/r/01a24d96-6d20-77f2-a793-395605a6ca59?start_time=2026-12-06T23%3A00%3A33.696486Z) (complete multi-year batting run)
- [`t20-2012-final-wickets`](https://smith.langchain.com/public/557ccbe9-eef9-4cf3-a728-e5229195d7fa/r/01a24d96-9e24-720f-8d84-16d6daf044d9?start_time=2026-12-06T23%3A00%3A46.242182Z) (complete bowling run)
- [`ipl-2025-overseas-base`](https://smith.langchain.com/public/79d24331-7184-4463-9525-c423d20141b5/r/01a24d96-c583-77d0-8331-4f8067306c43?start_time=2026-12-06T23%3A00%3A56.322293Z) (bounded partial auction run)

### Step 4: Run a live research preset

```bash
uv run python -m daily_cricket_facts verify --preset t20-finals-35 --output runs/t20-finals-35.json
uv run python -m daily_cricket_facts verify --help
```

## How Verification Works

![Daily Cricket Fact Verifier Architecture](architecture_diagram.png)

1. **Local read-only snapshot.** The verifier opens `data/fixtures.sqlite` (built from `data/public_seed.json`) in read-only mode. The snapshot stores fixture metadata, presets, and verified batting rows. For this POC, bowling stats and IPL 2025 auction rows are intentionally omitted to test gap research from scratch.
2. **Category-routed gap research.** When local gaps exist, the verifier routes them by question category (match scorecards vs. IPL 2025 auction) to a single bounded Deep Agent using Nebius Token Factory through its OpenAI-compatible Chat Completions API. It runs domain-restricted Tavily Search for URL discovery and Tavily Extract (`extract_depth="advanced"`) strictly on discovered URLs. For `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast`, the client sends `max_tokens=32768` and `reasoning_effort=low`. Both providers share tunable per-question caps (default `5` Tavily requests and `12` Nebius calls, calibrated for starter/trial credit allowances).
3. **Deterministic verification and guarded aliases.** Plain Python validates retrieved scorecards across both innings (fixture identity, runs/extras/dismissals, bowling balls/wickets/run-outs) or checks auction sales and reserve entries against line-anchored citations and explicit INR units. Known aliases from `data/aliases_seed.json` apply locally. When researched match rows leave eligible identity pairs, one tool-free Nebius call judges them and Python checks those verdicts for ambiguity. Local-only runs apply seed aliases and skip adjudication.
4. **Auditable report and owner review.** The CLI emits verified facts with provenance, distinct qualifying answers, unresolved gaps, alias decisions, provider call logs, and estimated cost. New evidence stays in the report and never mutates SQLite; data owners review and promote rows separately. See [Owner review and promotion](TECHNICAL_STATEMENT.md#owner-review-and-promotion) in the Technical Statement for the full workflow.

## CLI Reference

| Argument | Behavior |
| --- | --- |
| `--preset <key>` | Load one of the four presets listed below. |
| `--criteria <file.json>` | Load a custom question. Supply exactly one of `--preset` and `--criteria`. |
| `--output <file.json>` | Write JSON to a file and create missing parent directories before verification. Without it, the CLI writes JSON to stdout. Progress and errors go to stderr. The CLI protects the criteria file, source data, code, tests, evaluation fixtures, submission examples, and designated docs and config files from overwrite. |
| `--max-tavily-requests <n>` | Set the shared Search and Extract cap. Default is `5`. Failures and retries count. Set to `0` for a snapshot-only check. |
| `--max-model-calls <n>` | Cap Nebius calls across research and alias adjudication. Default is `12`. Failed calls count. Set to `0` to skip provider research. |

### Custom Criteria Examples

For match criteria, provide `competition`, `stage`, one `year` or a nonempty `years` array of distinct years, `stat` (`runs`, `sixes`, or `wickets`), and an inclusive integer `minimum`. Optional fields are `match_key` for a single year, `role` (`batter` for runs or sixes, `bowler` for wickets), and `aggregation` (`single innings`). The example below asks for batters who scored more than 50 runs in the 2024 final (covered locally at `$0.00` cost):

**PowerShell (Windows):**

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

**Bash / Zsh (macOS / Linux):**

```bash
mkdir -p runs
cat <<'EOF' > runs/example-2024-runs.json
{
  "competition": "ICC Men's T20 World Cup",
  "stage": "Final",
  "year": 2024,
  "stat": "runs",
  "minimum": 51,
  "role": "batter",
  "aggregation": "single innings"
}
EOF
uv run python -m daily_cricket_facts verify --criteria runs/example-2024-runs.json --output runs/example-2024-runs-report.json
```

The supported custom auction question uses the following fields:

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

### Exit Codes, Stop Reasons, and Usage Telemetry

| Exit code | Meaning |
| ---: | --- |
| `0` | Complete coverage. `verify --help` also exits `0`. |
| `1` | Invalid input or a CLI error, such as missing provider configuration, a protected output path, or a file error. |
| `2` | Partial coverage. The JSON report contains the verified answers and facts available so far, along with the remaining gaps. |

For partial results, inspect `gaps[].reason` for the coverage gap and `gaps[].research_stopped` when present. Stop reasons include `request_budget_reached`, `model_call_limit`, `agent_step_limit`, `nebius_timeout`, and `nebius_output_limit` (when Nebius reports `finish_reason=length`). An empty answer list in a partial report leaves the question unresolved.

The JSON `usage` block reports provider call counts, elapsed time, Tavily credits, and Nebius token counts (including cached input and reasoning tokens). Cost estimates use December 2026 USD list prices and amortize Advanced Extract at 2 credits per 5 successful URLs while retaining Tavily's reported credits separately. A local run costs `$0.00`. The estimate is `null` when a call's cost cannot be determined or the configured model is unlisted.

## Offline Comparison

Run `uv run python -m evaluation` from the repository root to print the 16-case replay results as JSON. The runner uses the committed SQLite snapshot and frozen fixtures with zero live provider calls and no `.env` file.

| Mode | Fact Precision | Fact Recall | Answer Precision | Answer Recall | False Approvals | False Complete Cases |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **SQLite only** | 100% | 14.9% | 100% | 15.9% | 0 | 0 |
| **Raw parsing** | 83.3% | 85.1% | 97.8% | 100% | 8 | 5 |
| **Full verifier** | 100% | 80.9% | 100% | 79.5% | 0 | 0 |

The supplied replay inputs required abstention on nine of the 47 labeled facts because of corrupted scorecards, wrong-stage pages, or invalid auction proposals. The full verifier recovered all **38 of 47 facts (80.9%)** that were verifiable in this replay, eliminated all 8 false approvals and all 5 false complete cases, and cost **$0.00**.

The raw mode uses the same match row parser, accepts auction proposals without citation checks, and does not resolve aliases. The full mode uses recorded fixture inputs and scripted alias verdicts, including an uncertain verdict in a competing match. The cases mix source-attributed public records with deliberately altered and synthetic data (the 182-sale control is synthetic, and the public auction replay scores only the two included sale records). [Offline evaluation summary](examples/offline-eval.json)

## Observed Live Preset Results

The December 6, 2026 submission pass completed three of four presets for an estimated **$0.11877** combined using the default caps of `5` Tavily requests and `12` Nebius calls per question. Call counts can vary with the sources the agent discovers. [Review packet and usage totals](examples/REVIEW.md)

| Preset | Question | Coverage | Answers | Tavily requests | Nebius calls | Estimated USD | Exit |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `t20-finals-35` | Batters with at least 35 runs in one innings across the nine selected Men's T20 World Cup finals | Complete | 21 | 2 | 6 | $0.02126 | 0 |
| `t20-2012-final-wickets` | Bowlers with at least one wicket in the 2012 final | Complete | 8 | 2 | 3 | $0.01707 | 0 |
| `t20-2024-final-sixes` | Batters with at least one six in the 2024 final | Complete | 7 | 0 | 0 | $0.00000 | 0 |
| `ipl-2025-overseas-base` | Overseas players sold at base price in the IPL 2025 auction | Partial | 0 | 5 | 5 | $0.08044 | 2 |

The live auction check confirmed the official totals of **182 sales, including 62 overseas sales**, spent its Tavily budget, and verified zero player rows. The report keeps the auction open with `auction_not_reconciled` and `request_budget_reached`. [Full finals report](examples/t20-finals-35.json) · [Retrieval notes](RETRIEVAL_NOTES.md)

## Repository Layout

* `daily_cricket_facts/`: Core package (`__main__.py` CLI and output guards, `verification.py` SQLite and scorecard/auction validators, `agent.py` Nebius Deep Agent and prompts, `tavily_tools.py` Search/Extract tools and shared request cap, `player_aliases.py` alias guardrails, `usage.py` provider telemetry and cost estimation).
* `data/`: Read-only `fixtures.sqlite` snapshot, `public_seed.json`, `aliases_seed.json`, and `build_fixtures.py`.
* `evaluation/`: Frozen 16-case offline replay harness (`uv run python -m evaluation`).
* `examples/`: Committed submission review packet (`REVIEW.md`), offline evaluation JSON (`offline-eval.json`), and full live finals report (`t20-finals-35.json`).
* `tests/`: 95 unit and regression tests (`uv run pytest`) with stubbed providers.
* `TECHNICAL_STATEMENT.md`, `RETRIEVAL_NOTES.md`, `architecture_diagram.png`: Technical write-up, retrieval experiment log, and system architecture diagram.