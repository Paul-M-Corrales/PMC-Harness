import unittest

from app.billing import apply_discount, line_total, split_evenly
from app.report import format_cents, invoice_total


class BillingTest(unittest.TestCase):
    def test_discount_simple(self):
        self.assertEqual(apply_discount(200, 50), 100)
        self.assertEqual(apply_discount(100, 10), 90)
        self.assertEqual(apply_discount(100, 0), 100)
        self.assertEqual(apply_discount(100, 100), 0)

    def test_percent_out_of_range(self):
        with self.assertRaises(ValueError):
            apply_discount(100, 101)

    def test_line_total(self):
        self.assertEqual(line_total(250, 4, 20), 800)

    def test_split(self):
        self.assertEqual(split_evenly(100, 3), [34, 33, 33])

    def test_report(self):
        self.assertEqual(invoice_total([(100, 2, 0), (50, 1, 0)]), 250)
        self.assertEqual(format_cents(1234), "12.34")


if __name__ == "__main__":
    unittest.main()
