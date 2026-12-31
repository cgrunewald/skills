def discounted(price_cents, percent):
    """Return the price after a discount of 0 to 100 percent, rounded down to a cent."""
    if not 0 <= percent <= 100:
        raise ValueError("percent must be between 0 and 100")
    return price_cents * (100 - percent) // 100
