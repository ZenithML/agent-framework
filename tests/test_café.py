import unittest

class T(unittest.TestCase):
    def test_a(self):
        self.assertTrue(True)

    @unittest.skip("x")
    def test_b(self):
        pass
