"""Shipping prices."""


def shipping_cost(weight_kg):
    """Return the shipping price in cents."""
    if weight_kg <= 0:
        raise ValueError("weight must be positive")
    return 490 if weight_kg <= 2 else 990
