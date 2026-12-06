"""Per-question model budget and December 2026 list-price estimates."""

from contextlib import contextmanager
from threading import Lock
from time import perf_counter


DEFAULT_MAX_MODEL_CALLS = 12
MODEL_CALL_LIMIT = "model_call_limit"
NEBIUS_PRICES = {
    "deepseek-ai/DeepSeek-V4.1-Flash-1017-fast": (0.60, 0.012, 2.40),
    "deepseek-ai/DeepSeek-V4.1-Flash-1017": (0.30, 0.006, 1.20),
}
TAVILY_USD_PER_CREDIT = 0.008
TOKEN_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens", "total_tokens")


class ModelCallLimitExceeded(Exception):
    pass


class NebiusUsage:
    def __init__(self, limit: int = DEFAULT_MAX_MODEL_CALLS):
        self.limit = limit
        self.calls = []
        self.lock = Lock()

    @contextmanager
    def model_call(self, model: str, phase: str):
        with self.lock:
            if len(self.calls) >= self.limit:
                raise ModelCallLimitExceeded(MODEL_CALL_LIMIT)
            call = {
                "model": model, "phase": phase, "status": "failed", "finish_reason": None,
                "pricing": "list_price" if model in NEBIUS_PRICES else "unknown", "estimated_usd": None,
                **dict.fromkeys(TOKEN_FIELDS),
            }
            self.calls.append(call)
        started = perf_counter()
        try:
            yield call
        finally:
            call["latency_ms"] = round((perf_counter() - started) * 1000, 3)

    def report(self) -> dict:
        calls = self.calls
        amounts = [call["estimated_usd"] for call in calls if call["estimated_usd"] is not None]
        tokens = {}
        for field in TOKEN_FIELDS:
            values = [call[field] for call in calls if call[field] is not None]
            tokens[field] = sum(values) if values or not calls else None
        return {
            "model_calls": len(calls), "max_model_calls": self.limit,
            "failed_calls": sum(call["status"] == "failed" for call in calls),
            "latency_ms": round(sum(call["latency_ms"] for call in calls), 3),
            **tokens,
            "estimated_usd": round(sum(amounts), 12) if len(amounts) == len(calls) else None,
            "calls": calls,
        }


def record_nebius_reply(call: dict, result) -> None:
    usage = (result.llm_output or {}).get("token_usage") or {}
    finish_reason = (result.generations[0].generation_info or {}).get("finish_reason")
    input_tokens = usage.get("prompt_tokens")
    output_tokens = usage.get("completion_tokens")
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
    reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
    prices = NEBIUS_PRICES.get(call["model"])
    call.update(
        status="succeeded", finish_reason=finish_reason, input_tokens=input_tokens,
        cached_input_tokens=cached, output_tokens=output_tokens, reasoning_tokens=reasoning,
        total_tokens=usage.get("total_tokens"),
    )
    if prices and input_tokens is not None and output_tokens is not None:
        input_rate, cache_rate, output_rate = prices
        # Price unreported cache usage at the ordinary input rate.
        cached = cached or 0
        call["estimated_usd"] = round(
            ((input_tokens - cached) * input_rate + cached * cache_rate + output_tokens * output_rate) / 1_000_000,
            12,
        )


def usage_report(tavily_calls: list[dict], nebius_usage: NebiusUsage) -> dict:
    estimates = [call["estimated_credits"] for call in tavily_calls if call["estimated_credits"] is not None]
    estimated_credits = round(sum(estimates), 6) if len(estimates) == len(tavily_calls) else None
    reported = [call["reported_credits"] for call in tavily_calls if call["reported_credits"] is not None]
    extracts = [call for call in tavily_calls if call["type"] == "extract"]
    reported_extracts = [call["reported_credits"] for call in extracts if call["reported_credits"] is not None]
    tavily_cost = round(estimated_credits * TAVILY_USD_PER_CREDIT, 12) if estimated_credits is not None else None
    nebius = nebius_usage.report()
    nebius_cost = nebius["estimated_usd"]
    return {
        "tavily": {
            "requests": len(tavily_calls), "latency_ms": round(sum(call["latency_ms"] for call in tavily_calls), 3),
            "reported_credits": round(sum(reported), 6) if reported or not tavily_calls else None,
            "requests_with_reported_credits": len(reported),
            "reported_extract_credits": round(sum(reported_extracts), 6) if reported_extracts or not extracts else None,
            "amortized_extract_credits": round(sum(call["amortized_extract_credits"] for call in extracts), 6),
            "estimated_credits": estimated_credits, "estimated_usd": tavily_cost, "calls": tavily_calls,
        },
        "nebius": nebius,
        "total_estimated_usd": round(tavily_cost + nebius_cost, 12) if None not in (tavily_cost, nebius_cost) else None,
        "pricing_as_of": "2026-12",
    }
