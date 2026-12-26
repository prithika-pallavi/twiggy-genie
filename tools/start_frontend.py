"""Starts the website from PyCharm. PyCharm Community has no button for Node, so this small script is the button.

The first run installs the packages, which takes about a minute. Then open http://localhost:5173
The backend has to be running too, because the website gets everything from it.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


def prepare() -> tuple[str, str]:
    """Find Node and npm, and install the website's packages if they are missing."""
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node or not npm:
        raise SystemExit("Node.js is missing. Install the LTS version from https://nodejs.org, restart PyCharm and run this again.")

    version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
    major, minor = map(int, re.findall(r"\d+", version)[:2])
    if major < 20 or (major == 20 and minor < 19) or (major == 22 and minor < 12) or major == 21:
        raise SystemExit(f"This needs Node 20.19 or newer, and you have {version}. Install the LTS version from https://nodejs.org")

    # The last package that was added stands for all of them, so an older folder is brought up to date too.
    if not all((FRONTEND / "node_modules" / name).exists() for name in ("vite", "@playwright/test")):
        print("Installing the website's packages. This happens only once.", flush=True)
        if subprocess.call([npm, "ci"], cwd=FRONTEND) != 0:
            raise SystemExit("npm could not install the packages. The reason is in the lines above.")
    return node, npm


if __name__ == "__main__":
    try:
        node, _ = prepare()
        sys.exit(subprocess.call([node, "node_modules/vite/bin/vite.js"], cwd=FRONTEND))
    except KeyboardInterrupt:
        pass
