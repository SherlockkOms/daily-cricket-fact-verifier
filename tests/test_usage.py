from types import SimpleNamespace

import pytest

from daily_cricket_facts import tavily_tools, usage


@pytest.mark.parametrize("successful,reported", [(2, 0), (5, 2)])
def test_tavily_tracks_reported_and_amortized_usage(monkeypatch, successful, reported):
    times = iter([1.0, 1.05, 2.0, 2.25])
    monkeypatch.setattr(tavily_tools, "perf_counter", lambda: next(times))
    urls = [f"https://cricbuzz.com/scorecard/{index}" for index in range(5)]

    def search(query, *, include_usage, **kwargs):
        assert include_usage is True
        return {"usage": {"credits": 1}, "response_time": "0.03", "results": [{"url": url} for url in urls]}

    def extract(targets, *, include_usage, **kwargs):
        assert include_usage is True
        assert targets == urls
        results = [{"url": url, "raw_content": "scorecard"} for url in urls[:successful]]
        return {
            "usage": {"credits": reported}, "response_time": 0.20, "results": results,
            "failed_results": [{"url": url} for url in urls[successful:]],
        }

    tools = tavily_tools.TavilyTools(SimpleNamespace(search=search, extract=extract), 5, tavily_tools.MATCH_DOMAINS)
    tools.tavily_search("scorecard")
    tools.tavily_extract(urls)
    tools.tavily_search("scorecard")
    tools.tavily_extract(urls)  # Cached and unavailable URLs don't dispatch another request.
    report = usage.usage_report(tools.usage_calls, usage.NebiusUsage())
    tavily = report["tavily"]
    assert tavily["requests"] == 2
    assert tavily["latency_ms"] == 300.0
    assert [call["provider_response_time_s"] for call in tavily["calls"]] == [0.03, 0.2]
    assert tavily["reported_credits"] == 1 + reported
    assert tavily["reported_extract_credits"] == reported
    assert tavily["amortized_extract_credits"] == successful * 0.4
    assert tavily["estimated_credits"] == 1 + successful * 0.4
    assert report["total_estimated_usd"] == pytest.approx((1 + successful * 0.4) * 0.008)


def test_tavily_failed_request_tracks_latency_with_unknown_credits(monkeypatch):
    times = iter([1.0, 1.5])
    monkeypatch.setattr(tavily_tools, "perf_counter", lambda: next(times))

    def search(*args, **kwargs):
        raise TimeoutError("private provider error")

    tools = tavily_tools.TavilyTools(SimpleNamespace(search=search), 2, tavily_tools.MATCH_DOMAINS)
    assert tools.tavily_search("scorecard")["error"] == "Tavily request failed"
    report = usage.usage_report(tools.usage_calls, usage.NebiusUsage())
    assert tools.used == tools.failures == 1
    assert report["tavily"]["latency_ms"] == 500.0
    assert report["tavily"]["reported_credits"] is None
    assert report["total_estimated_usd"] is None
    assert "private provider error" not in str(report)


@pytest.mark.parametrize("model,expected", [
    ("deepseek-ai/DeepSeek-V4.1-Flash-1017-fast", 0.9672),
    ("deepseek-ai/DeepSeek-V4.1-Flash-1017", 0.4836),
    ("unlisted-model", None),
])
def test_nebius_prices_cached_input_and_counts_reasoning_once(monkeypatch, model, expected):
    times = iter([3.0, 3.125])
    monkeypatch.setattr(usage, "perf_counter", lambda: next(times))
    meter = usage.NebiusUsage(1)
    with meter.model_call(model, "aliases") as call:
        usage.record_nebius_reply(call, SimpleNamespace(
            llm_output={"token_usage": {
                "prompt_tokens": 1_000_000, "prompt_tokens_details": {"cached_tokens": 600_000},
                "completion_tokens": 300_000, "completion_tokens_details": {"reasoning_tokens": 200_000},
                "total_tokens": 1_300_000,
            }},
            generations=[SimpleNamespace(generation_info={"finish_reason": "stop"})],
        ))
    with pytest.raises(usage.ModelCallLimitExceeded, match="model_call_limit"):
        with meter.model_call(model, "research"):
            pytest.fail("A blocked call must not dispatch")

    report = usage.usage_report([], meter)
    nebius = report["nebius"]
    assert nebius["model_calls"] == 1
    assert nebius["cached_input_tokens"] == 600_000
    assert nebius["reasoning_tokens"] == 200_000
    assert nebius["total_tokens"] == 1_300_000
    assert nebius["latency_ms"] == 125.0
    assert nebius["estimated_usd"] == report["total_estimated_usd"] == expected
    assert nebius["calls"][0]["pricing"] == ("unknown" if expected is None else "list_price")


@pytest.mark.parametrize("stop_reason", ["nebius_timeout", "agent_step_limit"])
def test_existing_research_stop_reasons_survive_metering(monkeypatch, stop_reason):
    from httpx import Request
    from langgraph.errors import GraphRecursionError
    from openai import APITimeoutError

    from daily_cricket_facts import agent, verification

    def timeout(*args, **kwargs):
        raise APITimeoutError(request=Request("POST", "https://example.invalid"))

    def step_limit(*args, **kwargs):
        raise GraphRecursionError("test graph step limit")

    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr(agent, "provider_settings", lambda *names: {
        "NEBIUS_API_KEY": "unused", "NEBIUS_BASE_URL": "https://example.invalid",
        "NEBIUS_MODEL": "deepseek-ai/DeepSeek-V4.1-Flash-1017-fast", "TAVILY_API_KEY": "unused",
    })
    if stop_reason == "nebius_timeout":
        monkeypatch.setattr(agent.ChatOpenAI, "_generate", timeout)
    else:
        monkeypatch.setattr(agent, "build_agent", lambda *args, **kwargs: SimpleNamespace(invoke=step_limit))
    report = verification.verify("t20-2012-final-wickets", None, limit=5, max_model_calls=1)
    assert report["gaps"][0]["research_stopped"] == stop_reason
    nebius = report["usage"]["nebius"]
    if stop_reason == "nebius_timeout":
        assert nebius["model_calls"] == nebius["failed_calls"] == 1
        assert nebius["calls"][0]["latency_ms"] >= 0
        assert report["usage"]["total_estimated_usd"] is None
    else:
        assert nebius["model_calls"] == 0
