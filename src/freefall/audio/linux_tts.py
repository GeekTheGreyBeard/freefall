"""Local Linux speech. Run with python -m freefall.audio.linux_tts and text on stdin."""
from __future__ import annotations

import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .sources import PLATFORM


class _Cancelled(Exception):
    pass


def _run(command: list[str], text: str = "", *, managed: bool = False) -> bool:
    # In managed mode the Rust parent holds stdin open until stop or shutdown.
    # Reap our own player/synthesizer before returning, including on cancellation.
    try:
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as child:
            deadline = time.monotonic() + 60
            data = text.encode()
            try:
                while time.monotonic() < deadline:
                    if managed and select.select([sys.stdin], [], [], 0)[0]:
                        raise _Cancelled
                    try:
                        child.communicate(data, timeout=0.05 if managed else 60)
                        return child.returncode == 0
                    except subprocess.TimeoutExpired:
                        data = None
                return False
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
    except (OSError, subprocess.SubprocessError):
        return False


def say(text: str, directory: Path | None = None, *, managed: bool = False) -> str:
    """Blocking playback. Return the engine used, or 'text' for silent fallback."""
    text = text.strip()
    if not text or PLATFORM != "linux":
        return "text"
    roots = [directory] if directory else [
        Path.home() / ".local/share/freefall/piper",
        Path(sys.prefix) / "share/freefall/piper",
    ]
    player = shutil.which("pw-play") or shutil.which("paplay") or shutil.which("aplay")
    for root in roots:
        candidates = (root / "piper", root / "bin/piper", root / "piper/piper",
                      Path(sys.executable).parent / "piper")
        binary = next((str(p) for p in candidates if p.is_file() and os.access(p, os.X_OK)), None)
        binary = binary or shutil.which("piper")
        model = next((p for p in sorted(root.glob("*.onnx")) if p.with_suffix(".onnx.json").is_file()), None)
        if binary and model and player:
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    wav = Path(tmp) / "speech.wav"
                    if (_run([binary, "-m", str(model), "-f", str(wav)], text, managed=managed)
                            and wav.stat().st_size > 44 and _run([player, str(wav)], managed=managed)):
                        return "piper"
            except OSError:
                pass
    espeak = shutil.which("espeak-ng")
    return "espeak-ng" if espeak and _run([espeak, "--stdin"], text, managed=managed) else "text"


if __name__ == "__main__":
    if "--managed" in sys.argv:
        try:
            print(say(sys.stdin.readline(), managed=True))
        except _Cancelled:
            print("cancelled")
    else:
        print(say(sys.stdin.read()))
