"""A part of test_rc_clones__doubts.py: one cause is named once: the choice of rules and the setting."""
import unittest

from test_rc_clones__doubts import OneCauseCase


class OneCauseWithOptions(OneCauseCase):
    def test_one_cause_is_told_once(self):
        self.assert_told_once("options")


if __name__ == "__main__":
    unittest.main()
