import unittest

from prices import total


class TestTotal(unittest.TestCase):
    def test_without_a_discount(self) -> None:
        self.assertEqual(total([10, 20]), 30)

    def test_with_a_discount(self) -> None:
        self.assertEqual(total([50, 50], discount=0.1), 90)


if __name__ == "__main__":
    unittest.main()
