"""python -m raccode.files: the command line of api.py."""
import sys

from raccode.files.api import main
from raccode.runtime import stay_offline

if __name__ == "__main__":
    stay_offline()
    sys.exit(main())
