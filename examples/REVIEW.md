# Daily Cricket verifier review packet

The verifier reads the SQLite snapshot, checks public evidence for missing statistics, and reports verified answers alongside unresolved gaps. The offline comparison shows what the evidence and identity checks contribute. The live run shows how those checks behave with actual provider responses.

## Offline comparison

Run `uv sync --locked` from the repository root, then run `uv run python -m evaluation`. The 16 frozen cases cover public scorecards, representative public auction purchases, synthetic auction totals and alias cases, and deliberately invalid evidence. The replay uses zero live provider calls and costs $0.00.

| Mode | Fact precision | Fact recall | Answer precision | Answer recall | False approvals | False complete cases |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| SQLite only | 100% | 14.9% | 100% | 15.9% | 0 | 0 |
| Raw parsing | 83.3% | 85.1% | 97.8% | 100% | 8 | 5 |
| Full verifier | 100% | 80.9% | 100% | 79.5% | 0 | 0 |

Raw parsing accepted the right player from wrong-stage evidence and accepted auction proposals with weak citations or missing units. The full verifier declined those claims, which lowered recall on the deliberately incomplete inputs. Alias adjudication reduced duplicate answers from three to one. The remaining duplicate appears in a synthetic case where competing verdicts leave an identity gap. [Offline evaluation summary](offline-eval.json)

## Live preset results

The December 6, 2026 pass used the default limits of five Tavily requests and 12 Nebius calls per question. The estimates use the December 2026 rate card, including amortized Tavily Extract credits and cached Nebius input prices. The four runs cost an estimated **$0.11877** in total.

| Preset | Coverage | Answers | Facts | Tavily requests | Nebius calls | Estimated USD | Exit |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `t20-finals-35` | Complete | 21 | 137 | 2 | 6 | $0.02126 | 0 |
| `t20-2012-final-wickets` | Complete | 8 | 12 | 2 | 3 | $0.01707 | 0 |
| `t20-2024-final-sixes` | Complete | 7 | 18 | 0 | 0 | $0.00000 | 0 |
| `ipl-2025-overseas-base` | Partial | 0 | 0 | 5 | 5 | $0.08044 | 2 |

The multi-year finals run resolved 12 aliases in one adjudication call. Its complete CLI report includes fact citations, the Tavily call log, and per-call provider usage. [Full finals report](t20-finals-35.json)

The auction run confirmed the official totals of 182 sales and 62 overseas sales. It reached `request_budget_reached` with zero verified sales and left `auction_not_reconciled` open. The answer list is therefore unresolved. [Official IPL auction results](https://www.iplt20.com/auction/2025)

## Reproduce a preset

With provider credentials configured, run `uv run python -m daily_cricket_facts verify --preset t20-finals-35`. The 2024 sixes preset runs from the snapshot without credentials. [Setup and CLI reference](../README.md) · [Retrieval notes](../RETRIEVAL_NOTES.md)
