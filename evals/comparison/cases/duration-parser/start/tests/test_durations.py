import unittest

from app.durations import format_duration, parse_duration


class DurationTest(unittest.TestCase):
    def test_parse_simple(self):
        self.assertEqual(parse_duration("90s"), 90)
        self.assertEqual(parse_duration("1h30m"), 5400)

    def test_format_simple(self):
        self.assertEqual(format_duration(3661), "1h1m1s")


if __name__ == "__main__":
    unittest.main()
