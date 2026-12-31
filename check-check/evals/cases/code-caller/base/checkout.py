"""Order totals, in euros."""
from shipping import shipping_cost


def order_total(items, weight_kg):
    """Return the amount to charge in euros. Each item is (price in euros, quantity)."""
    goods = sum(price * quantity for price, quantity in items)
    return round(goods + shipping_cost(weight_kg), 2)
