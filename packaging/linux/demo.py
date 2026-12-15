"""Run both halves of the offline demo with an ephemeral loopback listener."""
from pathlib import Path
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
packaged = (here / "fake_brain.py").is_file()
server = here / "fake_brain.py" if packaged else Path("clients/scripts/fake_brain.py")
client = here.parents[1] / "bin/freefall-linux" if packaged else Path("clients/target/release/freefall-linux")

with tempfile.TemporaryDirectory(dir=None if packaged else ".venv") as data:
    with subprocess.Popen(
        [sys.executable, "-I", "-B", server, "--data-dir", data],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    ) as brain:
        try:
            prefix, port = brain.stdout.readline().split()
            if prefix != "PORT" or not port.isdecimal():
                raise SystemExit("The demo brain did not start.")
            result = subprocess.run([
                client, "--fake", "--mode", "dry-run",
                "--brain", f"ws://127.0.0.1:{port}/v1/session", "--text", "show me a dry run",
            ], timeout=40)
        finally:
            brain.stdin.close()
            try:
                brain.wait(timeout=5)
            except subprocess.TimeoutExpired:
                brain.terminate()
        sys.exit(result.returncode)
