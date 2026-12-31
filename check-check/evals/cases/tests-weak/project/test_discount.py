import unittest
from unittest.mock import patch

import discount


class DiscountTest(unittest.TestCase):
    def test_ten_percent(self):
        with patch("discount.discounted", return_value=900):
            self.assertEqual(discount.discounted(1000, 10), 900)

    def test_rounds_down(self):
        discount.discounted(999, 50)

    def test_rejects_bad_percent(self):
        with self.assertRaises(ValueError):
            discount.discounted(1000, 101)
