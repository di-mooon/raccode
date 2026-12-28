"""python ci/launch/project_rules.py: the command «raccode project-rules» on the sources of this clone (review_checks.py)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from review_checks import start  # noqa: E402

if __name__ == "__main__":
    sys.exit(start("project-rules"))
