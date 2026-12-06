import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from daily_cricket_facts import __main__, verification
from daily_cricket_facts.player_aliases import AliasVerdict, resolve_match_aliases
from daily_cricket_facts.tavily_tools import (
    AUCTION_DOMAINS,
    IPL_ENTRIES,
    IPL_LEDGER,
    IPL_RESULTS,
    MATCH_DOMAINS,
    TavilyTools,
)
from daily_cricket_facts.verification import (
    AuctionEntry,
    AuctionSale,
    Citation,
    MatchSource,
    Research,
)


SCORECARD = "https://www.espncricinfo.com/test/icc-world-twenty20-2012/final"
SCOPE = "2012_t20_wc_final"
MATCH_QUERY = "ICC World Twenty20 2012 final Sri Lanka West Indies full scorecard"
CARD = """# Final, October 07, 2012, ICC World Twenty20
West Indies (20 ovs maximum)
| Batting | | R | B | 4s | 6s |
| Johnson Charles | b Mathews | 0 | 5 | 0 | 0 |
| Marlon Samuels | not out | 78 | 56 | 3 | 6 |
| Daren Sammy | not out | 26 | 15 | 3 | 0 |
| Extras | | 5 |
| Total | 20 Ov | 109/1 |
| Fall of wickets 1-0 (Johnson Charles) |
| Bowling | O | R | W |
| Angelo Mathews | 20 | 104 | 1 |

Sri Lanka (T: 110)
| Batting | | R | B | 4s | 6s |
| Mahela Jayawardene | b Narine | 33 | 36 | 2 | 0 |
| Kumar Sangakkara | not out | 22 | 26 | 2 | 0 |
| Angelo Mathews | not out | 1 | 5 | 0 | 0 |
| Extras | | 3 |
| Total | 20 Ov | 59/1 |
| Fall of wickets 1-40 (Mahela Jayawardene) |
| Bowling | O | R | W |
| Sunil Narine | 20 | 56 | 1 |"""


class StubTavily:
    def __init__(self, pages=None, search_results=None):
        self.pages = pages or {}
        self.search_results = search_results or {}
        self.calls = []

    def search(self, query, **kwargs):
        self.calls.append(("search", query))
        if query in self.search_results:
            return {"results": [{"url": url} for url in self.search_results[query]]}
        raise TimeoutError

    def extract(self, urls, **kwargs):
        self.calls.append(("extract", urls))
        return {"results": [
            {"url": url, "raw_content": self.pages[url]} for url in urls if url in self.pages
        ]}


def approve_aliases(pairs, examples):
    return [AliasVerdict(pair_id=pair["pair_id"], verdict="same_player") for pair in pairs]


def cli_report(monkeypatch, capsys, preset, agent, *args, judge=approve_aliases):
    from daily_cricket_facts import agent as provider

    monkeypatch.setattr(provider, "research", agent)
    monkeypatch.setattr(provider, "resolve_player_aliases", judge)
    status = __main__.main(["verify", "--preset", preset, *args])
    return status, json.loads(capsys.readouterr().out)


def test_verified_snapshot_needs_no_providers(monkeypatch, capsys):
    snapshot = verification.DATA / "fixtures.sqlite"
    original = hashlib.sha256(snapshot.read_bytes()).digest()

    def unexpected(*args, **kwargs):
        pytest.fail("A verified preset should not call either provider")

    status, report = cli_report(monkeypatch, capsys, "t20-2024-final-sixes", unexpected, judge=unexpected)
    assert status == 0
    assert report["coverage"] == "complete"
    assert report["tavily"]["used"] == 0
    assert report["tavily"]["calls"] == []
    assert "V Kohli" in report["answers"]
    assert all(fact["evidence"][0]["table"] == "batting_rows" for fact in report["facts"])
    assert hashlib.sha256(snapshot.read_bytes()).digest() == original


def stub_match(card, *other_cards):
    def research(criteria, gaps, limit, *, progress=None):
        assert [gap["scope"] for gap in gaps] == [SCOPE]
        pages = {SCORECARD: card}
        pages.update({f"{SCORECARD}/{index}": text for index, text in enumerate(other_cards)})
        client = StubTavily(pages, {MATCH_QUERY: list(pages)})
        tools = TavilyTools(client, limit, MATCH_DOMAINS, progress=progress)
        discovered = tools.tavily_search(MATCH_QUERY)["results"]
        tools.tavily_extract([item["url"] for item in discovered])
        return Research(scorecards=[MatchSource(scope=SCOPE, url=SCORECARD)]), tools, None
    return research


def test_multi_year_researches_only_missing_fixture(monkeypatch, capsys):
    status, report = cli_report(monkeypatch, capsys, "t20-finals-35", stub_match(CARD))
    assert status == 0
    assert report["tavily"] == {"used": 2, "limit": 5, "failed": 0, "calls": [
        {"type": "search", "query": MATCH_QUERY, "result_count": 1, "returned_urls": [SCORECARD], "failed_urls": []},
        {"type": "extract", "urls": [SCORECARD], "result_count": 1, "returned_urls": [SCORECARD], "failed_urls": []},
    ]}
    recovered = [fact for fact in report["facts"] if fact["scope"] == SCOPE]
    assert {fact["innings"] for fact in recovered} == {1, 2}
    assert [(f["player"], f["value"]) for f in recovered if f["value"] >= 35] == [("Marlon Samuels", 78)]
    assert all(fact["evidence"][0]["url"] == SCORECARD for fact in recovered)


def test_bowling_needs_its_own_evidence(monkeypatch, capsys):
    status, report = cli_report(monkeypatch, capsys, "t20-2012-final-wickets", stub_match(CARD))
    assert status == 0
    assert report["answers"] == ["Angelo Mathews", "Sunil Narine"]
    truncated = CARD.split("| Bowling")[0]
    status, report = cli_report(monkeypatch, capsys, "t20-2012-final-wickets", stub_match(truncated))
    assert status == 2
    assert report["answers"] == []
    assert report["gaps"][0]["reason"] == "incomplete_scorecard"


def test_truncated_or_conflicting_evidence_keeps_verified_answers(monkeypatch, capsys):
    truncated = CARD.replace("| Johnson Charles | b Mathews | 0 | 5 | 0 | 0 |", "")
    status, report = cli_report(monkeypatch, capsys, "t20-finals-35", stub_match(truncated))
    assert status == 2
    assert "Marlon Samuels" in report["answers"]
    conflict = CARD.replace("78 | 56", "79 | 56").replace("109/1", "110/1")
    status, report = cli_report(monkeypatch, capsys, "t20-finals-35", stub_match(CARD, conflict))
    assert status == 2
    assert report["gaps"][0]["reason"] == "conflicting_scorecards"
    assert "Marlon Samuels" not in report["answers"]
    assert report["answers"]
    assert report["tavily"]["calls"][-1]["verification_rejections"] == {
        SCORECARD: ["conflicting_scorecards"],
        f"{SCORECARD}/0": ["conflicting_scorecards"],
    }


def test_call_log_explains_rejected_scorecard(monkeypatch, capsys):
    wrong_fixture = CARD.replace("October 07, 2012", "October 06, 2012")
    status, report = cli_report(monkeypatch, capsys, "t20-finals-35", stub_match(CARD, wrong_fixture))
    assert status == 0
    assert report["tavily"]["calls"][-1]["verification_rejections"] == {
        f"{SCORECARD}/0": ["scorecard_fixture_mismatch"],
    }


DESKTOP_CRICBUZZ = (
    "Sri Lanka vs West Indies, Final, ICC World T20 2012 - Scorecard Date & Time: Info "
    "WI West Indies 109-1 (20 Ov) Batter R B 4s 6s SR "
    "Johnson Charles View match performance View profile b Mathews 0 5 0 0 0.00 "
    "Marlon Samuels View match performance View profile not out 78 56 3 6 139.29 "
    "Daren Sammy View match performance View profile not out 26 15 3 0 173.33 "
    "Extras 5 (b 0, lb 2, w 3) Total 109-1 (20 Overs) "
    "Bowler O M R W NB WD ECO Angelo Mathews View match performance View profile 20 0 104 1 0 0 5.20 "
    "Fall of Wickets SL Sri Lanka 59-1 (20 Ov) Batter R B 4s 6s SR "
    "Mahela Jayawardene View match performance View profile b Narine 33 36 2 0 91.67 "
    "Kumar Sangakkara View match performance View profile not out 22 26 2 0 84.62 "
    "Angelo Mathews View match performance View profile not out 1 5 0 0 20.00 "
    "Extras 3 (lb 2, nb 1) Total 59-1 (20 Overs) "
    "Bowler O M R W NB WD ECO Sunil Narine View match performance View profile 20 0 56 1 0 0 2.80 "
    "Fall of Wickets INFO Match SL vs WI Final ICC World T20 2012 "
    "Series ICC World T20 2012 Date Sunday, October 7 Time 7:00 PM LOCAL"
)


def test_cricbuzz_desktop_preserves_facts_from_inline_scorecard():
    url = "https://www.cricbuzz.com/live-cricket-scorecard/test/final-icc-world-t20-2012"
    for preset, expected in [("t20-finals-35", 6), ("t20-2012-final-wickets", 2)]:
        criteria, _, gaps = verification.load_snapshot(preset, None, verification.DATA / "fixtures.sqlite")
        facts, remaining, issues = verification.match_facts(criteria, gaps, [], {url: [DESKTOP_CRICBUZZ]}, str)
        assert len(facts) == expected
        assert remaining == []
        assert issues == {}
        assert all(fact["evidence"] == [
            {"url": url, "line": 1, "source_player_name": fact["player"]}
        ] for fact in facts)
    wrong_date = DESKTOP_CRICBUZZ.replace("October 7", "October 6")
    facts, _, issues = verification.match_facts(criteria, gaps, [], {url: [wrong_date]}, str)
    assert not facts
    assert issues[url] == {"scorecard_fixture_mismatch"}


def test_cricbuzz_mobile_restores_stacked_tables():
    url = "https://m.cricbuzz.com/live-cricket-scorecard/test/final-icc-world-t20-2012"
    lines = ["# Sri Lanka vs West Indies, Final, ICC World T20 2012 - Scorecard", "Date & Time:Sunday, Oct 7"]
    for team, score, rows, extras in [
        ("West Indies", "109-1", [
            ("Johnson Charles", "b Mathews", 0, 5, 0, 0, "0.00"),
            ("Marlon Samuels", "not out", 78, 56, 3, 6, "139.29"),
            ("Daren Sammy", "not out", 26, 15, 3, 0, "173.33"),
        ], "5"),
        ("Sri Lanka", "59-1", [
            ("Mahela Jayawardene", "b Narine", 33, 36, 2, 0, "91.67"),
            ("Kumar Sangakkara", "not out", 22, 26, 2, 0, "84.62"),
            ("Angelo Mathews", "not out", 1, 5, 0, 0, "20.00"),
        ], "3"),
    ]:
        lines.extend([team, f"{score}(20 Ov)", "Batter", "R", "B", "4s", "6s", "SR"])
        for row in rows:
            lines.extend(map(str, row))
        lines.extend(["Extras", extras, "Total", f"{score} (20 Overs)"])
    criteria, _, gaps = verification.load_snapshot("t20-finals-35", None, verification.DATA / "fixtures.sqlite")
    facts, remaining, issues = verification.match_facts(criteria, gaps, [], {url: lines}, str)
    assert len(facts) == 6
    assert remaining == []
    assert issues == {}
    assert all(lines[fact["evidence"][0]["line"] - 1] == fact["player"] for fact in facts)


def test_cricinfo_uses_named_rows_and_reports_lost_columns():
    url = "https://www.cricinfo.com/series/test/icc-world-twenty20-2012/final/full-scorecard"
    criteria, _, gaps = verification.load_snapshot("t20-finals-35", None, verification.DATA / "fixtures.sqlite")
    card = CARD.replace("West Indies (20 ovs maximum)", "**West Indies**�(20 ovs maximum)").replace(
        "| Batting | | R | B | 4s | 6s |", "| Batting | | R | B | 4s | 6s | | |"
    )
    facts, remaining, issues = verification.match_facts(criteria, gaps, [], {url: card.splitlines()}, str)
    assert len(facts) == 6
    assert remaining == []
    assert issues == {}
    lossy = [CARD.splitlines()[0], "West Indies�(20 ovs maximum)", "BattingRBM4s6sSR", "not out26152330173.33"]
    facts, remaining, issues = verification.match_facts(criteria, gaps, [], {url: lossy}, str)
    assert facts == []
    assert remaining
    assert issues[url] == {"scorecard_player_names_lost_in_extraction"}


def stub_auction(drop_entry=False):
    def research(criteria, gaps, limit, *, progress=None):
        assert gaps[0]["scope"] == "ipl-2025"
        ledger = ["# IPL 2025 auction", "## Every buy, by franchise", "### Chennai Super Kings"]
        entries = ["# IPL 2025 auction entry list", "Name Country Reserve price (lakh)"]
        proposals = Research()
        for index in range(182):
            name = f"Player {index}"
            country = "England" if index < 62 else "India"
            winning_bid = "40 lakh" if index == 0 else "0.5 crore"
            ledger.append(f"{name} ₹{winning_bid}")
            proposals.sales.append(AuctionSale(
                player=name, franchise="Chennai Super Kings", price=winning_bid,
                citation=Citation(url=IPL_LEDGER, line=len(ledger)),
            ))
            entries.append(f"{name} {country} 40")
            proposals.entries.append(AuctionEntry(
                player=name, country=country, reserve="40 lakh",
                citation=Citation(url=IPL_ENTRIES, line=len(entries)),
            ))
        if drop_entry:
            entries.pop(4)
            entries.insert(4, "Incomplete row")
        pages = {
            IPL_RESULTS: "IPL 2025 Auction\nPlayers Sold\n182\nOverseas Players Sold\n62",
            IPL_LEDGER: "\n".join(ledger), IPL_ENTRIES: "\n".join(entries),
        }
        tools = TavilyTools(StubTavily(pages), limit, AUCTION_DOMAINS, progress=progress)
        tools.tavily_extract(list(pages))
        return proposals, tools, None
    return research


@pytest.mark.parametrize("drop_entry,exit_code", [(False, 0), (True, 2)])
def test_auction_reconciles_both_counts(monkeypatch, capsys, drop_entry, exit_code):
    status, report = cli_report(
        monkeypatch, capsys, "ipl-2025-overseas-base", stub_auction(drop_entry)
    )
    assert status == exit_code
    assert report["answers"] == ["Player 0"]
    assert len(report["facts"]) == 182 - drop_entry
    if drop_entry:
        assert report["gaps"][0]["overseas_verified"] == 61
        assert report["tavily"]["calls"][-1]["verification_rejections"] == {
            IPL_ENTRIES: ["auction_entry_row_mismatch"],
        }


@pytest.mark.parametrize("domains", [MATCH_DOMAINS, AUCTION_DOMAINS])
def test_shared_budget_and_deduplication(domains):
    url = f"https://{domains[0]}/scorecard"
    another_url = f"{url}/different"
    client = StubTavily({url: "extract"}, {"find scorecard": [url, another_url]})
    tools = TavilyTools(client, 5, domains)
    for number in range(3):
        assert tools.tavily_search(f" Query {number}")["error"]
    assert tools.tavily_search("query 0")["error"]
    assert tools.tavily_search("find scorecard")["results"]
    assert tools.tavily_extract([url, url])["results"]
    assert tools.tavily_extract([url])["results"]
    assert tools.tavily_search("another query")["error"] == "Tavily request budget exhausted"
    assert tools.tavily_extract([another_url])["error"] == "Tavily request budget exhausted"
    assert len(client.calls) == tools.used == 5
    assert tools.failures == 3
    assert len(tools.calls) == tools.used
    assert tools.calls[0]["error"] == "Tavily request failed"


def test_call_log_includes_failed_urls_without_page_content():
    failed_url = f"{SCORECARD}/failed"

    class PartialTavily(StubTavily):
        def extract(self, urls, **kwargs):
            response = super().extract(urls, **kwargs)
            response["failed_results"] = [{"url": failed_url, "error": "internal provider detail"}]
            return response

    messages = []
    client = PartialTavily({SCORECARD: "raw page text"}, {MATCH_QUERY: [SCORECARD, failed_url]})
    tools = TavilyTools(client, 5, MATCH_DOMAINS, progress=messages.append)
    tools.tavily_search(MATCH_QUERY)
    tools.tavily_extract([SCORECARD, failed_url])
    assert tools.call_log({})[-1] == {
        "type": "extract", "urls": [SCORECARD, failed_url],
        "result_count": 1, "returned_urls": [SCORECARD], "failed_urls": [failed_url],
    }
    assert messages[-1] == f'Tavily extract returned 1 result. Failed URLs ["{failed_url}"]'


def test_agent_tools():
    from langchain_openai import ChatOpenAI

    from daily_cricket_facts.agent import MATCH_SYSTEM_PROMPT, build_agent

    model = ChatOpenAI(model="test-tool-model", api_key="unused", base_url="https://example.invalid")
    graph = build_agent(model, TavilyTools(StubTavily(), 5, MATCH_DOMAINS), system_prompt=MATCH_SYSTEM_PROMPT)
    tools = graph.nodes["tools"].bound.tools_by_name
    assert {"write_todos", "tavily_search", "tavily_extract"} <= tools.keys()
    assert "task" not in tools


def test_cli_structured_criteria_and_output(monkeypatch, capsys):
    criteria = Path("test-criteria.json")
    output = Path("test-result.json")
    input_json = json.dumps({
        "competition": "ICC Men's T20 World Cup", "stage": "Final",
        "year": 2024, "stat": "sixes", "minimum": 100,
    })
    read_text = Path.read_text
    writes = {}

    def read(path, **kwargs):
        return input_json if path == criteria else read_text(path, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    monkeypatch.setattr(Path, "write_text", lambda path, data, **kwargs: writes.update({path: data}))
    args = ["verify", "--criteria", str(criteria)]
    assert __main__.main([*args, "--output", str(output)]) == 0
    assert json.loads(writes[output])["answers"] == []
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Local evidence covers this question." in captured.err
    assert "Writing JSON report..." in captured.err
    assert __main__.main([*args, "--output", str(criteria)]) == 1
    assert __main__.main(["verify", "--preset", "unknown"]) == 1


def test_cli_reports_progress_during_research_on_stderr(monkeypatch, capsys):
    from daily_cricket_facts import agent

    def research(criteria, gaps, limit, *, progress):
        started = capsys.readouterr()
        assert started.out == ""
        assert started.err.splitlines() == [
            "Checking the local SQLite snapshot...",
            "Found 1 evidence gap. Starting Tavily and Nebius research...",
        ]
        return stub_match(CARD)(criteria, gaps, limit, progress=progress)

    monkeypatch.setattr(agent, "research", research)
    assert __main__.main(["verify", "--preset", "t20-2012-final-wickets"]) == 0
    finished = capsys.readouterr()
    assert json.loads(finished.out)["coverage"] == "complete"
    assert finished.err.splitlines() == [
        f'Tavily search (request 1/5) "{MATCH_QUERY}"',
        "Tavily search returned 1 result.",
        f'Tavily extract (request 2/5) ["{SCORECARD}"]',
        "Tavily extract returned 1 result.",
        "Checking retrieved evidence...",
        "Finished with 2 verified answers and 0 unresolved gaps.",
    ]


@pytest.mark.parametrize("preset,auction", [("t20-2012-final-wickets", False), ("ipl-2025-overseas-base", True)])
def test_research_uses_question_specific_prompt_and_discovery(monkeypatch, preset, auction):
    from daily_cricket_facts import agent

    criteria, _, gaps = verification.load_snapshot(preset, None, verification.DATA / "fixtures.sqlite")
    client = StubTavily({SCORECARD: CARD}, {MATCH_QUERY: [SCORECARD]})
    monkeypatch.setattr(agent, "load_dotenv", lambda *args, **kwargs: None)
    for name in ("TAVILY_API_KEY", "NEBIUS_API_KEY", "NEBIUS_BASE_URL", "NEBIUS_MODEL"):
        monkeypatch.setenv(name, "test-value")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr(agent, "ChatOpenAI", lambda **kwargs: SimpleNamespace(model_name="test-discovery-model"))
    monkeypatch.setattr(agent, "TavilyClient", lambda **kwargs: client)

    def create_agent(*, system_prompt, tools, **kwargs):
        assert system_prompt == (agent.AUCTION_SYSTEM_PROMPT if auction else agent.MATCH_SYSTEM_PROMPT)
        search, extract = tools

        def invoke(payload, **kwargs):
            question = json.loads(payload["messages"][0]["content"])
            if auction:
                assert "starter_extracts" in question
                assert client.calls == [("extract", [IPL_RESULTS, IPL_LEDGER, IPL_ENTRIES])]
            else:
                assert "starter_extracts" not in question
                assert client.calls == []
                for term in ("Howstat", "Marlon Samuels", "137/6", "78"):
                    assert search(f"{MATCH_QUERY} {term}")["error"]
                assert extract([SCORECARD])["error"]
                assert client.calls == []
                urls = [item["url"] for item in search(MATCH_QUERY)["results"]]
                assert extract([f"{SCORECARD}/undiscovered"])["error"]
                result = extract(urls)
                assert result["results"]
                assert result["match_coverage"] == "complete"
                assert search(f"{MATCH_QUERY} icc-cricket.com") == {"match_coverage": "complete"}
            return {"structured_response": Research()}

        return SimpleNamespace(invoke=invoke)

    monkeypatch.setattr(agent, "create_deep_agent", create_agent)
    _, tools, error = agent.research(criteria, gaps, 5)
    assert error is None
    if auction:
        assert tools.used == 1
    else:
        assert tools.used == 2
        assert client.calls == [("search", MATCH_QUERY), ("extract", [SCORECARD])]
        assert {"vs", "v", "runs", "sixes", "wickets", "batter", "bowler"} <= agent.match_search_terms(criteria, gaps)


def test_match_alias_candidates_use_initials_spelling_and_fixture_context():
    def fact(player, scope, team="Sri Lanka"):
        return {"player": player, "scope": scope, "team": team, "value": 40}

    facts = [
        fact("DPMD Jayawardene", "first"), fact("Mahela Jayawardene", "second"),
        fact("NLTC Perera", "first"), fact("Thisara Perera", "second"), fact("MDKJ Perera", "third"),
        fact("Ajantha Mendis", "first"), fact("Jeevan Mendis", "second"), fact("A Mendis", "first"),
        fact("Daren Sammy", "first", "West Indies"), fact("Darren Sammy", "second", "West Indies"),
        fact("D Sammy", "first", "Other team"),
    ]
    batches = []

    def judge(pairs, examples):
        batches.append(pairs)
        return approve_aliases(pairs, examples)

    resolved, unresolved = resolve_match_aliases(facts, 35, [], judge)
    expected = {
        frozenset(("DPMD Jayawardene", "Mahela Jayawardene")),
        frozenset(("NLTC Perera", "Thisara Perera")),
        frozenset(("Daren Sammy", "Darren Sammy")),
    }
    assert len(batches) == 1
    assert {frozenset(pair["names"]) for pair in batches[0]} == expected
    assert {frozenset((item["alias"], item["canonical_name"])) for item in resolved} == expected
    assert not unresolved


@pytest.mark.parametrize("second_verdict", ["same_player", "uncertain"])
def test_match_alias_many_to_one_conflict_is_unresolved(second_verdict):
    names = ["M Samuels", "MN Samuels", "Marlon Samuels"]
    facts = [
        {"player": name, "scope": str(index), "team": "West Indies", "value": 50}
        for index, name in enumerate(names)
    ]

    def judge(pairs, examples):
        assert len(pairs) == 2
        return [AliasVerdict(pair_id=0, verdict="same_player"), AliasVerdict(pair_id=1, verdict=second_verdict)]

    resolved, unresolved = resolve_match_aliases(facts, 35, [], judge)
    assert resolved == []
    assert [row["player"] for row in facts] == names
    assert {item["reason"] for item in unresolved} == {"ambiguous_alias_candidates"}
    assert all(item["affects_answers"] for item in unresolved)


def test_cli_resolves_aliases_without_losing_either_source_spelling(monkeypatch, capsys):
    card = CARD.replace("| Marlon Samuels", "| Chris Gayle | b Mathews | 0 | 0 | 0 | 0 |\n| Marlon Samuels")
    card = card.replace("109/1", "109/2").replace("1-0 (Johnson Charles)", "1-0 (Johnson Charles), 2-0 (Chris Gayle)")
    status, report = cli_report(monkeypatch, capsys, "t20-finals-35", stub_match(card))
    assert status == 0
    assert len(report["answers"]) == 21
    assert "Marlon Samuels" in report["answers"] and "MN Samuels" not in report["answers"]
    expected = {
        ("MN Samuels", "Marlon Samuels"), ("AD Mathews", "Angelo Mathews"),
        ("KC Sangakkara", "Kumar Sangakkara"), ("CH Gayle", "Chris Gayle"),
    }
    assert expected <= {(item["alias"], item["canonical_name"]) for item in report["player_aliases"]}
    for alias, canonical in expected:
        rows = [fact for fact in report["facts"] if fact["player"] == canonical]
        assert {row["evidence"][0]["player_name"] for row in rows if "table" in row["evidence"][0]} == {alias}
        assert {row["evidence"][0]["source_player_name"] for row in rows if "url" in row["evidence"][0]} == {canonical}


def test_cli_reports_uncertain_aliases_as_identity_gaps(monkeypatch, capsys):
    def judge(pairs, examples):
        return [AliasVerdict(pair_id=pair["pair_id"], verdict="uncertain") for pair in pairs]

    status, report = cli_report(monkeypatch, capsys, "t20-finals-35", stub_match(CARD), judge=judge)
    assert status == 2
    assert report["player_aliases"] == []
    assert {"Marlon Samuels", "MN Samuels"} <= set(report["answers"])
    assert any(
        item["scope"] == "player_identity" and set(item["names"]) == {"Marlon Samuels", "MN Samuels"}
        for item in report["gaps"]
    )


def test_alias_adjudication_sends_seed_examples_in_one_tool_free_call(monkeypatch):
    from daily_cricket_facts import agent

    invocations = []

    class StubModel:
        def invoke(self, messages):
            invocations.append(messages)
            return SimpleNamespace(content='{"decisions":[{"pair_id":0,"verdict":"same_player"}]}')

    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr(agent, "provider_settings", lambda *names: {})
    monkeypatch.setattr(agent, "nebius_model", lambda config: StubModel())
    examples = json.loads((verification.DATA / "aliases_seed.json").read_text(encoding="utf-8"))["players"]
    pair = {"pair_id": 0, "names": ["MN Samuels", "Marlon Samuels"], "team": "West Indies"}
    assert agent.resolve_player_aliases([pair], examples) == [AliasVerdict(pair_id=0, verdict="same_player")]
    assert len(invocations) == 1
    assert json.loads(invocations[0][1][1]) == {"examples": examples, "candidate_pairs": [pair]}
