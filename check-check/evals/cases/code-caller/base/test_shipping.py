import pytest

from shipping import shipping_cost


def test_prices_in_euros():
    assert shipping_cost(2) == 4.90
    assert shipping_cost(3) == 9.90


def test_weight_must_be_positive():
    with pytest.raises(ValueError):
        shipping_cost(0)
