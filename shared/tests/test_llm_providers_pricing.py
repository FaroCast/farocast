from llm_providers.pricing import estimate_cost_usd


def test_known_model_computes_real_dollar_cost():
    # 1,000,000 input + 1,000,000 output tokens at gpt-4o's published
    # $2.50/$10.00 per-million rate is exactly $12.50.
    cost = estimate_cost_usd("gpt-4o", prompt_tokens=1_000_000, completion_tokens=1_000_000)
    assert cost == 12.50


def test_unpriced_model_returns_none_not_zero():
    assert estimate_cost_usd("llama3.1", prompt_tokens=500, completion_tokens=100) is None


def test_missing_usage_returns_none():
    assert estimate_cost_usd("gpt-4o", prompt_tokens=None, completion_tokens=100) is None
    assert estimate_cost_usd("gpt-4o", prompt_tokens=100, completion_tokens=None) is None
