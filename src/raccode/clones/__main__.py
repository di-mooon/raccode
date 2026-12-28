"""python -m raccode.clones: the same as raccode clones."""
import sys

from raccode.clones.api import main
from raccode.runtime import stay_offline

if __name__ == "__main__":
    stay_offline()
    sys.exit(main())
