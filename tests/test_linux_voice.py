import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from freefall.audio import linux_tts, sources
from freefall.audio.stt import FakeSTT
from freefall.audio.voice import transcribe_ptt

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux audio")


def test_sounddevice_blocks(monkeypatch):
    class Stream:
        def __init__(self, **opts):
            assert opts["channels"] == 1 and opts["dtype"] == "int16"
            assert opts["samplerate"] == 16000 and opts["blocksize"] == 480
            self.cb = opts["callback"]

        def __enter__(self):
            self.cb(bytes(960), 480, None, None)

        def __exit__(self, *args):
            pass

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(RawInputStream=Stream))
    asyncio.run(check_chunk())


async def check_chunk():
    chunks = sources.mic_chunks()
    assert await anext(chunks) == (bytes(960), 16000)
    await chunks.aclose()


@pytest.mark.parametrize("missing", [True, False])
def test_pulse_fallback_closes(monkeypatch, missing):
    closed = []

    async def start(*args, **kwargs):
        assert "--format=s16le" in args and "--channels=1" in args and "--rate=16000" in args
        reader = asyncio.StreamReader()
        reader.feed_data(bytes(960))
        return SimpleNamespace(stdout=reader, returncode=None, terminate=lambda: closed.append(True),
                               communicate=lambda: asyncio.sleep(0))

    def unavailable(**kwargs):
        raise RuntimeError("unsupported default ALSA device")

    sd = SimpleNamespace(RawInputStream=unavailable, PortAudioError=RuntimeError)
    monkeypatch.setitem(sys.modules, "sounddevice", None if missing else sd)
    monkeypatch.setattr(sources.shutil, "which", lambda name: name)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    asyncio.run(check_chunk())
    assert closed == [True]


def test_release_transcribes_once():
    stt = FakeSTT("one two three four")
    assert asyncio.run(transcribe_ptt(bytes(32000), stt)) == "one two three"
    assert not asyncio.run(transcribe_ptt(b"", stt))
    with pytest.raises(ValueError):
        asyncio.run(transcribe_ptt(b"x", stt))
    assert stt.calls == 1


def test_speech_order_and_private_stdin(monkeypatch, tmp_path):
    calls = []

    def run(cmd, text="", **kwargs):
        calls.append((cmd, text))
        if Path(cmd[0]).name == "piper":
            Path(cmd[-1]).write_bytes(bytes(60))
        return True

    monkeypatch.setattr(linux_tts, "_run", run)
    monkeypatch.setattr(linux_tts.shutil, "which", lambda name: name)
    (tmp_path / "voice.onnx").touch()
    (tmp_path / "voice.onnx.json").touch()
    assert linux_tts.say("--help", tmp_path) == "piper"
    assert calls[0][1] == "--help" and "--help" not in calls[0][0]
    assert calls[1][0][0] == "pw-play" and not Path(calls[1][0][-1]).exists()
    (tmp_path / "voice.onnx.json").unlink()
    assert linux_tts.say("--help", tmp_path) == "espeak-ng"
    assert calls[-1] == (["espeak-ng", "--stdin"], "--help")
    monkeypatch.setattr(linux_tts.shutil, "which", lambda _: None)
    assert linux_tts.say("hello", tmp_path) == "text"


def test_managed_speech_stops_child(monkeypatch):
    monkeypatch.setattr(linux_tts.select, "select", lambda *args: ([True], [], []))
    with pytest.raises(linux_tts._Cancelled):
        linux_tts._run([sys.executable, "-c", "import time; time.sleep(5)"], managed=True)
