"""Frozen replay inputs and independently specified qualifying facts."""

from dataclasses import dataclass, field, replace
from pathlib import Path

from daily_cricket_facts.verification import AuctionEntry, AuctionSale, Citation, MatchSource, Research


FINAL = "https://m.cricbuzz.com/live-cricket-scorecard/11180/sl-vs-wi-final-icc-world-t20-2012"
FINAL_SCOPE = "2012_t20_wc_final"
COMPETITION = "ICC Men's T20 World Cup"
RESULTS = "https://www.iplt20.com/auction/2025"
LEDGER = "https://cricarcade.com/ipl/auctions/2025"
ENTRIES = (
    "https://documents.iplt20.com/bcci/documents/"
    "1732248356511_TATA%20IPL%202025-%20Auction%20List%20with%20RTM%20-19.11.24.pdf"
)
AUCTION_SOURCES = (
    RESULTS, "https://www.gujarattitansipl.com/news/tata-ipl-2025-mega-auction---live-blog", ENTRIES,
)
AUCTION_PRESET = "ipl-2025-overseas-base"
AUCTION_SCOPE = "ipl-2025"
GT = "Gujarat Titans"


@dataclass(frozen=True)
class Case:
    name: str
    description: str
    gold: tuple[dict, ...]
    complete: bool
    preset: str | None = None
    criteria: dict | None = None
    sources: tuple[str, ...] = ()
    pages: dict[str, str] = field(default_factory=dict)
    proposals: Research = field(default_factory=Research)
    aliases: dict[str, str] = field(default_factory=dict)
    verdicts: dict[frozenset[str], str] = field(default_factory=dict)
    invalid_urls: frozenset[str] = frozenset()
    invalid_players: frozenset[str] = frozenset()


def match_gold(scope, innings, team, stat, players):
    return tuple(dict(scope=scope, innings=innings, team=team, stat=stat, player=name, value=value)
                 for name, value in players)


SIXES = match_gold("2024_t20_wc_final", 1, "India", "sixes", [("V Kohli", 2), ("AR Patel", 4), ("S Dube", 1)])
SIXES += match_gold("2024_t20_wc_final", 2, "South Africa", "sixes",
                    [("Q de Kock", 1), ("T Stubbs", 1), ("H Klaasen", 5), ("DA Miller", 1)])
RUNS = match_gold(FINAL_SCOPE, 1, "West Indies", "runs", [("Marlon Samuels", 78)])
WICKETS = match_gold(FINAL_SCOPE, 1, "Sri Lanka", "wickets",
                     [("Angelo Mathews", 1), ("Ajantha Mendis", 4), ("Akila Dananjaya", 1)])
WICKETS += match_gold(FINAL_SCOPE, 2, "West Indies", "wickets",
                      [("Samuel Badree", 1), ("Ravi Rampaul", 1), ("Marlon Samuels", 1),
                       ("Sunil Narine", 3), ("Daren Sammy", 2)])


def match_cases():
    card = (Path(__file__).parent / "fixtures" / "2012-final.txt").read_text(encoding="utf-8")
    runs = Case(
        "2012-final-runs", "Public scorecard with one batter at or above 35 runs.", RUNS, True,
        criteria=dict(competition=COMPETITION, stage="Final", year=2012, stat="runs", minimum=35),
        sources=(FINAL,), pages={FINAL: card}, proposals=Research(scorecards=[MatchSource(scope=FINAL_SCOPE, url=FINAL)]),
    )
    wickets = replace(runs, name="2012-final-wickets", description="Public bowling figures with two run-outs.",
                      gold=WICKETS, preset="t20-2012-final-wickets", criteria=None)
    yield Case("2024-final-sixes", "Verified batting and sixes in the committed snapshot.", SIXES, True,
               preset="t20-2024-final-sixes", sources=("data/public_seed.json",))
    yield runs
    yield wickets
    semi_url = FINAL.replace("-final-", "-semi-final-")
    yield replace(runs, name="wrong-stage", description="The right figures are attached to a semi-final label.",
                  complete=False, pages={semi_url: card.replace("2012 Final", "2012 Semi-final")},
                  proposals=Research(scorecards=[MatchSource(scope=FINAL_SCOPE, url=semi_url)]),
                  invalid_urls=frozenset({semi_url}))
    yield replace(runs, name="incomplete-card", description="The card omits a dismissed zero-run batter.", complete=False,
                  pages={FINAL: "\n".join(line for line in card.splitlines() if not line.startswith("| Johnson Charles |"))})
    variant_url = f"{FINAL}?offline-variant=extra-batter"
    variant = card.replace("| Extras | | 5 |", "| Extra Batter | not out | 45 | 30 | 0 | 0 |\n| Extras | | 5 |")
    yield replace(runs, name="incomplete-secondary", description="A second card adds a phantom qualifying batter.",
                  pages={FINAL: card, variant_url: variant}, proposals=Research(scorecards=[
                      *runs.proposals.scorecards, MatchSource(scope=FINAL_SCOPE, url=variant_url),
                  ]))
    yield replace(wickets, name="bowling-mismatch", description="Nine wickets credited in a six-wicket innings.",
                  complete=False, pages={FINAL: card.replace("| Ajantha Mendis | 4 | 4 |", "| Ajantha Mendis | 4 | 9 |")})


def alias_card(year: int, players: list[tuple[str, int]]) -> str:
    return "\n".join([
        f"# Offline Eval Cup Final {year}", "West Indies", "| Batting | Dismissal | R |",
        *(f"| {name} | bowled | {value} |" for name, value in players),
        "| Supporting Batter | not out | 2 |", "| Other Batter | not out | 1 |", "| Extras | | 0 |",
        f"| Total | 20 Ov | {sum(value for _, value in players) + 3}/{len(players)} |",
        "Sri Lanka", "| Batting | Dismissal | R |", "| First Chaser | not out | 10 |",
        "| Second Chaser | not out | 20 |", "| Extras | | 0 |", "| Total | 20 Ov | 30/0 |",
    ])


def alias_case(competing: bool) -> Case:
    def pair(left, right):
        return frozenset((left, right))

    observed = {2001: [("M Samuels", 40), ("Jon Mason", 39)], 2002: [("Marlon Samuels", 45), ("John Mason", 52)]}
    expected = {2001: [("Marlon Samuels", 40), ("Jon Mason", 39)], 2002: [("Marlon Samuels", 45), ("John Mason", 52)]}
    identities = {"M Samuels": "Marlon Samuels"}
    verdicts = {pair("M Samuels", "Marlon Samuels"): "same_player", pair("Jon Mason", "John Mason"): "different_players"}
    if competing:
        observed[2001].append(("A Clarke", 38))
        observed[2002].extend([("Alex Clarke", 51), ("Alec Clarke", 48)])
        expected[2001].append(("Alex Clarke", 38))
        expected[2002].extend([("Alex Clarke", 51), ("Alec Clarke", 48)])
        identities["A Clarke"] = "Alex Clarke"
        verdicts.update({pair("A Clarke", "Alex Clarke"): "same_player", pair("A Clarke", "Alec Clarke"): "uncertain"})
    prefix = "https://www.espncricinfo.com/offline-eval"
    pages = {f"{prefix}/{year}/final": alias_card(year, players) for year, players in observed.items()}
    return Case(
        "alias-competition" if competing else "alias-resolution",
        "Synthetic cross-final spellings with a correct alias and distinct names." if not competing else
        "Synthetic alias contest with one affirmative and one uncertain verdict for the same abbreviation.",
        tuple(fact for year, players in expected.items() for fact in match_gold(str(year), 1, "West Indies", "runs", players)),
        not competing, criteria=dict(competition="Offline Eval Cup", stage="Final", years=list(observed), stat="runs", minimum=35),
        pages=pages, aliases=identities, verdicts=verdicts,
        proposals=Research(scorecards=[MatchSource(scope=str(year), url=f"{prefix}/{year}/final") for year in observed]),
    )


def auction_gold(player: str, country: str, amount: int, franchise: str = GT) -> dict:
    return dict(scope=AUCTION_SCOPE, player=player, country=country, franchise=franchise,
                sale_price_inr=amount, reserve_price_inr=amount)


def auction_replay(players, ledger_url, entry_url, totals_url):
    ledger = ["# IPL 2025 Mega Auction", "## Every buy, by franchise", f"### {GT}"]
    entries = ["# IPL 2025 Auction entry list", "Name Country Reserve price (lakh)"]
    sales, reserves = [], []
    for name, country, bid, reserve in players:
        ledger.append(f"- {name} ₹{bid} lakh")
        entries.append(f"{name} {country} {reserve}")
        sales.append(AuctionSale(player=name, franchise=GT, price=f"{bid} lakh",
                                citation=Citation(url=ledger_url, line=len(ledger))))
        reserves.append(AuctionEntry(player=name, country=country, reserve=f"{reserve} lakh",
                                    citation=Citation(url=entry_url, line=len(entries))))
    return {ledger_url: "\n".join(ledger), entry_url: "\n".join(entries),
            totals_url: "# IPL 2025 Auction\nPlayers Sold\n182\nOverseas Players Sold\n62"}, Research(sales=sales, entries=reserves)


def auction_cases():
    players = [("Glenn Phillips", "New Zealand", 200, 200), ("Jos Buttler", "England", 1575, 200)]
    pages, proposals = auction_replay(players, LEDGER, ENTRIES, RESULTS)
    base = Case("public-auction-rows", "Two public purchases with equal-price and above-reserve controls.",
                (auction_gold("Glenn Phillips", "New Zealand", 20_000_000),), False,
                preset=AUCTION_PRESET, sources=AUCTION_SOURCES, pages=pages, proposals=proposals)
    yield base
    for name, description in (
        ("neighboring-citation", "An entry proposal borrows another player's country from an adjacent row."),
        ("bad-citation-range", "The sale cites a line beyond the end of the page."),
        ("unitless-sale", "The sale proposal omits its price unit."),
        ("unitless-reserve", "The reserve proposal omits its price unit."),
    ):
        changed = proposals.model_copy(deep=True)
        if name == "neighboring-citation":
            changed.entries[0].country = "England"
            changed.entries[0].citation.end_line = 4
        elif name == "bad-citation-range":
            changed.sales[0].citation.line = 99
        elif name == "unitless-sale":
            changed.sales[0].price = "20000000"
        else:
            changed.entries[0].reserve = "20000000"
        yield replace(base, name=name, description=description, proposals=changed,
                      invalid_players=frozenset({"Glenn Phillips"}))

    synthetic = [(f"Evaluation Player {i:03}", "England" if i <= 62 else "India", 40 if i in (1, 62) else 50, 40)
                 for i in range(1, 183)]
    ledger = f"{LEDGER}/offline-eval"
    entries = "https://documents.iplt20.com/offline-eval/auction/2025/entries"
    totals = f"{RESULTS}/offline-eval"
    pages, proposals = auction_replay(synthetic, ledger, entries, totals)
    gold = tuple(auction_gold(f"Evaluation Player {i:03}", "England", 4_000_000) for i in (1, 62))
    complete = Case("auction-ledger-complete", "Synthetic ledger with 182 sales, including 62 overseas sales.", gold, True,
                    preset=AUCTION_PRESET, pages=pages, proposals=proposals)
    yield complete
    broken = pages | {entries: pages[entries].replace("Evaluation Player 001 England 40", "Missing entry")}
    yield replace(complete, name="auction-ledger-missing-entry", description="Synthetic ledger with one cited reserve row missing.",
                  complete=False, pages=broken, invalid_players=frozenset({"Evaluation Player 001"}))


def cases():
    yield from match_cases()
    yield alias_case(competing=False)
    yield alias_case(competing=True)
    yield from auction_cases()
