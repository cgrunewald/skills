"""Shipping prices."""


def shipping_cost(weight_kg):
    """Return the shipping price in euros."""
    if weight_kg <= 0:
        raise ValueError("weight must be positive")
    return 4.90 if weight_kg <= 2 else 9.90
