import pytest

from shipping import shipping_cost


def test_prices_in_cents():
    assert shipping_cost(2) == 490
    assert shipping_cost(3) == 990


def test_weight_must_be_positive():
    with pytest.raises(ValueError):
        shipping_cost(0)
