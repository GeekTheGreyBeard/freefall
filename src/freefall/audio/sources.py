"""Audio sources yielding mono PCM16 chunks: WAV files (real-time paced or
fast) and the live microphone (optional `voice` extra)."""
from __future__ import annotations

import array
import asyncio
import shutil
import wave
from contextlib import aclosing
from pathlib import Path
from typing import AsyncIterator

try:
    from ..platform import PLATFORM
except ModuleNotFoundError:  # Standalone lane until the shared module lands.
    from sys import platform as PLATFORM

CHUNK_MS = 30


def read_wav(path: str | Path) -> tuple[bytes, int]:
    """Return (mono PCM16LE bytes, sample_rate)."""
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("only 16-bit PCM WAV is supported")
        rate = w.getframerate()
        ch = w.getnchannels()
        frames = w.getnframes()
        data = w.readframes(frames)
        if len(data) != frames * ch * 2:
            raise ValueError("truncated PCM WAV: audio ends before the declared frame count")
    if ch == 1:
        return data, rate
    samples = array.array("h")
    samples.frombytes(data)
    mono = array.array("h", (sum(samples[i : i + ch]) // ch for i in range(0, len(samples), ch)))
    return mono.tobytes(), rate


def write_wav(path: str | Path, pcm: bytes, rate: int) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


def resample(pcm: bytes, src: int, dst: int) -> bytes:
    """Linear resampling of mono PCM16, good enough for speech."""
    if src == dst:
        return pcm
    s = array.array("h")
    s.frombytes(pcm)
    n = int(len(s) * dst / src)
    out = array.array("h", [0] * n)
    for i in range(n):
        pos = i * src / dst
        j = int(pos)
        frac = pos - j
        a = s[j] if j < len(s) else 0
        b = s[j + 1] if j + 1 < len(s) else a
        out[i] = int(a + (b - a) * frac)
    return out.tobytes()


async def wav_chunks(path: str | Path, realtime: bool = True, chunk_ms: int = CHUNK_MS) -> AsyncIterator[tuple[bytes, int]]:
    pcm, rate = read_wav(path)
    step = rate * chunk_ms // 1000 * 2
    for i in range(0, len(pcm), step):
        if realtime:
            await asyncio.sleep(chunk_ms / 1000)
        yield pcm[i : i + step], rate


async def _pulse_chunks(rate: int, blocksize: int) -> AsyncIterator[tuple[bytes, int]]:
    """PipeWire's Pulse compatibility server when PortAudio isn't installed."""
    proc = await asyncio.create_subprocess_exec(
        "parec", "--raw", "--format=s16le", "--channels=1", f"--rate={rate}", "--latency-msec=30",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        assert proc.stdout is not None
        while True:
            yield await proc.stdout.readexactly(blocksize * 2), rate
    except asyncio.IncompleteReadError as exc:
        raise RuntimeError("Check the default microphone in KDE Audio settings.") from exc
    finally:
        if proc.returncode is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
        # Drain stdout too: wait() can hang when the pipe transport paused reads.
        await proc.communicate()


async def mic_chunks(rate: int = 16000, chunk_ms: int = CHUNK_MS) -> AsyncIterator[tuple[bytes, int]]:
    """Live microphone via sounddevice (pip install 'freefall[voice]')."""
    blocksize = rate * chunk_ms // 1000
    if blocksize <= 0 or rate <= 0:
        raise ValueError("invalid microphone rate or chunk duration")
    loop = asyncio.get_running_loop()
    q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=100 if PLATFORM == "linux" else 0)

    def enqueue(data: bytes):
        if q.full():
            q.get_nowait()
        q.put_nowait(data)

    def cb(indata, frames, t, status):  # pragma: no cover - needs hardware
        loop.call_soon_threadsafe(enqueue, bytes(indata))

    try:
        import sounddevice as sd
    except (ImportError, OSError) as exc:
        if PLATFORM != "linux":
            raise RuntimeError("live mic needs the voice extra: pip install 'freefall[voice]'") from exc
        failure = exc
    else:
        try:
            stream = sd.RawInputStream(samplerate=rate, channels=1, dtype="int16",
                                       blocksize=blocksize, callback=cb)
        except sd.PortAudioError as exc:
            if PLATFORM != "linux":
                raise
            failure = exc
        else:
            with stream:
                while True:
                    yield await q.get(), rate
            return

    if not shutil.which("parec"):
        raise RuntimeError("Check the default input and install libportaudio2 or pulseaudio-utils.") from failure
    async with aclosing(_pulse_chunks(rate, blocksize)) as chunks:
        async for chunk in chunks:
            yield chunk
