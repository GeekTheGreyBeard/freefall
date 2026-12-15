"""Run both halves of the offline demo with an ephemeral loopback listener."""
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory(dir=".venv") as data:
    with subprocess.Popen(
        [sys.executable, "clients/scripts/fake_brain.py", "--data-dir", data],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    ) as brain:
        try:
            prefix, port = brain.stdout.readline().split()
            if prefix != "PORT" or not port.isdecimal():
                raise SystemExit("The demo brain did not start.")
            result = subprocess.run([
                "clients/target/release/freefall-linux", "--fake", "--mode", "dry-run",
                "--brain", f"ws://127.0.0.1:{port}/v1/session", "--text", "show me a dry run",
            ], timeout=40)
        finally:
            brain.stdin.close()
            try:
                brain.wait(timeout=5)
            except subprocess.TimeoutExpired:
                brain.terminate()
        sys.exit(result.returncode)
