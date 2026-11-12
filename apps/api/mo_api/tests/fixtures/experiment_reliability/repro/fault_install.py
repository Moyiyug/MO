"""A local installer failure surrogate. It never contacts an index."""

import os
import subprocess
import sys
import time
from pathlib import Path


if sys.argv[1] == "timeout":
    print("Read timed out [injected installer fault]", file=sys.stderr, flush=True)
    raise SystemExit(1)

child = subprocess.Popen([sys.executable, "-I", "-S", "-B", "-c", "import time; time.sleep(30)"])
print("fixture installer retry started", flush=True)
Path(".mo/install-retry-processes").write_text(f"{os.getpid()} {child.pid}", encoding="ascii")
time.sleep(30)
