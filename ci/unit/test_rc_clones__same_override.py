"""A part of test_rc_clones__same.py: a copy names the difference: overrides."""
import unittest

from test_rc_clones__same import SameCase


class WhatDiffers(SameCase):
    def test_a_copy_names_what_differs(self):
        self.assert_names_what_differs("override")


if __name__ == "__main__":
    unittest.main()
