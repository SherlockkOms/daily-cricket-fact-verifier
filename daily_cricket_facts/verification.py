"""Resolve question scope, verify evidence, and build the answer report."""

import json
import re
import sqlite3
from collections import defaultdict
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .player_aliases import normalized, resolve_match_aliases
from .tavily_tools import AUCTION_DOMAINS, trusted_url
from .usage import DEFAULT_MAX_MODEL_CALLS, MODEL_CALL_LIMIT, ModelCallLimitExceeded, NebiusUsage, usage_report


DATA = Path(__file__).resolve().parent.parent / "data"


class Criteria(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    competition: str
    stage: str | None = None
    year: int | None = None
    years: list[int] | None = None
    match_key: str | None = None
    stat: Literal["runs", "sixes", "wickets"] | None = None
    minimum: int | None = Field(default=None, ge=0)
    aggregation: Literal["single innings"] | None = None
    role: Literal["batter", "bowler"] | None = None
    event: Literal["Player auction"] | None = None
    season: Literal[2025] | None = None
    player_category: Literal["overseas"] | None = None
    auction_outcome: Literal["sold"] | None = None
    price_condition: Literal["sale price equals base price"] | None = None

    @model_validator(mode="after")
    def scope(self):
        match_fields = (
            self.stage, self.year, self.years, self.match_key, self.stat,
            self.minimum, self.aggregation, self.role,
        )
        auction_fields = (self.season, self.player_category, self.auction_outcome, self.price_condition)
        if self.event:
            if normalized(self.competition) != "indian premier league" or any(
                item is None for item in auction_fields
            ) or any(item is not None for item in match_fields):
                raise ValueError("Specify IPL 2025, overseas, sold, and sale price equals base price")
            return self
        if any(item is not None for item in auction_fields):
            raise ValueError("Auction criteria require the Player auction event")
        if not self.competition.strip() or not self.stage or not self.stage.strip():
            raise ValueError("Match criteria require a competition and stage")
        if (self.year is None) == (self.years is None) or self.years == []:
            raise ValueError("Specify exactly one year or a non-empty list of years")
        years = [self.year] if self.year is not None else self.years
        if any(not 1 <= year <= 9999 for year in years) or len(set(years)) != len(years):
            raise ValueError("Match years must be distinct years between 1 and 9999")
        if self.match_key is not None and (not self.match_key.strip() or len(years) != 1):
            raise ValueError("A fixture key requires a single year")
        if self.stat is None or self.minimum is None:
            raise ValueError("Match criteria require a supported statistic and minimum")
        if self.role and (self.role == "bowler") != (self.stat == "wickets"):
            raise ValueError("Role does not match the statistic")
        return self


class Citation(BaseModel):
    url: str
    line: int = Field(ge=1)
    end_line: int | None = Field(default=None, ge=1)


class MatchSource(BaseModel):
    scope: str
    url: str


class AuctionSale(BaseModel):
    player: str
    franchise: str
    price: str
    citation: Citation


class AuctionEntry(BaseModel):
    player: str
    country: str
    reserve: str
    citation: Citation


class Research(BaseModel):
    scorecards: list[MatchSource] = Field(default_factory=list)
    sales: list[AuctionSale] = Field(default_factory=list)
    entries: list[AuctionEntry] = Field(default_factory=list)


def contains(text: str, phrase: str) -> bool:
    return bool(phrase) and f" {phrase} " in f" {text} "


def load_snapshot(preset: str | None, raw_criteria: dict | None, database: Path):
    with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if preset is not None:
            row = db.execute("SELECT criteria_json FROM presets WHERE preset_key = ?", (preset,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown preset: {preset}")
            raw_criteria = json.loads(row["criteria_json"])
            for key in ("in_local_db", "needs_manual_verification", "in_local_snapshot"):
                raw_criteria.pop(key, None)
        criteria = Criteria.model_validate(raw_criteria)
        facts, gaps = [], []
        if criteria.event:
            return criteria, facts, [{"scope": "ipl-2025", "reason": "auction_data_missing"}]
        years = [criteria.year] if criteria.year is not None else criteria.years
        for year in sorted(years):
            matches = [
                match for match in db.execute("SELECT * FROM matches WHERE year = ? ORDER BY match_key", (year,))
                if normalized(match["competition"]) == normalized(criteria.competition)
                and normalized(match["stage"]) == normalized(criteria.stage)
                and (criteria.match_key is None or match["match_key"] == criteria.match_key)
            ]
            if not matches:
                if criteria.match_key and db.execute(
                    "SELECT 1 FROM matches WHERE match_key = ?", (criteria.match_key,)
                ).fetchone():
                    raise ValueError("Fixture key conflicts with the question scope")
                gaps.append({
                    "scope": criteria.match_key or str(year), "year": year,
                    "reason": "fixture_missing", "teams": [],
                })
            for match in matches:
                key = match["match_key"]
                teams = [row["team"] for row in db.execute(
                    "SELECT team FROM match_teams WHERE match_key = ? ORDER BY position", (key,)
                )]
                rows = list(db.execute(
                    "SELECT * FROM batting_rows WHERE match_key = ? ORDER BY innings, player_name", (key,)
                ))
                verified = match["coverage_status"] == "verified" and not match["needs_manual_verification"]
                if verified and criteria.stat != "wickets":
                    for row in rows:
                        facts.append({
                            "scope": key, "innings": row["innings"], "team": row["team"],
                            "player": row["player_name"], "stat": criteria.stat, "value": row[criteria.stat],
                            "evidence": [{
                                "table": "batting_rows", "match_key": key, "innings": row["innings"],
                                "player_name": row["player_name"],
                            }],
                        })
                    if {row["innings"] for row in rows} == {1, 2}:
                        continue
                gaps.append({
                    "scope": key, "year": year, "date": match["date"], "teams": teams,
                    "reason": "stat_missing" if verified else "missing_evidence",
                })
        return criteria, facts, gaps


def alias_map(path: Path) -> dict[str, str]:
    return known_aliases(json.loads(path.read_text(encoding="utf-8"))["players"])


def known_aliases(examples) -> dict[str, str]:
    return {
        normalized(name): row["canonical_name"]
        for row in examples
        for name in [row["canonical_name"], *row["aliases"]]
    }


def cells(line: str) -> list[str]:
    line = line.strip()
    return [part.strip() for part in line[1:].removesuffix("|").split("|")] if line.startswith("|") else []


def plain(text: str) -> str:
    return re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text).strip(" *")


def legal_balls(overs: str) -> int | None:
    match = re.fullmatch(r"(\d+)(?:\.([0-5]))?", overs)
    return int(match[1]) * 6 + int(match[2] or 0) if match else None


OTHER_FINAL_STAGES = re.compile(r"\b(?:semi|quarter|pre|qualifying|elimination) ?finals?\b")
NON_BOWLER_DISMISSAL = re.compile(
    r"^(?:run out|retired out|obstructing the field|timed out|hit the ball twice|handled the ball)\b"
)


def scorecard_identity(url: str, lines: list[str], gap: dict, criteria: Criteria) -> bool:
    # Check the page's own matchup/header and series metadata, before the first table.
    first_table = next((
        index for index, line in enumerate(lines)
        if cells(line)[:1] == ["Batting"] or line.strip() == "Batter"
    ), len(lines))
    path = normalized(unquote(urlsplit(url).path))
    headline = f"{path} {normalized(' '.join(lines[:5]))}"
    competition = normalized(criteria.competition)
    stage = normalized(criteria.stage)
    if stage == "final":
        opening = [line.strip() for line in lines[:5] if line.strip()]
        title = next((line for line in opening if line.startswith("# ")), next(iter(opening), ""))
        title = normalized(title).split("batter r b 4s 6s sr", 1)[0]
        if OTHER_FINAL_STAGES.search(path) or OTHER_FINAL_STAGES.search(title):
            return False
    series_names = {competition}
    if competition == "icc men s t20 world cup":
        series_names.update(("icc world twenty20", "icc world t20", "icc men s t20 world cup"))
    metadata = [
        normalized(line) for line in lines[:first_table]
        if not line.lstrip().startswith(("[", "*", "|"))
    ]
    if not any(
        contains(line, str(gap["year"]))
        and contains(OTHER_FINAL_STAGES.sub("", line) if stage == "final" else line, stage)
        and any(contains(line, series) for series in series_names)
        for line in [headline, *metadata]
    ):
        return False
    if gap.get("date"):
        day = date.fromisoformat(gap["date"])
        spellings = (
            day.isoformat(), f"{day:%B} {day.day:02d} {day.year}", f"{day:%B} {day.day} {day.year}",
            f"{day.day} {day:%B} {day.year}", f"{day.day} {day:%b} {day.year}",
            f"{day:%b} {day.day} {day.year}", f"{day:%b} {day.day:02d} {day.year}",
        )
        if any(contains(line, normalized(spelling)) for line in [headline, *metadata] for spelling in spellings):
            return True
        month_day = {
            normalized(spelling) for month in (day.strftime("%B"), day.strftime("%b"))
            for number in (str(day.day), f"{day.day:02d}")
            for spelling in (f"{month} {number}", f"{number} {month}")
        }
        date_field = re.compile(
            r"\bdate (?:time )?(?:(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday) )?"
            + "(?:" + "|".join(sorted(month_day)) + r")(?= time\b| \d{1,2}\b|$)"
        )
        return any(date_field.search(line) for line in metadata)
    return True


def cricbuzz_tables(lines: list[str]) -> tuple[list[str], list[int]]:
    """Restore columns when Tavily flattens Cricbuzz's scorecard into one cell per line."""
    compact = [(line.strip(), number) for number, line in enumerate(lines, 1)
               if line.strip() and not line.lstrip().startswith("*")]
    values = [value for value, _ in compact]
    restored, numbers = [], []

    def append(value, index):
        restored.append(value)
        numbers.append(compact[index][1])

    def row(values, index):
        append("| " + " | ".join(values) + " |", index)

    starts = [index for index, value in enumerate(values)
              if index >= 2 and value == "Batter" and values[index + 1:index + 6] == ["R", "B", "4s", "6s", "SR"]]
    for start in starts:
        score = re.match(r"(\d+)-(\d+)\s*\((\d+(?:\.\d+)?)\s+Ov", values[start - 1])
        if not score:
            continue
        append(values[start - 2], start - 2)
        row(["Batting", "", "R", "B", "4s", "6s", "SR"], start)
        index = start + 6
        while len(values[index:index + 7]) == 7 and re.fullmatch(
            r"(?:\d+(?:\.\d+)?|-)", values[index + 6]
        ) and all(value.isdigit() for value in values[index + 2:index + 6]):
            row(values[index:index + 7], index)
            index += 7
        if values[index:index + 1] == ["Extras"]:
            extras = re.match(r"\d+", values[index + 1])
            if extras:
                row(["Extras", "", extras[0]], index)
        runs, wickets, overs = score.groups()
        row(["Total", f"{overs} Ov", f"{runs}/{wickets}"], start - 1)
        while index < len(values) and values[index] not in {"Bowler", "Batter"}:
            index += 1
        if values[index + 1:index + 8] != ["O", "M", "R", "W", "NB", "WD", "ECO"]:
            continue
        row(["Bowling", *values[index + 1:index + 8]], index)
        index += 8
        while len(values[index:index + 8]) == 8 and legal_balls(values[index + 1]) is not None and all(
            value.isdigit() for value in values[index + 2:index + 7]
        ):
            row(values[index:index + 8], index)
            index += 8
    return restored, numbers


def cricbuzz_inline_tables(lines: list[str], teams: list[str]) -> tuple[list[str], list[int]]:
    """Restore a Cricbuzz extract that kept the cells but flattened the page to prose."""
    if teams:
        names = "|".join(re.escape(team) for team in sorted(teams, key=len, reverse=True))
        team_pattern = rf"(?P<team>{names})"
    else:
        team_pattern = r"[A-Z]{2,4} (?P<team>[^\W\d_][^()\d]+?)"
    innings_header = re.compile(
        rf"\b{team_pattern} "
        r"(?P<runs>\d+)-(?P<wickets>\d+)\s*\((?P<overs>\d+(?:\.\d+)?) Ov\) "
        r"Batter R B 4s 6s SR "
    )
    batting_row = re.compile(
        r"([^\W\d_][^\d]*?) View match performance View profile "
        r"(.+?) (\d+) (\d+) (\d+) (\d+) (\d+(?:\.\d+)?|-)\s*"
    )
    bowling_row = re.compile(
        r"([^\W\d_][^\d]*?) View match performance View profile "
        r"(\d+(?:\.[0-5])?) (\d+) (\d+) (\d+) (\d+) (\d+) (\d+(?:\.\d+)?|-)\s*"
    )

    def restore_rows(pattern, text):
        # A missing separator leaves the innings incomplete instead of merging player records.
        rows = []
        position = 0
        while match := pattern.match(text, position):
            rows.append("| " + " | ".join(match.groups()) + " |")
            position = match.end()
        return rows, position == len(text)

    restored, numbers = [], []
    for number, raw_line in enumerate(lines, 1):
        line = " ".join(raw_line.split())
        starts = list(innings_header.finditer(line))
        for index, start in enumerate(starts):
            end = starts[index + 1].start() if index + 1 < len(starts) else len(line)
            section = line[start.end():end]
            batting, _, summary = section.partition(" Extras ")
            bowling = section.partition("Bowler O M R W NB WD ECO ")[2]
            bowling = re.split(r"Fall of Wickets|Powerplays|\bINFO\b", bowling, maxsplit=1)[0]
            batter_rows, batting_complete = restore_rows(batting_row, batting)
            innings_lines = [
                start["team"], "| Batting | | R | B | 4s | 6s | SR |", *batter_rows,
            ]
            extras = re.match(r"(\d+)\b", summary)
            if extras and batting_complete:
                innings_lines.append(f"| Extras | | {extras[1]} |")
                innings_lines.append(f"| Total | {start['overs']} Ov | {start['runs']}/{start['wickets']} |")
            if bowling:
                bowler_rows, _ = restore_rows(bowling_row, bowling)
                innings_lines.append("| Bowling | O | M | R | W | NB | WD | ECO |")
                innings_lines.extend(bowler_rows)
            restored.extend(innings_lines)
            numbers.extend([number] * len(innings_lines))
    return restored, numbers


@dataclass
class ScorecardInnings:
    innings: int
    team: str
    rows: list[dict]
    numbers: list[int]
    totals: dict[str, list[str]]
    batting_lines: list[str]
    innings_lines: list[str]
    extra_innings: bool


def scorecard_rows(lines: list[str], gap: dict, stat: str):
    """Parse candidate rows before checking team identity or reconciling innings totals."""
    batting = [index for index, line in enumerate(lines) if cells(line)[:1] == ["Batting"]]
    for innings, start in enumerate(batting[:2], 1):
        end = batting[innings] if len(batting) > innings else len(lines)
        heading = next((line.strip() for line in reversed(lines[:start]) if line.strip()), "")
        team = plain(heading.split("(", 1)[0].lstrip("# ").strip(" �"))
        if not team:
            continue
        bowling = next(
            (index for index in range(start + 1, end) if cells(lines[index])[:1] == ["Bowling"]), end
        )
        totals = {
            row[0]: row for line in lines[start + 1:bowling]
            if len(row := cells(line)) > 2 and row[0] in {"Extras", "Total"}
        }
        header = cells(lines[start] if stat != "wickets" else lines[bowling]) if (
            stat != "wickets" or bowling < end
        ) else []
        rows = []
        numbers = []
        start_rows = start if stat != "wickets" else bowling
        end_rows = bowling if stat != "wickets" else end
        needed = {"runs": ("R",), "sixes": ("6s", "R"), "wickets": ("W", "O")}[stat]
        if not all(column in header for column in needed):
            continue
        columns = [header.index(column) for column in needed]
        last_column = max(columns)
        bowling_team = next((t for t in gap["teams"] if normalized(t) != normalized(team)), None)
        for index in range(start_rows + 1, end_rows):
            row = cells(lines[index])
            if len(row) <= last_column or not row[0] or row[0][0] in "-*" or row[0] in totals:
                continue
            value = row[columns[0]]
            if not value.isascii() or not value.isdigit():
                continue
            player = re.sub(r"\s*\((?:c|wk|c/wk)\)$|†", "", plain(row[0])).strip()
            if not player:
                continue
            if stat == "wickets":
                secondary = legal_balls(row[columns[1]])
            else:
                runs = row[header.index("R")]
                secondary = int(runs) if runs.isascii() and runs.isdigit() else None
            if secondary is None:
                continue
            numbers.append(secondary)
            rows.append({
                "scope": gap["scope"], "innings": innings, "team": bowling_team if stat == "wickets" else team,
                "player": player, "stat": stat, "value": int(value), "line": index + 1,
            })
        yield ScorecardInnings(innings, team, rows, numbers, totals, lines[start + 1:bowling], lines[start:end], len(batting) > 2)


def scorecard_tables(lines: list[str], gap: dict, stat: str):
    expected_teams = {normalized(team) for team in gap["teams"]}
    for table in scorecard_rows(lines, gap, stat):
        if expected_teams and normalized(table.team) not in expected_teams:
            continue
        rows = table.rows
        totals = table.totals
        total = totals.get("Total", ["", "", ""])
        extras = totals.get("Extras", ["", "", ""])[2]
        runs_total = re.match(r"\d+", total[2])
        overs = re.search(r"\b(\d+(?:\.[0-5])?)\s*ov", total[1], re.I)
        scoreboard_wickets = re.match(r"\d+\s*/\s*(10|[0-9])\b", total[2])
        fall_of_wickets = max((
            int(number) for line in table.innings_lines if line.lstrip().lower().startswith("| fall of wickets")
            for number in re.findall(r"\b(10|[1-9])-\d+\s*\(", plain(line).replace("*", ""))
        ), default=None)
        dismissals = int(scoreboard_wickets[1]) if scoreboard_wickets else fall_of_wickets
        wickets_agree = fall_of_wickets is None or fall_of_wickets == dismissals
        complete = bool(rows) and len({normalized(row["player"]) for row in rows}) == len(rows)
        if stat == "wickets":
            non_bowler_wickets = sum(
                bool(NON_BOWLER_DISMISSAL.match(normalized(plain(row[1]))))
                for line in table.batting_lines if len(row := cells(line)) > 1
            )
            wickets = sum(row["value"] for row in rows)
            wickets_match = dismissals is not None and wickets_agree and wickets + non_bowler_wickets == dismissals
            complete = complete and overs is not None and sum(table.numbers) == legal_balls(overs[1]) and wickets_match
            if dismissals is not None and wickets_agree and wickets + non_bowler_wickets > dismissals:
                rows = []
        else:
            complete = complete and bool(runs_total and extras.isascii() and extras.isdigit()) and (
                sum(table.numbers) + int(extras) == int(runs_total[0])
            )
            # A missing zero-run batting row would pass the run-sum check.
            if dismissals is not None:
                dismissed_rows = sum(
                    not re.search(r"\bnot out\b|\bretired hurt\b", cells(lines[row["line"] - 1])[1], re.I)
                    for row in rows
                )
                complete = (
                    complete and dismissed_rows == dismissals
                    and wickets_agree
                    and len(rows) >= dismissals + (1 if dismissals == 10 else 2)
                )
            else:
                complete = False
        if table.extra_innings:
            complete = False
        yield table.innings, table.team, rows, complete


def match_facts(criteria, gaps, sources, pages, canonical):
    candidates = defaultdict(dict)
    innings_teams = defaultdict(set)
    complete_cards = set()
    complete_card_rows = set()
    considered_urls = set()
    matched_urls = set()
    issues = defaultdict(set)
    for gap in gaps:
        if gap["reason"] == "fixture_missing" and normalized(criteria.stage) != "final":
            # A single scorecard cannot establish the fixture list for a multi-match stage.
            continue
        urls = dict.fromkeys([*(source.url for source in sources if source.scope == gap["scope"]), *pages])
        for url in urls:
            lines = pages.get(url)
            if not lines:
                continue
            considered_urls.add(url)
            if not scorecard_identity(url, lines, gap, criteria):
                continue
            matched_urls.add(url)
            source_numbers = None
            host = urlsplit(url).hostname or ""
            if host == "cricbuzz.com" or host.endswith(".cricbuzz.com"):
                restored, source_numbers = cricbuzz_tables(lines)
                if not restored:
                    restored, source_numbers = cricbuzz_inline_tables(lines, gap["teams"])
                if restored:
                    lines = restored
                else:
                    source_numbers = None
            tables = list(scorecard_tables(lines, gap, criteria.stat))
            complete_card = (
                len(tables) == 2 and all(table[3] for table in tables)
                and normalized(tables[0][1]) != normalized(tables[1][1])
            )
            if complete_card:
                complete_cards.add(gap["scope"])
            elif any(table[2] for table in tables):
                issues[url].add("incomplete_scorecard")
            elif any(line.lstrip().startswith("BattingRB") for line in lines):
                issues[url].add("scorecard_player_names_lost_in_extraction")
            else:
                issues[url].add("no_supported_scorecard_rows")
            for innings, team, rows, _ in tables:
                innings_teams[gap["scope"], innings].add(normalized(team))
                for row in rows:
                    if criteria.stat == "wickets" and row["team"] is None and len(tables) == 2:
                        row["team"] = tables[1 if innings == 1 else 0][1]
                    name = canonical(row["player"])
                    key = gap["scope"], innings, normalized(name)
                    if complete_card:
                        complete_card_rows.add(key)
                    value = row["value"]
                    line = row.pop("line")
                    citation = {
                        "url": url, "line": source_numbers[line - 1] if source_numbers else line,
                        "source_player_name": row["player"],
                    }
                    fact = candidates[key].setdefault(value, row | {"player": name, "evidence": []})
                    if citation not in fact["evidence"]:
                        fact["evidence"].append(citation)
    for url in considered_urls - matched_urls:
        issues[url].add("scorecard_fixture_mismatch")
    conflicts = {scope for (scope, _), teams in innings_teams.items() if len(teams) > 1}
    accepted = []
    for key, values in candidates.items():
        if key[0] in complete_cards and key not in complete_card_rows:
            continue
        if len(values) == 1 and len(innings_teams[key[:2]]) == 1:
            accepted.append(next(iter(values.values())))
        else:
            conflicts.add(key[0])
            for row in values.values():
                for citation in row["evidence"]:
                    issues[citation["url"]].add("conflicting_scorecards")
    gaps = [
        gap | {"reason": "conflicting_scorecards" if gap["scope"] in conflicts else "incomplete_scorecard"}
        for gap in gaps if gap["scope"] not in complete_cards or gap["scope"] in conflicts
    ]
    return accepted, gaps, issues


PRICE = re.compile(
    r"(?<![\w.])(?:₹\s*|(?:INR|Rs\.?)\s*)?(\d[\d,]*(?:\.\d+)?)"
    r"\s*(crores?|cr|lakhs?|lacs?|L|INR|rupees?)?(?![\w.])", re.I,
)
UNITS = {"cr": 10_000_000, "crore": 10_000_000, "lakh": 100_000, "lac": 100_000, "l": 100_000}
COUNTRIES = {
    "afghanistan", "australia", "bangladesh", "england", "india", "ireland", "italy",
    "namibia", "nepal", "netherlands", "new zealand", "oman", "pakistan", "scotland",
    "south africa", "sri lanka", "uae", "united arab emirates", "united states", "usa",
    "west indies", "zimbabwe",
}
AUCTION_SEASON = re.compile(
    r"\b(?:(20\d{2}) (?:ipl )?(?:mega |player )?auctions?|auctions?(?: list)? (20\d{2}))\b",
)
RESERVE_LAKH = re.compile(r"\b(?:base|reserve) price (?:rs |inr )?(?:in )?lakhs?\b")
AUCTION_HEADING = re.compile(r"^(#{1,6})\s+(.+)$")
PDF_ENTRY_HEADER = re.compile(
    r"TATA IPL 20\d{2} Auction List.*?Reserve Price Rs Lakh(?: Franchise RTM \(if applicable\))?", re.I,
)
PDF_ENTRY_START = re.compile(r"(?<!\S)\d{1,3} \d{1,2} [A-Z]+\d+ ")
PDF_ENTRY_IDENTITY = re.compile(
    r"(.+?) (" + "|".join(sorted(COUNTRIES)) + r")(?: [A-Z.]+)? \d{1,2}/\d{1,2}/\d{4}\b", re.I,
)
PDF_ENTRY_RESERVE = re.compile(r"\b(?:capped|uncapped|associate) (\d+(?:\.\d+)?)(?: [A-Z]{2,4})?$", re.I)


def rupees(match: re.Match) -> int | None:
    unit = (match[2] or "").casefold()
    unit = unit.removesuffix("s")
    amount = Decimal(match[1].replace(",", "")) * UNITS.get(unit, 1)
    return int(amount) if 0 < amount == amount.to_integral_value() else None


def has_price_unit(match: re.Match) -> bool:
    return bool(match[2] or re.match(r"₹|INR|Rs\b", match[0], re.I))


def explicit_prices(snippet: str) -> list[int | None]:
    return [rupees(value) for value in PRICE.finditer(snippet) if has_price_unit(value)]


def auction_in_scope(url: str, lines: list[str]) -> bool:
    if not trusted_url(url, AUCTION_DOMAINS):
        return False
    path = normalized(unquote(urlsplit(url).path))
    opening = [line.strip() for line in lines[:20] if line.strip()]
    title = next((line for line in opening if line.startswith("# ")), next(iter(opening), ""))
    heading = normalized(plain(title))
    if not (trusted_url(url, ("iplt20.com",)) or contains(f"{path} {heading}", "ipl")
            or contains(heading, "indian premier league")):
        return False
    seasons = {first or second for text in (path, heading) for first, second in AUCTION_SEASON.findall(text)}
    return seasons == {"2025"}


def auction_citation(citation: Citation, pages: dict[str, list[str]], issues):
    lines = pages.get(citation.url)
    if not lines:
        return None
    end = citation.end_line or citation.line
    if not citation.line <= end <= min(len(lines), citation.line + 3):
        issues[citation.url].add("invalid_citation_lines")
        return None
    if not auction_in_scope(citation.url, lines):
        issues[citation.url].add("auction_scope_mismatch")
        return None
    return lines


def auction_record(citation: Citation, lines: list[str], player: str) -> tuple[str, list[str]]:
    # Outside the packed PDF, a record must carry its own fields on one line.
    records = [
        (index, record)
        for index in range(citation.line - 1, citation.end_line or citation.line)
        if not AUCTION_HEADING.match(lines[index]) and contains(normalized(record := plain(lines[index])), player)
    ]
    if len(records) != 1:
        return "", []
    index, snippet = records[0]
    headings: dict[int, str] = {}
    for line in lines[:index]:
        if heading := AUCTION_HEADING.match(line):
            level = len(heading[1])
            headings = {depth: title for depth, title in headings.items() if depth < level}
            headings[level] = plain(heading[2])
    return snippet, list(headings.values())


def packed_auction_entry(snippet: str, player: str) -> tuple[str | None, list[int]]:
    # The extract flattens rows but preserves each serial number, set number, and set code.
    body = PDF_ENTRY_HEADER.sub(" ", " ".join(snippet.split()))
    matches = []
    for row in PDF_ENTRY_START.split(body)[1:]:
        identity = PDF_ENTRY_IDENTITY.match(row)
        if identity and normalized(identity[1]) == player:
            matches.append((normalized(identity[2]), row))
    if len(matches) != 1:
        return None, []
    country, row = matches[0]
    reserve = PDF_ENTRY_RESERVE.search(row.rstrip())
    amount = Decimal(reserve[1]) * UNITS["lakh"] if reserve else None
    shown = [int(amount)] if amount and amount == amount.to_integral_value() else []
    return country, shown


def auction_facts(research: Research, pages, canonical):
    sales = defaultdict(dict)
    entries = defaultdict(dict)
    issues = defaultdict(set)
    for sale in research.sales:
        lines = auction_citation(sale.citation, pages, issues)
        price = PRICE.fullmatch(sale.price.strip())
        if not lines:
            continue
        if not price or not has_price_unit(price):
            issues[sale.citation.url].add("invalid_sale_price")
            continue
        snippet, headings = auction_record(sale.citation, lines, normalized(sale.player))
        text = normalized(snippet)
        franchise = normalized(sale.franchise)
        section = normalized(" ".join(headings))
        purchase_list = trusted_url(sale.citation.url, ("cricarcade.com",)) and contains(
            section, "every buy by franchise",
        )
        if not snippet or not franchise or (
            not contains(text, franchise) and not contains(section, franchise)
        ) or contains(text, "unsold") or not (
            purchase_list or contains(text, "sold") or contains(section, "sold players") or contains(section, "top buys")
        ):
            issues[sale.citation.url].add("sale_row_mismatch")
            continue
        amount = rupees(price)
        if not amount or explicit_prices(snippet) != [amount]:
            issues[sale.citation.url].add("sale_price_mismatch")
            continue
        name = canonical(sale.player)
        data = sales[normalized(name)].setdefault((amount, franchise), {
            "player": name, "franchise": sale.franchise, "sale_price_inr": amount, "evidence": [],
        })
        if (citation := sale.citation.model_dump(exclude_none=True)) not in data["evidence"]:
            data["evidence"].append(citation)
    for entry in research.entries:
        lines = auction_citation(entry.citation, pages, issues)
        price = PRICE.fullmatch(entry.reserve.strip())
        country = normalized(entry.country)
        if not lines:
            continue
        if not price or not has_price_unit(price) or country not in COUNTRIES:
            issues[entry.citation.url].add("invalid_auction_entry")
            continue
        player = normalized(entry.player)
        header = normalized(" ".join(lines[:20]))
        reserve_in_lakh = trusted_url(entry.citation.url, ("iplt20.com",)) and RESERVE_LAKH.search(header)
        packed = reserve_in_lakh and contains(header, "set first name surname country")
        reserve_price_identified = bool(reserve_in_lakh)
        if packed:
            snippet = " ".join(lines[entry.citation.line - 1:entry.citation.end_line or entry.citation.line])
            record_country, shown = packed_auction_entry(snippet, player)
            identity_matches = record_country == country
        else:
            snippet, headings = auction_record(entry.citation, lines, player)
            identity_matches = bool(snippet) and contains(normalized(snippet).replace(player, "", 1), country)
            shown = explicit_prices(snippet)
            context = normalized(" ".join([*headings, snippet]))
            reserve_price_identified |= any(contains(context, term) for term in ("base price", "reserve price"))
        if not identity_matches:
            issues[entry.citation.url].add("auction_entry_row_mismatch")
            continue
        if not reserve_price_identified:
            issues[entry.citation.url].add("reserve_price_not_identified")
            continue
        amount = rupees(price)
        if not shown and reserve_in_lakh and not packed:
            final_number = re.search(r"(\d+(?:\.\d+)?)\s*\|?\s*$", snippet)
            if final_number:
                shown = [rupees(PRICE.fullmatch(f"{final_number[1]} lakh"))]
        if not amount or shown != [amount]:
            issues[entry.citation.url].add("reserve_price_mismatch")
            continue
        data = entries[normalized(canonical(entry.player))].setdefault((country, amount), [])
        if (citation := entry.citation.model_dump(exclude_none=True)) not in data:
            data.append(citation)

    facts = []
    conflicts, unmatched, overseas = 0, 0, 0
    for player, offers in sales.items():
        reserves = entries.get(player, {})
        if len(offers) > 1 or len(reserves) > 1:
            conflicts += 1
            for citations in [*(offer["evidence"] for offer in offers.values()), *reserves.values()]:
                for citation in citations:
                    issues[citation["url"]].add("conflicting_auction_rows")
            continue
        if not reserves:
            unmatched += 1
            continue
        sale = next(iter(offers.values()))
        (country, reserve), evidence = next(iter(reserves.items()))
        if sale["sale_price_inr"] < reserve:
            conflicts += 1
            for citation in sale["evidence"] + evidence:
                issues[citation["url"]].add("sale_price_below_reserve")
            continue
        overseas += country != "india"
        facts.append(sale | {
            "scope": "ipl-2025", "country": country, "overseas": country != "india",
            "reserve_price_inr": reserve, "evidence": sale["evidence"] + evidence,
        })
    totals_confirmed = False
    for url, lines in pages.items():
        if not trusted_url(url, ("iplt20.com",)) or not auction_in_scope(url, lines):
            continue
        official = normalized(" ".join(lines))
        if contains(official, "overseas players sold 62") and re.search(
            r"(?<!overseas )\bplayers sold 182\b", official,
        ):
            totals_confirmed = True
        elif contains(official, "players sold"):
            issues[url].add("official_auction_totals_unverified")
    if (len(sales), overseas, unmatched, conflicts) == (182, 62, 0, 0) and totals_confirmed:
        return facts, [], issues
    return facts, [{
        "scope": "ipl-2025", "reason": "auction_not_reconciled", "sold_found": len(sales),
        "expected_sold": 182, "overseas_verified": overseas, "expected_overseas": 62,
        "unmatched_sales": unmatched, "conflicting_sales": conflicts, "official_totals_confirmed": totals_confirmed,
    }], issues


def verify(
    preset: str | None, raw_criteria: dict | None, *, limit: int,
    max_model_calls: int = DEFAULT_MAX_MODEL_CALLS,
    database: Path = DATA / "fixtures.sqlite", aliases: Path = DATA / "aliases_seed.json",
    research_agent=None, alias_judge=None, progress: Callable[[str], None] | None = None,
) -> dict:
    if progress:
        progress("Checking the local SQLite snapshot...")
    criteria, facts, gaps = load_snapshot(preset, raw_criteria, database)
    if progress:
        if not gaps:
            progress("Local evidence covers this question.")
        elif not limit:
            progress("Evidence gaps found. The Tavily request budget is zero.")
        elif not max_model_calls:
            progress("Evidence gaps found. The Nebius model-call budget is zero.")
        else:
            gap_label = "gap" if len(gaps) == 1 else "gaps"
            progress(f"Found {len(gaps)} evidence {gap_label}. Starting Tavily and Nebius research...")
    examples = json.loads(aliases.read_text(encoding="utf-8"))["players"]
    players = known_aliases(examples)

    def canonical(name):
        return players.get(normalized(name), name)

    for fact in facts:
        fact["player"] = canonical(fact["player"])
    used = failures = 0
    calls = []
    tavily_usage_calls = []
    nebius_usage = NebiusUsage(max_model_calls)
    match_researched = False
    if gaps and limit and max_model_calls:
        if research_agent is None:
            from .agent import research as run_agent
            research, tools, error = run_agent(criteria, gaps, limit, progress=progress, nebius_usage=nebius_usage)
        else:
            research, tools, error = research_agent(criteria, gaps, limit)
        if progress:
            progress("Checking retrieved evidence...")
        used, failures = tools.used, tools.failures
        tavily_usage_calls = tools.usage_calls
        if criteria.event:
            extras, gaps, issues = auction_facts(research, tools.pages, canonical)
        else:
            extras, gaps, issues = match_facts(criteria, gaps, research.scorecards, tools.pages, canonical)
            match_researched = bool(extras)
        calls = tools.call_log(issues)
        local_keys = {(row["scope"], row.get("innings"), normalized(row["player"])) for row in facts}
        facts.extend(
            row for row in extras if (row["scope"], row.get("innings"), normalized(row["player"])) not in local_keys
        )
        if gaps:
            stop = error or ("request_budget_reached" if used >= limit else "insufficient_tavily_evidence")
            gaps = [gap | {"research_stopped": stop} for gap in gaps]
    elif gaps:
        stop = "request_budget_reached" if not limit else MODEL_CALL_LIMIT
        gaps = [gap | {"research_stopped": stop} for gap in gaps]
    model_aliases, unresolved_aliases = [], []
    if criteria.event:
        qualifying = [
            row for row in facts if row["overseas"] and row["sale_price_inr"] == row["reserve_price_inr"]
        ]
    else:
        if match_researched:
            alias_stop = {}

            def judge_aliases(pairs, examples):
                if alias_judge is not None:
                    return alias_judge(pairs, examples)
                from .agent import resolve_player_aliases

                if progress:
                    progress(f"Checking {len(pairs)} possible player aliases with Nebius...")
                try:
                    return resolve_player_aliases(pairs, examples, nebius_usage=nebius_usage)
                except ModelCallLimitExceeded:
                    alias_stop["research_stopped"] = MODEL_CALL_LIMIT
                    return None

            model_aliases, unresolved_aliases = resolve_match_aliases(facts, criteria.minimum, examples, judge=judge_aliases)
            gaps.extend(
                {"scope": "player_identity", "team": item["team"], "names": item["names"], "reason": item["reason"],
                 **alias_stop}
                for item in unresolved_aliases if item["affects_answers"]
            )
        qualifying = [row for row in facts if row["value"] >= criteria.minimum]
    answers = {normalized(row["player"]): row["player"] for row in qualifying}
    return {
        "version": 1, "criteria": criteria.model_dump(exclude_none=True), "coverage": "partial" if gaps else "complete",
        "answers": [answers[key] for key in sorted(answers)],
        "facts": sorted(facts, key=lambda row: (row["scope"], row.get("innings", 0), normalized(row["player"]))),
        "player_aliases": model_aliases, "unresolved_player_aliases": unresolved_aliases,
        "gaps": gaps, "tavily": {"used": used, "limit": limit, "failed": failures, "calls": calls},
        "usage": usage_report(tavily_usage_calls, nebius_usage),
    }
