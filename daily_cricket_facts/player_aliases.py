"""Resolve potential player aliases within the verified facts for one question."""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from itertools import combinations
from typing import Literal

from pydantic import BaseModel, ConfigDict


class AliasVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    pair_id: int
    verdict: Literal["same_player", "different_players", "uncertain"]


class AliasDecisions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    decisions: list[AliasVerdict]


def normalized(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.findall(r"[^\W_]+", value))


def name_parts(name: str) -> tuple[str, str, bool]:
    words = name.split()
    if len(words) < 2:
        return "", "", False
    surname_start = len(words) - 1
    while surname_start > 1 and words[surname_start - 1].casefold() in {
        "al", "da", "de", "del", "der", "di", "du", "la", "le", "van", "von",
    }:
        surname_start -= 1
    prefix = "".join(words[:surname_start]).replace(".", "")
    if prefix.isalpha() and prefix.isupper() and len(prefix) <= 4:
        return normalized(" ".join(words[surname_start:])), prefix.casefold(), True
    return normalized(" ".join(words[surname_start:])), normalized(words[0]), False


def nearly_same_name(left: str, right: str) -> bool:
    if min(len(left), len(right)) < 3 or abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        return sum(a != b for a, b in zip(left, right)) <= 1
    shorter, longer = sorted((left, right), key=len)
    return any(shorter == longer[:index] + longer[index + 1:] for index in range(len(longer)))


@dataclass
class Player:
    name: str
    team: str
    fixtures: set[str] = field(default_factory=set)
    qualifies: bool = False

    @property
    def key(self) -> tuple[str, str]:
        return normalized(self.team), normalized(self.name)


def resolve_match_aliases(facts, minimum, examples, judge=None):
    """Apply at most one batch of model verdicts to eligible, nonconflicting pairs."""
    players = {}
    for fact in facts:
        if not fact["team"]:
            continue
        key = normalized(fact["team"]), normalized(fact["player"])
        player = players.setdefault(key, Player(fact["player"], fact["team"]))
        player.fixtures.add(fact["scope"])
        player.qualifies |= fact["value"] >= minimum

    seeded = {normalized(example["canonical_name"]) for example in examples}
    groups = {}
    for player in players.values():
        surname, first, initials = name_parts(player.name)
        if surname and first:
            groups.setdefault((player.key[0], surname), []).append((player, first, initials))

    pairs = []
    for group in groups.values():
        for (left, left_first, left_initials), (right, right_first, right_initials) in combinations(group, 2):
            if left.fixtures & right.fixtures or (left_initials and right_initials):
                continue
            if left.key[1] in seeded and right.key[1] in seeded:
                continue
            if left_initials != right_initials:
                block, full = (left_first, right_first) if left_initials else (right_first, left_first)
                if full[0] not in block:
                    continue
            elif not nearly_same_name(left_first, right_first):
                continue
            # Prefer a trusted display name, then an observed full name, then the
            # spelling seen in more fixtures. Sort by spelling to break ties.
            canonical, alias = sorted(
                ((left, left_initials), (right, right_initials)),
                key=lambda item: (item[0].key[1] not in seeded, item[1], -len(item[0].fixtures), item[0].key[1]),
            )
            pairs.append((alias[0], canonical[0]))
    if not pairs:
        return [], []

    payload = [
        {
            "pair_id": number, "team": alias.team, "names": [alias.name, canonical.name],
            "fixtures": [sorted(alias.fixtures), sorted(canonical.fixtures)],
        }
        for number, (alias, canonical) in enumerate(pairs)
    ]
    decisions = {}
    duplicate_ids = set()
    verdicts = judge(payload, examples) if judge else None
    for decision in verdicts or []:
        if decision.pair_id in decisions:
            duplicate_ids.add(decision.pair_id)
        decisions[decision.pair_id] = decision.verdict
    for pair_id in duplicate_ids:
        decisions[pair_id] = "uncertain"

    # An approved edge cannot share a player with any other open candidate.
    # This prevents many-to-one and transitive merges through ambiguous names.
    open_pairs = Counter(
        player.key for number, pair in enumerate(pairs)
        if decisions.get(number) != "different_players" for player in pair
    )
    aliases, unresolved, changes = [], [], {}
    for number, (alias, canonical) in enumerate(pairs):
        verdict = decisions.get(number)
        if verdict == "different_players":
            continue
        if verdict == "same_player" and open_pairs[alias.key] == open_pairs[canonical.key] == 1:
            changes[alias.key] = canonical.name
            aliases.append({
                "alias": alias.name, "canonical_name": canonical.name, "team": alias.team,
                "alias_fixtures": sorted(alias.fixtures), "canonical_fixtures": sorted(canonical.fixtures),
                "source": "nebius",
            })
            continue
        if open_pairs[alias.key] > 1 or open_pairs[canonical.key] > 1:
            reason = "ambiguous_alias_candidates"
        elif verdict is None:
            reason = "alias_verdict_unavailable"
        else:
            reason = "uncertain_alias"
        unresolved.append({
            "names": [alias.name, canonical.name], "team": alias.team,
            "reason": reason, "affects_answers": alias.qualifies,
        })
    for fact in facts:
        if fact["team"]:
            key = normalized(fact["team"]), normalized(fact["player"])
            fact["player"] = changes.get(key, fact["player"])
    return aliases, unresolved
