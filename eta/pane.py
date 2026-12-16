"""eta-pane entry point: runs pane.sh with this install's eta first on PATH."""
import os
import sys
from pathlib import Path


def main():
    os.environ["PATH"] = os.path.dirname(sys.executable) + os.pathsep + os.environ.get("PATH", "")
    script = str(Path(__file__).with_name("pane.sh"))
    os.execv("/bin/bash", ["/bin/bash", script, *sys.argv[1:]])
