# Aider chat started at 2026-12-05 07:12:03

#### user
Fix the median bug in stats.py: median([1, 2, 3]) works, but an even-length
list median([1, 2, 3, 4]) crashes. Add a regression test for the even case
and commit the fix.

#### assistant
I'll fix the median calculation in stats.py to handle even-length lists.

stats.py
<<<<<<< SEARCH
def median(values):
    return sorted(values)[len(values) // 2]
=======
def median(values):
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2
>>>>>>> REPLACE

#### user
now add tests/test_stats.py covering the even case

#### assistant
I'll add the regression test file.

tests/test_stats.py
<<<<<<< SEARCH
=======
import unittest

from stats import median


class TestMedian(unittest.TestCase):
    def test_even_length(self):
        self.assertEqual(median([1, 2, 3, 4]), 2.5)


if __name__ == "__main__":
    unittest.main()
>>>>>>> REPLACE
