"""Run the three-mode comparison with `uv run python -m evaluation`."""

import json
from collections import Counter

from daily_cricket_facts import verification as verifier
from daily_cricket_facts.player_aliases import AliasVerdict, normalized
from daily_cricket_facts.tavily_tools import AUCTION_DOMAINS, MATCH_DOMAINS, TavilyTools

from .cases import AUCTION_SCOPE, Case, cases


MODES = ("local_only", "raw_parsing", "full_verifier")


class Replay:
    def __init__(self, case: Case):
        self.case = case
        self.calls = Counter()

    def search(self, query, **kwargs):
        self.calls["search"] += 1
        return {"results": [{"url": url} for url in self.case.pages]}

    def extract(self, urls, **kwargs):
        self.calls["extract"] += 1
        return {"results": [{"url": url, "raw_content": self.case.pages[url]} for url in urls]}

    def research(self, criteria, gaps, limit):
        domains = AUCTION_DOMAINS if criteria.event else MATCH_DOMAINS
        tools = TavilyTools(self, limit, domains)
        discovered = tools.tavily_search("Frozen case evidence")["results"]
        tools.tavily_extract([item["url"] for item in discovered])
        return self.case.proposals, tools, None

    def judge(self, pairs, examples):
        self.calls["aliases"] += 1
        return [AliasVerdict(pair_id=pair["pair_id"], verdict=self.case.verdicts.get(frozenset(pair["names"]), "uncertain"))
                for pair in pairs]

    def usage(self):
        # Replay operations never dispatch provider requests or accrue provider usage.
        return {
            "live_tavily_requests": 0, "live_nebius_calls": 0, "tavily_credits": 0, "nebius_tokens": 0,
            "total_estimated_usd": 0.0, "replayed_searches": self.calls["search"],
            "replayed_extracts": self.calls["extract"], "replayed_alias_calls": self.calls["aliases"],
        }


def raw_auction(proposals):
    entries = {normalized(entry.player): entry for entry in proposals.entries}
    facts = []
    for sale in proposals.sales:
        entry = entries.get(normalized(sale.player))
        bid = verifier.PRICE.fullmatch(sale.price.strip())
        reserve = verifier.PRICE.fullmatch(entry.reserve.strip()) if entry else None
        if not bid or not reserve:
            continue
        amount = verifier.rupees(bid)
        base = verifier.rupees(reserve)
        if amount is None or base is None:
            continue
        country = normalized(entry.country)
        facts.append({
            "scope": AUCTION_SCOPE, "player": sale.player, "country": country, "franchise": sale.franchise,
            "sale_price_inr": amount, "reserve_price_inr": base, "overseas": country != "india",
            "evidence": [sale.citation.model_dump(exclude_none=True), entry.citation.model_dump(exclude_none=True)],
        })
    return facts, len({normalized(row["player"]) for row in facts}) == 182


def raw_match(criteria, gaps, proposals, pages):
    facts, covered = [], set()
    for gap in gaps:
        for source in proposals.scorecards:
            if source.scope != gap["scope"] or source.url not in pages:
                continue
            tables = list(verifier.scorecard_rows(pages[source.url], gap, criteria.stat))
            if {table.innings for table in tables if table.rows} == {1, 2}:
                covered.add(gap["scope"])
            for table in tables:
                for row in table.rows:
                    team = row["team"]
                    if team is None and len(tables) == 2:
                        team = next(other.team for other in tables if other.innings != table.innings)
                    facts.append(row | {"team": team, "evidence": [{"url": source.url, "line": row["line"]}]})
    return facts, all(gap["scope"] in covered for gap in gaps)


def raw_report(case, replay):
    criteria, facts, gaps = verifier.load_snapshot(case.preset, case.criteria, verifier.DATA / "fixtures.sqlite")
    complete = not gaps
    if gaps:
        found = replay.search("Frozen case evidence")["results"]
        extracted = replay.extract([item["url"] for item in found])["results"]
        pages = {item["url"]: item["raw_content"].splitlines() for item in extracted}
        if criteria.event:
            extra, complete = raw_auction(case.proposals)
        else:
            extra, complete = raw_match(criteria, gaps, case.proposals, pages)
        facts.extend(extra)
    qualifying = qualifying_facts(facts, criteria.minimum)
    return {
        "facts": facts, "answers": sorted({row["player"] for row in qualifying}), "player_aliases": [],
        "coverage": "complete" if complete else "partial", "gaps": [] if complete else gaps,
        "criteria": criteria.model_dump(exclude_none=True),
    }


def qualifying_facts(facts, minimum):
    if minimum is None:
        return [row for row in facts if row["overseas"] and row["sale_price_inr"] == row["reserve_price_inr"]]
    return [row for row in facts if row["value"] >= minimum]


def ratio(numerator, denominator):
    return round(numerator / denominator, 6) if denominator else None


def scores(tp, fp, fn):
    return {"tp": tp, "fp": fp, "fn": fn, "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn)}


def score(case: Case, report: dict) -> dict:
    identities = {normalized(alias): normalized(name) for alias, name in case.aliases.items()}

    def identity(name):
        spelling = normalized(name)
        return identities.get(spelling, spelling)

    def key(row):
        if "stat" in row:
            return (row["scope"], row["innings"], normalized(row["team"] or ""),
                    identity(row["player"]), row["stat"], row["value"])
        return (row["scope"], identity(row["player"]), normalized(row["franchise"]), normalized(row["country"]),
                row["sale_price_inr"], row["reserve_price_inr"])

    gold = {key(row) for row in case.gold}
    supported, false_approvals = set(), set()
    for row in qualifying_facts(report["facts"], report["criteria"].get("minimum")):
        claim = key(row)
        urls = tuple(sorted({item["url"] for item in row["evidence"] if "url" in item}))
        inadmissible = case.invalid_urls.intersection(urls) or row["player"] in case.invalid_players
        if claim in gold and not inadmissible:
            supported.add(claim)
        else:
            false_approvals.add((claim, urls))

    answers = Counter(identity(player) for player in report["answers"])
    expected = {identity(row["player"]) for row in case.gold}
    covered = report["coverage"] == "complete"
    if report["criteria"].get("event"):
        fields = ("scope", "player", "franchise", "country", "sale_price_inr", "reserve_price_inr")
    else:
        fields = ("scope", "innings", "team", "player", "stat", "value")
    return {
        "facts": scores(len(supported), len(false_approvals), len(gold - supported)),
        "answers": scores(len(answers.keys() & expected), len(answers.keys() - expected), len(expected - answers.keys())),
        "answer_spellings": report["answers"],
        "false_approvals": [{"fact": dict(zip(fields, fact)), "urls": list(urls)} for fact, urls in sorted(false_approvals)],
        "duplicate_alias_answers": sum(count - 1 for count in answers.values()),
        "incorrect_alias_merges": sum(identity(row["alias"]) != identity(row["canonical_name"])
                                      for row in report["player_aliases"]),
        "alias_merges": len(report["player_aliases"]), "coverage": report["coverage"],
        "false_complete": covered and not case.complete, "missed_complete": case.complete and not covered,
        "gap_reasons": dict(sorted(Counter(gap["reason"] for gap in report["gaps"]).items())),
    }


def evaluate_case(case: Case) -> dict:
    modes = {}
    for mode in MODES:
        replay = Replay(case)
        if mode == "raw_parsing":
            report = raw_report(case, replay)
        elif mode == "full_verifier":
            report = verifier.verify(case.preset, case.criteria, limit=5, research_agent=replay.research, alias_judge=replay.judge)
        else:
            report = verifier.verify(case.preset, case.criteria, limit=0)
        modes[mode] = score(case, report) | {"usage": replay.usage()}
    return {"case": case.name, "description": case.description, "sources": case.sources,
            "expected_coverage": "complete" if case.complete else "partial", "modes": modes}


def summarize(results: list[dict]) -> dict:
    summary = {}
    for mode in MODES:
        rows = [case["modes"][mode] for case in results]
        summary[mode] = {
            category: scores(*(sum(row[category][metric] for row in rows) for metric in ("tp", "fp", "fn")))
            for category in ("facts", "answers")
        } | {
            "false_approvals": sum(len(row["false_approvals"]) for row in rows),
            "complete_cases": sum(row["coverage"] == "complete" for row in rows),
            **{key: sum(row[key] for row in rows) for key in (
                "false_complete", "missed_complete", "duplicate_alias_answers", "alias_merges", "incorrect_alias_merges",
            )},
            "usage": {key: sum(row["usage"][key] for row in rows) for key in rows[0]["usage"]},
        }
    return summary


def evaluate() -> dict:
    results = [evaluate_case(case) for case in cases()]
    return {"version": 1, "case_count": len(results), "summary": summarize(results), "cases": results}


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
