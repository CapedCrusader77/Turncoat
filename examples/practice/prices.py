"""A tiny project for practice recordings. It has one mistake, on purpose."""


def total(prices: list[float], discount: float = 0.0) -> float:
    """The sum of all prices, less a discount from 0 (nothing off) to 1 (free)."""
    return sum(prices) * (1 - discount / 100)
