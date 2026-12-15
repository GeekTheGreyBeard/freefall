"""Local Linux speech. Run with python -m freefall.audio.linux_tts and text on stdin."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def _run(command: list[str], text: str = "") -> bool:
    try:
        subprocess.run(command, input=text.encode(), stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True, timeout=60)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def say(text: str, directory: Path | None = None) -> str:
    """Blocking playback. Return the engine used, or 'text' for silent fallback."""
    text = text.strip()
    if not text or sys.platform != "linux":
        return "text"
    root = directory or Path.home() / ".local/share/freefall/piper"
    binary = next((str(p) for p in (root / "piper", root / "bin/piper", root / "piper/piper")
                   if p.is_file() and os.access(p, os.X_OK)), None) or shutil.which("piper")
    model = next((p for p in sorted(root.glob("*.onnx")) if p.with_suffix(".onnx.json").is_file()), None)
    player = shutil.which("pw-play") or shutil.which("paplay") or shutil.which("aplay")
    if binary and model and player:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                wav = Path(tmp) / "speech.wav"
                if (_run([binary, "-m", str(model), "-f", str(wav)], text)
                        and wav.stat().st_size > 44 and _run([player, str(wav)])):
                    return "piper"
        except OSError:
            pass
    espeak = shutil.which("espeak-ng")
    return "espeak-ng" if espeak and _run([espeak, "--stdin"], text) else "text"


if __name__ == "__main__":
    print(say(sys.stdin.read()))
