import unittest
from search import RateLimit
class Rate(unittest.TestCase):
    def test_rolling_limit(self):
        r=RateLimit(2,60)
        self.assertTrue(r.admit(0));self.assertTrue(r.admit(1));self.assertFalse(r.admit(59))
        self.assertTrue(r.admit(60));self.assertFalse(r.admit(60.5));self.assertTrue(r.admit(61))
