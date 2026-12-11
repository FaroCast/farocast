"""Real, published per-token list pricing for the models this codebase
actually configures a provider to call, per ai-engg.md's "keep third-party
API cost per generated piece of content visible and bounded" requirement.

Deliberately a small, explicit table rather than a pricing-API integration:
Phase 1's actual model roster is short (docs/plan.md), and a wrong or
missing price must be visibly absent, never silently estimated from a
similar model's rate. Prices are USD per 1,000,000 tokens, input/output
priced separately since they differ for every provider here.
"""

from __future__ import annotations

from typing import Optional

# (input $/1M tokens, output $/1M tokens). Update when a provider changes
# published pricing; there is no live pricing API call here on purpose,
# see module docstring.
_PRICE_PER_MILLION_TOKENS: dict[str, tuple[float, float]] = {
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "claude-sonnet-4-5": (3.00, 15.00),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.00),
    # Ollama and other fully local/self-hosted backends have no metered
    # API cost; deliberately absent from this table rather than priced $0,
    # so a caller can tell "local, no cost" apart from "unpriced model".
}


def estimate_cost_usd(model: str, *, prompt_tokens: Optional[int], completion_tokens: Optional[int]) -> Optional[float]:
    """None when the model isn't in the table or either token count is
    unknown — never fabricate a cost figure for content that will surface
    in investor/beta-creator-facing metrics (project-details.md's
    no-fabricated-results rule)."""
    prices = _PRICE_PER_MILLION_TOKENS.get(model)
    if prices is None or prompt_tokens is None or completion_tokens is None:
        return None
    input_price, output_price = prices
    return round((prompt_tokens * input_price + completion_tokens * output_price) / 1_000_000, 6)
