"""The work the checks of names may do for one file, counted in steps and not in seconds: one change gets one report on a slow and on a busy machine too.
A search that would run on stops there, and the report says what was not checked."""
import contextlib

STEPS_FOR_FILE = 60_000   # the file with the most of them in 80 projects takes a tenth of it


class OutOfSteps(Exception):
    """The question is given up, the hits found before it stay."""


class Budget:
    """Every check shares it, kept is what the questions of the file have answered so far."""

    def __init__(self, limit=STEPS_FOR_FILE):
        self.limit, self.steps, self.kept = limit, 0, {}

    def start(self):
        """A new file."""
        self.steps = 0
        self.kept.clear()

    def check(self):
        """Called where a search goes one step deeper."""
        self.steps += 1
        if self.steps > self.limit:
            raise OutOfSteps

    @contextlib.contextmanager
    def apart(self):
        """For an answer that stays for the whole run: which file asks first is a matter of how the files are spread over processes, so the work is not counted for it,
        and what the question learns on the way is not left to it."""
        steps, kept = self.steps, dict(self.kept)
        self.start()
        try:
            yield
        finally:
            self.steps = steps
            self.kept.clear()
            self.kept.update(kept)
