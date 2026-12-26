"""Builds the website and tests it in the Chrome that is installed on this computer.

It starts its own backend with an empty database, so nothing of yours is touched. It takes about a minute.
"""

import os
import subprocess
import sys
from pathlib import Path

from start_frontend import FRONTEND, prepare

if __name__ == "__main__":
    _, npm = prepare()
    # The tests start "python run.py", and that has to be this Python, with the packages in it.
    environment = os.environ | {"PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", "")}
    sys.exit(subprocess.call([npm, "test"], cwd=FRONTEND, env=environment))
