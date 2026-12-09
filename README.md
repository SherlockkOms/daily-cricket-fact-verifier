# Daily Cricket Fact Verifier

This CLI checks a local SQLite snapshot for answers to Daily Cricket match and auction questions. It researches missing evidence with Tavily and Nebius, verifies facts in Python, and writes a JSON report with citations and open gaps.

See the [Technical Statement](TECHNICAL_STATEMENT.md) for the Daily Cricket rarity problem, verification guardrails, offline evaluation, and the workflow for owners to approve and promote facts.

## Architecture

![Daily Cricket Fact Verifier Architecture](architecture_diagram.png)

## Quick Start

**No API keys required.** Use Python 3.11 or later and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/SherlockkOms/daily-cricket-fact-verifier.git
cd daily-cricket-fact-verifier
uv sync --locked
uv run pytest
uv run python -m evaluation
uv run python -m daily_cricket_facts verify --preset t20-2024-final-sixes --output runs/2024-sixes.json
```

**Live research (optional).** Copy [`.env.example`](.env.example) to `.env` and fill in `TAVILY_API_KEY`, `NEBIUS_API_KEY`, `NEBIUS_BASE_URL`, and `NEBIUS_MODEL`.

```bash
uv run python -m daily_cricket_facts verify --preset t20-finals-35 --output runs/t20-finals-35.json
```

**LangSmith tracing (optional).** Tracing is off by default, so set `LANGSMITH_TRACING=true` and configure `LANGSMITH_API_KEY` and `LANGSMITH_PROJECT` to enable it.

**Sample public LangSmith traces (available for 14 days under LangSmith base retention)** from the December 6, 2026 submission pass:

- [`t20-finals-35`](https://smith.langchain.com/public/322cbfc9-851f-4ea9-a833-43064984fbfd/r/01a24d96-6d20-77f2-a793-395605a6ca59?start_time=2026-12-06T23%3A00%3A33.696486Z) (complete multi-year batting run)
- [`t20-2012-final-wickets`](https://smith.langchain.com/public/557ccbe9-eef9-4cf3-a728-e5229195d7fa/r/01a24d96-9e24-720f-8d84-16d6daf044d9?start_time=2026-12-06T23%3A00%3A46.242182Z) (complete bowling run)
- [`ipl-2025-overseas-base`](https://smith.langchain.com/public/79d24331-7184-4463-9525-c423d20141b5/r/01a24d96-c583-77d0-8331-4f8067306c43?start_time=2026-12-06T23%3A00%3A56.322293Z) (bounded partial auction run)

## Presets & Observed Results

The December 6, 2026 submission pass cost an estimated **$0.11877** across four presets.

| Preset | Coverage | Answers | Tavily / Nebius Calls | Est. USD | Exit |
| --- | --- | ---: | ---: | ---: | ---: |
| `t20-finals-35` | Complete | 21 | 2 / 6 | $0.02126 | 0 |
| `t20-2012-final-wickets` | Complete | 8 | 2 / 3 | $0.01707 | 0 |
| `t20-2024-final-sixes` | Complete | 7 | 0 / 0 | $0.00000 | 0 |
| `ipl-2025-overseas-base` | Partial | 0 | 5 / 5 | $0.08044 | 2 |

The IPL run confirmed the official totals of **182 sold and 62 overseas**, then stopped with partial coverage (exit `2`).

- The 16-case offline replay (`uv run python -m evaluation`, `$0.00`) recovered all **38 verifiable facts** out of 47 labeled facts, with **100% fact precision** and **0 false approvals** (8 in raw parsing).

## CLI Reference

| Flag | Behavior |
| --- | --- |
| `--preset <key>` | Load a preset. Supply exactly one of `--preset` and `--criteria`. |
| `--criteria <file.json>` | Load a custom question. |
| `--output <file.json>` | Create parent directories as needed and write JSON to a file. Default is stdout, with progress and errors on stderr. |
| `--max-tavily-requests <n>` | Cap Search and Extract together, including failures and retries. Default is `5`. Set `0` to use the snapshot only. |
| `--max-model-calls <n>` | Cap Nebius calls across research and alias checks, including failures. Default is `12`. Set `0` to skip provider research. |

- **Exit codes.** `0` complete, `2` partial, `1` error. Check `gaps` for missing evidence and any research stop reason.
- **Usage.** The JSON `usage` block records provider calls, latency, Tavily credits, Nebius tokens, and estimated USD. Local runs cost `$0.00`. Unavailable estimates are `null`.

<details><summary>Custom criteria JSON examples</summary>

Save either example as `question.json` and run `uv run python -m daily_cricket_facts verify --criteria question.json`.

**Match** (2024 final batters scoring at least 51 runs)

```json
{
  "competition": "ICC Men's T20 World Cup",
  "stage": "Final",
  "year": 2024,
  "stat": "runs",
  "minimum": 51,
  "role": "batter",
  "aggregation": "single innings"
}
```

**Auction** (overseas players sold at base price)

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

</details>

## Repository Layout

- `daily_cricket_facts/`: CLI, provider tools, evidence checks, aliases, and usage tracking.
- `data/`: SQLite snapshot, public seeds, and snapshot builder.
- `evaluation/`: Frozen fixtures and the offline replay runner.
- `examples/`: Review packet, evaluation JSON, and full live finals report.
- `tests/`: Offline unit and regression tests.
- `TECHNICAL_STATEMENT.md`, `RETRIEVAL_NOTES.md`, `architecture_diagram.png`: Design, retrieval experiments, and architecture.
