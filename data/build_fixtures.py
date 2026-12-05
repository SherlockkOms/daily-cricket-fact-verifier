"""Build the local SQLite fixture snapshot from public_seed.json."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile


DATA_DIR = Path(__file__).resolve().parent
OPTIONAL_MATCH_FIELDS = ("runner_up", "date", "date_source", "venue", "result", "in_local_snapshot")

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE matches (
    match_key TEXT PRIMARY KEY NOT NULL,
    year INTEGER NOT NULL,
    competition TEXT NOT NULL,
    stage TEXT NOT NULL,
    winner TEXT NOT NULL,
    runner_up TEXT,
    date TEXT,
    date_source TEXT,
    venue TEXT,
    result TEXT,
    coverage_status TEXT NOT NULL,
    fixture_in_local_db INTEGER NOT NULL,
    in_local_db INTEGER NOT NULL,
    in_local_snapshot INTEGER,
    needs_manual_verification INTEGER NOT NULL
);

CREATE TABLE match_teams (
    match_key TEXT NOT NULL REFERENCES matches(match_key),
    position INTEGER NOT NULL,
    team TEXT NOT NULL,
    PRIMARY KEY (match_key, position)
);

CREATE TABLE batting_rows (
    match_key TEXT NOT NULL REFERENCES matches(match_key),
    innings INTEGER NOT NULL,
    player_name TEXT NOT NULL,
    team TEXT NOT NULL,
    runs INTEGER NOT NULL,
    balls INTEGER NOT NULL,
    fours INTEGER NOT NULL,
    sixes INTEGER NOT NULL,
    PRIMARY KEY (match_key, innings, player_name)
);

CREATE TABLE innings_totals (
    match_key TEXT NOT NULL REFERENCES matches(match_key),
    innings INTEGER NOT NULL,
    team TEXT NOT NULL,
    runs INTEGER NOT NULL,
    wickets TEXT NOT NULL,
    PRIMARY KEY (match_key, innings)
);

CREATE TABLE presets (
    preset_key TEXT PRIMARY KEY NOT NULL,
    criteria_json TEXT NOT NULL
);
"""


def build_fixtures(seed_path: Path, output_path: Path) -> None:
    seed = json.loads(seed_path.read_text(encoding="utf-8"))
    # Replace the snapshot only after the new database has been built and closed.
    with NamedTemporaryFile(dir=output_path.parent, suffix=".sqlite", delete=False) as temp_file:
        database_path = Path(temp_file.name)
    try:
        with closing(sqlite3.connect(database_path)) as db, db:
            db.executescript(SCHEMA)
            for match in seed["matches"]:
                db.execute(
                    """INSERT INTO matches (
                        match_key, year, competition, stage, winner, runner_up,
                        date, date_source, venue, result, coverage_status,
                        fixture_in_local_db, in_local_db, in_local_snapshot,
                        needs_manual_verification
                    ) VALUES (
                        :match_key, :year, :competition, :stage, :winner, :runner_up,
                        :date, :date_source, :venue, :result, :coverage_status,
                        :fixture_in_local_db, :in_local_db, :in_local_snapshot,
                        :needs_manual_verification
                    )""",
                    dict.fromkeys(OPTIONAL_MATCH_FIELDS) | match,
                )
                match_key = match["match_key"]
                db.executemany(
                    "INSERT INTO match_teams (match_key, position, team) VALUES (?, ?, ?)",
                    ((match_key, position, team) for position, team in enumerate(match["teams"])),
                )
                db.executemany(
                    """INSERT INTO batting_rows (
                        match_key, innings, player_name, team, runs, balls, fours, sixes
                    ) VALUES (:match_key, :innings, :player_name, :team, :runs, :balls, :fours, :sixes)""",
                    (row | {"match_key": match_key} for row in match["batting_rows"]),
                )
                db.executemany(
                    """INSERT INTO innings_totals (match_key, innings, team, runs, wickets)
                    VALUES (:match_key, :innings, :team, :runs, :wickets)""",
                    (row | {"match_key": match_key} for row in match.get("innings_totals", ())),
                )
            db.executemany(
                "INSERT INTO presets (preset_key, criteria_json) VALUES (?, ?)",
                ((key, json.dumps(criteria)) for key, criteria in seed["presets"].items()),
            )
        database_path.replace(output_path)
    finally:
        database_path.unlink(missing_ok=True)


if __name__ == "__main__":
    output_path = DATA_DIR / "fixtures.sqlite"
    build_fixtures(DATA_DIR / "public_seed.json", output_path)
    print(f"Built {output_path}")
