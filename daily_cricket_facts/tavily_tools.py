"""The agent's only web tools, sharing one budget for the question."""

import json
import re
from collections.abc import Callable
from math import isfinite
from threading import Lock
from time import perf_counter
from urllib.parse import urlsplit, urlunsplit


MATCH_DOMAINS = ("icc-cricket.com", "espncricinfo.com", "cricinfo.com", "cricbuzz.com")
AUCTION_DOMAINS = ("iplt20.com", "cricarcade.com", *MATCH_DOMAINS[1:])


def trusted_url(url: str, domains: tuple[str, ...]) -> str | None:
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.scheme != "https" or parts.username is not None or parts.password is not None or parts.port is not None:
            return None
    except ValueError:
        return None
    if not any(host == domain or host.endswith(f".{domain}") for domain in domains):
        return None
    return urlunsplit(("https", host, parts.path, parts.query, ""))


def failed_urls(response: dict, *, include_empty_extracts: bool = False) -> list[str]:
    failed = [item["url"] for item in response.get("failed_results") or [] if item.get("url")]
    if include_empty_extracts:
        failed.extend(
            item["url"] for item in response.get("results") or [] if item.get("url")
            and (not isinstance(content := item.get("raw_content"), str) or not content.strip())
        )
    return list(dict.fromkeys(failed))


class TavilyTools:
    def __init__(
        self, client, limit: int, domains: tuple[str, ...], *,
        progress: Callable[[str], None] | None = None,
        match_query_allowed: Callable[[str], bool] | None = None,
        match_coverage_check: Callable[[dict[str, list[str]]], bool] | None = None,
    ):
        self.client = client
        self.limit = limit
        self.domains = domains
        self.progress = progress
        self.match_query_allowed = match_query_allowed
        self.match_coverage_check = match_coverage_check
        self.match_complete = False
        self.used = 0
        self.failures = 0
        self.calls: list[dict] = []
        self.usage_calls: list[dict] = []
        self.pages: dict[str, list[str]] = {}
        self.searches: dict[str, dict] = {}
        self.unavailable: set[str] = set()
        self.lock = Lock()

    def allowed_url(self, url: str) -> str | None:
        return trusted_url(url, self.domains)

    def _dispatch(self, action, operation, *args, **kwargs) -> dict | None:
        if self.used >= self.limit:
            return None
        self.used += 1
        target = args[0]
        call = {"type": action, "query" if action == "search" else "urls": target}
        if self.progress:
            self.progress(f"Tavily {action} (request {self.used}/{self.limit}) {json.dumps(target)}")
        started = perf_counter()
        try:
            response = operation(*args, include_usage=True, **kwargs)
        except Exception:
            response = {"error": "Tavily request failed"}
        latency_ms = round((perf_counter() - started) * 1000, 3)
        results = response.get("results") or []
        successful_extracts = len({
            item["url"] for item in results if item.get("url")
            and isinstance(content := item.get("raw_content"), str) and content.strip()
        }) if action == "extract" else 0
        # Advanced Extract accrues two credits per five successful URL extractions.
        amortized = successful_extracts * 2 / 5
        usage = response.get("usage")
        reported = usage.get("credits") if isinstance(usage, dict) else None
        if type(reported) not in (int, float) or not isfinite(reported) or reported < 0:
            reported = None
        try:
            provider_seconds = float(response.get("response_time"))
            if not isfinite(provider_seconds) or provider_seconds < 0:
                provider_seconds = None
        except (TypeError, ValueError, OverflowError):
            provider_seconds = None
        if "error" in response:
            estimated = reported
        elif action == "extract":
            estimated = amortized
        else:
            estimated = reported if reported is not None else 1  # Basic Search
        self.usage_calls.append({
            "type": action, "latency_ms": latency_ms, "provider_response_time_s": provider_seconds,
            "reported_credits": reported, "successful_extracts": successful_extracts,
            "amortized_extract_credits": amortized, "estimated_credits": estimated,
        })
        returned_urls = [item["url"] for item in results if item.get("url")]
        call.update(
            result_count=len(results),
            returned_urls=list(dict.fromkeys(returned_urls)),
            failed_urls=failed_urls(response, include_empty_extracts=action == "extract"),
        )
        if "error" in response:
            self.failures += 1
            response = response | {"error": "Tavily request failed"}
            call["error"] = response["error"]
        self.calls.append(call)
        if self.progress:
            count = len(results)
            label = "result" if count == 1 else "results"
            details = f"Tavily {action} returned {count} {label}."
            if "error" in call:
                details += " Request failed."
            if call["failed_urls"]:
                details += f" Failed URLs {json.dumps(call['failed_urls'])}"
            self.progress(details)
        return response

    def call_log(self, verification_issues: dict[str, set[str]]) -> list[dict]:
        calls = []
        for call in self.calls:
            rejections = {}
            if call["type"] == "extract":
                for url in call["returned_urls"]:
                    reasons = verification_issues.get(self.allowed_url(url))
                    if reasons:
                        rejections[url] = sorted(reasons)
            calls.append(call | {"verification_rejections": rejections} if rejections else call)
        return calls

    def tavily_search(self, query: str) -> dict:
        """Discover trusted source URLs. Search snippets cannot support facts."""
        key = " ".join(query.casefold().split())
        if not key:
            return {"error": "Search query is empty"}
        with self.lock:
            if self.match_complete:
                return {"match_coverage": "complete"}
            if self.match_query_allowed and not self.match_query_allowed(query):
                return {"error": "Search using the supplied fixture details and allowed publisher domains"}
            if key not in self.searches:
                domains = list(self.domains)
                if self.domains == AUCTION_DOMAINS:
                    if self.used == self.limit - 1 and any(
                        search.get("results") for search in self.searches.values()
                    ):
                        return {"error": "Use the remaining Tavily request to extract discovered auction URLs"}
                    sites = re.findall(r"(?:^|\s)site:([a-z0-9.-]+)(?=\s|$)", key)
                    if sites:
                        if not all(trusted_url(f"https://{site}", self.domains) for site in sites):
                            return {"error": "Search using allowed publisher domains"}
                        domains = list(dict.fromkeys(sites))
                response = self._dispatch(
                    "search", self.client.search, query, include_domains=domains,
                    search_depth="basic", max_results=8, timeout=30,
                )
                if response is None:
                    return {"error": "Tavily request budget exhausted"}
                if "error" in response:
                    return {"error": response["error"]}
                self.searches[key] = {"results": [
                    {"url": url, "title": item.get("title", "")}
                    for item in response.get("results") or []
                    if (url := self.allowed_url(item.get("url", "")))
                ]}
            return self.searches[key]

    def tavily_extract(self, urls: list[str]) -> dict:
        """Extract up to five trusted URLs previously returned by tavily_search."""
        allowed = list(dict.fromkeys(url for item in urls if (url := self.allowed_url(item))))[:5]
        with self.lock:
            pending = [url for url in allowed if url not in self.pages and url not in self.unavailable]
            error = None
            returned = []
            if self.match_complete:
                pending = []
            if pending:
                discovered = {item["url"] for search in self.searches.values() for item in search.get("results", [])}
                if any(url not in discovered for url in pending):
                    error = "Discover URLs with tavily_search before extracting them"
                pending = [url for url in pending if url in discovered]
            if pending:
                response = self._dispatch(
                    "extract", self.client.extract, pending, extract_depth="advanced", format="markdown", timeout=60,
                )
                if response is None:
                    error = "Tavily request budget exhausted"
                else:
                    error = response.get("error") or error
                    for item in response.get("results") or []:
                        url = self.allowed_url(item.get("url", ""))
                        content = item.get("raw_content")
                        if url and isinstance(content, str) and content.strip():
                            self.pages[url] = content.splitlines()
                            returned.append(url)
                    self.unavailable.update(
                        url for item in failed_urls(response, include_empty_extracts=True)
                        if (url := self.allowed_url(item)) in pending and url not in self.pages
                    )
                    if returned and self.match_coverage_check:
                        self.match_complete = self.match_coverage_check(self.pages)
                        if self.match_complete and self.progress:
                            self.progress("Match coverage verified from extracted scorecards.")
            return {
                "results": [
                    {"url": url, "lines": self._agent_excerpt(self.pages[url])}
                    for url in dict.fromkeys([*allowed, *returned]) if url in self.pages
                ],
                "failed_urls": [url for url in allowed if url not in self.pages],
                "error": error,
                "remaining_requests": self.limit - self.used,
                **({"match_coverage": "complete"} if self.match_complete else {}),
            }

    def _agent_excerpt(self, lines: list[str]) -> str:
        numbered = [(number, line.strip()) for number, line in enumerate(lines, 1) if line.strip()]
        if self.domains == MATCH_DOMAINS:
            # Python verifies the full scorecard. The model needs only enough to recognize the page and tables.
            excerpt = []
            for index, (number, line) in enumerate(numbered):
                inline_headers = list(re.finditer(r"Batter R B 4s 6s SR|Bowler O M R W NB WD ECO", line))
                if inline_headers:
                    excerpt.extend(
                        (number, line[max(0, header.start() - 100):header.end() + 150])
                        for header in inline_headers
                    )
                elif index < 12 or line.startswith(
                    ("# ", "| Batting", "| Bowling", "| Total", "Date & Time:", "BattingRB")
                ) or line in {"Batter", "Bowler"}:
                    excerpt.append((number, line[:300]))
            numbered = excerpt[:50]
        return "\n".join(f"{number}: {line}" for number, line in numbered)
