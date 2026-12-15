"""ScreenCast worker shared with the Rust client.

Run in isolated system Python to use distro Gio/GStreamer typelibs even
when the brain runs in a different Python ABI. One session per source.
stdin carries JSON requests, stdout a length line then JPEG bytes.
"""
import fcntl
import io
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from PIL import Image

BUS = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
CAST = "org.freedesktop.portal.ScreenCast"
# Do not hold EOS behind a queued frame while the client is idle. The
# worker must see stream loss before it can serve that frame.
FRAME_SINK = "appsink name=frames sync=false max-buffers=1 drop=true wait-on-eos=false"


def token(key, replacement=None):
    folder = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state") / "freefall"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "portal-tokens.json"
    with (folder / ".portal.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(path.read_text()) if path.exists() else {}
        if replacement is None:
            return data.get(key)
        data[key] = replacement
        with tempfile.NamedTemporaryFile(dir=folder, delete=False, mode="w") as tmp:
            json.dump(data, tmp)
        os.replace(tmp.name, path)


def target_alive(pid, start_time):
    # Match ProcProbe's field 22 in clock ticks. The command may contain
    # spaces or parentheses. An unreaped process still has a stat file.
    try:
        fields = Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()
        return fields[0] not in (b"Z", b"X", b"x") and int(fields[19]) == start_time
    except (OSError, IndexError, ValueError):
        return False


class Portal:
    pending_loop = None
    binding = None

    def __init__(self, private, binding=None):
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gio, GLib, Gst

        self.binding = binding
        if binding and not target_alive(*binding):
            raise RuntimeError("The selected app closed or changed owner")
        Gst.init(None)
        self.gst = Gst
        self.glib = GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.closed = False
        # A portal crash need not close our bus connection or send Session.Closed.
        # Subscribe before CreateSession so a replacement cannot inherit this grant.
        self.bus.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus",
                                  "NameOwnerChanged", "/org/freedesktop/DBus",
                                  BUS, 0, self.owner_changed)
        self.pipes = []
        self.private = private
        var = GLib.Variant
        session = self.request("CreateSession", "(a{sv})", (), {
            "session_handle_token": var("s", "ff" + uuid.uuid4().hex)
        })
        self.handle = session["session_handle"]
        self.bus.signal_subscribe(BUS, "org.freedesktop.portal.Session", "Closed",
                                  self.handle, None, 0, self.on_close)
        # A window belongs to one app instance. Never restore a selection
        # from another binding or persist one before verifying its owner.
        key = "screencast-monitor"
        options = {"types": var("u", 2 if private else 1), "multiple": var("b", not private),
                   "persist_mode": var("u", 0 if private else 2)}
        restore = None if private else token(key)
        if restore:
            options["restore_token"] = var("s", restore)
        self.request("SelectSources", "(oa{sv})", (self.handle,), options)
        result = self.request("Start", "(osa{sv})", (self.handle, ""), {})
        self.streams = result["streams"]
        if not self.streams or (private and len(self.streams) != 1):
            raise RuntimeError("Select one window or the requested monitors")
        if any(p.get("source_type") != (2 if private else 1) for _, p in self.streams):
            raise RuntimeError("Portal did not verify the requested source type")
        if not private and result.get("restore_token"):
            token(key, result["restore_token"])

    def owner_changed(self, _conn, _sender, _path, _iface, _signal, params):
        _, previous, _ = params.unpack()
        if previous:  # Initial service activation has no previous owner.
            self.on_close()

    def on_close(self, *_):
        self.closed = True
        if self.pending_loop is not None:
            self.pending_loop.quit()

    def check_target(self, *_):
        if self.binding and not target_alive(*self.binding):
            self.on_close()
        return not self.closed

    def request(self, method, signature, args, options):
        glib = self.glib
        tag = "ff" + uuid.uuid4().hex
        options["handle_token"] = glib.Variant("s", tag)
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        path = f"{PATH}/request/{sender}/{tag}"
        loop = glib.MainLoop()
        answer = []

        def response(_conn, _sender, _path, _iface, _signal, params):
            answer.append(params.unpack())
            loop.quit()

        sub = self.bus.signal_subscribe(BUS, "org.freedesktop.portal.Request", "Response",
                                        path, None, 0, response)
        timer = glib.timeout_source_new_seconds(60)
        timer.set_callback(lambda *_: loop.quit())
        timer.attach()
        # The user can leave the picker open longer than the app lives.
        watch = None
        if self.binding:
            watch = glib.timeout_source_new(100)
            watch.set_callback(self.check_target)
            watch.attach()
        self.pending_loop = loop
        try:
            reply = self.bus.call_sync(BUS, PATH, CAST, method, glib.Variant(signature, (*args, options)),
                                       None, 0, 10000, None)
            if reply.unpack()[0] != path:
                raise RuntimeError("Unexpected portal request path")
            if not answer and not self.closed:
                loop.run()
            if not self.check_target():
                raise RuntimeError("Screen sharing stopped")
            if not answer or answer[0][0]:
                raise RuntimeError("Screen sharing denied, cancelled or timed out")
            return answer[0][1]
        finally:
            self.pending_loop = None
            self.bus.signal_unsubscribe(sub)
            timer.destroy()
            if watch:
                watch.destroy()

    def connect(self, node):
        reply, fds = self.bus.call_with_unix_fd_list_sync(
            BUS, PATH, CAST, "OpenPipeWireRemote", self.glib.Variant("(oa{sv})", (self.handle, {})),
            None, 0, 10000, None, None)
        fd = fds.get(reply.unpack()[0])
        gst = self.gst
        pipe = gst.parse_launch(f"pipewiresrc name=source fd={fd} path={int(node)} do-timestamp=true ! "
                                "videoconvert ! video/x-raw,format=RGB ! "
                                + FRAME_SINK)
        self.pipes.append((pipe, fd))
        source = pipe.get_by_name("source")
        configure_source(source, self.private)
        if pipe.set_state(gst.State.PLAYING) == gst.StateChangeReturn.FAILURE:
            raise RuntimeError("PipeWire could not start. Check the selected source and screen sharing.")

    def alive(self):
        context = self.glib.MainContext.default()
        while context.pending():
            context.iteration(False)
        if not self.check_target() or self.bus.is_closed():
            self.closed = True
            raise RuntimeError("Screen sharing stopped")
        for pipe, _ in self.pipes:
            flags = self.gst.MessageType
            if pipe.get_bus().pop_filtered(flags.ERROR | flags.EOS):
                self.closed = True
                raise RuntimeError("Screen sharing stopped")

    def grab(self, request):
        tiles = validate(self.streams, request)
        if not self.pipes:
            self.alive()
            for node, _ in self.streams:
                self.connect(node)
        self.alive()
        images = []
        # A static window may stop producing buffers. Dispatch portal closure
        # while waiting, with one five-second budget across all outputs.
        deadline = time.monotonic() + 5
        for pipe, _ in self.pipes:
            sink = pipe.get_by_name("frames")
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError("No PipeWire frame. Check screen sharing and the selected source.")
                sample = sink.emit("try-pull-sample", int(min(remaining, 0.05) * self.gst.SECOND))
                if sample is not None:
                    break
                self.alive()
            caps = sample.get_caps().get_structure(0)
            size = caps.get_value("width"), caps.get_value("height")
            buf = sample.get_buffer()
            images.append(Image.frombytes("RGB", size, buf.extract_dup(0, buf.get_size()),
                                          "raw", "RGB", (size[0] * 3 + 3) & ~3))
        self.alive()
        return compose(request["region"], tiles, images)

    def close(self):
        for pipe, fd in self.pipes:
            pipe.set_state(self.gst.State.NULL)
            os.close(fd)
        self.bus.call_sync(BUS, self.handle, "org.freedesktop.portal.Session", "Close",
                           None, None, 0, 2000, None)


def configure_source(source, private):
    # Older plugins lack on-disconnect. Never repeat a frame unless the
    # source can report disconnection, and never repeat Private pixels.
    if source.find_property("on-disconnect"):
        source.set_property("on-disconnect", "error")
        if not private and source.find_property("keepalive-time"):
            # An unchanged desktop may produce no damage for several seconds.
            source.set_property("keepalive-time", 250)


def validate(streams, request):
    tiles = []
    for _, props in streams:
        # KDE can expose the entire desktop as one positionless stream.
        desktop = request.get("desktop", request.get("region"))
        if ("pid" not in request and len(streams) == 1 and desktop
                and list(props.get("size", ())) == desktop[2:]
                and list(props.get("position", desktop[:2])) == desktop[:2]):
            return [desktop]
        if "position" not in props or "size" not in props:
            raise RuntimeError("Portal did not provide logical source geometry")
        rect = [*props["position"], *props["size"]]
        if request.get("pid") is not None:
            # Never infer identity from a title, dimensions or picker success.
            if props.get("pid") != request["pid"] or rect not in request["keep"]:
                raise RuntimeError("Portal cannot verify the selected window's process and bounds")
        tiles.append(rect)
    if not request.get("pid") and not all(r in tiles for r in request["required"]):
        raise RuntimeError("Select all requested monitors in the screen sharing dialog")
    return tiles


def compose(region, tiles, images):
    x, y, width, height = region
    canvas = Image.new("RGB", (width, height))
    for (left, top, w, h), image in zip(tiles, images, strict=True):
        if image.size != (w, h):
            image = image.resize((w, h), Image.Resampling.BILINEAR)
        canvas.paste(image, (left - x, top - y))
    return canvas


def wait_for_request(portal, stream):
    # Both clients wait for a complete JPEG before requesting another.
    # Keep processing revocation even when the client pauses indefinitely.
    poller = select.poll()
    poller.register(stream, select.POLLIN)
    while not poller.poll(100):
        portal.alive()


def worker():
    portal = None
    try:
        for line in sys.stdin.buffer:
            request = json.loads(line)
            private = "pid" in request
            binding = (request["pid"], request["start_time"]) if private else None
            if portal is None:
                portal = Portal(private, binding)
            if binding != portal.binding:
                raise RuntimeError("Capture scope changed")
            buf = io.BytesIO()
            portal.grab(request).save(buf, "JPEG", quality=85)
            # Session closure can arrive during composition or JPEG encoding.
            portal.alive()
            print(buf.tell(), flush=True)
            sys.stdout.buffer.write(buf.getbuffer())
            sys.stdout.buffer.flush()
            wait_for_request(portal, sys.stdin.buffer)
    except Exception as exc:
        print("error " + (str(exc) if type(exc) is RuntimeError else
                          "Check the ScreenCast portal, python3-gi, Pillow and GStreamer PipeWire plugins"),
              flush=True)
    finally:
        if portal:
            portal.close()


if __name__ == "__main__":
    worker()
    sys.exit()


class WaylandBackend:
    name = "portal-pipewire"

    def __init__(self):
        self.process = None
        self.lock = threading.Lock()
        self.failure = None
        self.desktop = None

    def close(self):
        if self.process:
            self.process.stdin.close()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process.stdout.close()
            self.process = None

    def grab(self, display, max_edge):
        from .backends import CaptureError
        from .gate import downscale

        rect = list(map(int, (display.x, display.y, display.width_pt, display.height_pt)))
        with self.lock:
            if self.failure:
                raise CaptureError(self.failure)
            try:
                if self.process is None:
                    self.process = subprocess.Popen(
                        ["/usr/bin/python3", "-I", __file__], stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                if self.desktop is None:
                    from .displays_linux import layout
                    rows = layout()
                    x, y = min(r[0] for r in rows), min(r[1] for r in rows)
                    self.desktop = [x, y, max(r[0] + r[2] for r in rows) - x,
                                    max(r[1] + r[3] for r in rows) - y]
                payload = json.dumps({"region": rect, "required": [rect], "desktop": self.desktop})
                self.process.stdin.write((payload + "\n").encode())
                self.process.stdin.flush()
                out = self.process.stdout
                line = out.readline().decode().strip()
                if not line.isdecimal() or int(line) > 128 << 20:
                    raise CaptureError(line or "ScreenCast worker stopped. Check system Python and Pillow.")
                return downscale(Image.open(io.BytesIO(out.read(int(line)))).convert("RGB"), max_edge)
            except (OSError, ValueError, RuntimeError) as exc:
                # Capturer retries every tick. Never reopen a denied picker.
                self.failure = str(exc) or "Screen sharing stopped"
                self.close()
                raise CaptureError(self.failure) from exc


def make_linux_backend(prefer="auto", exclude_bundle_ids=None):
    from .backends import CaptureError, MSSBackend
    from .displays_linux import wayland

    if exclude_bundle_ids:
        raise CaptureError("Linux cannot exclude apps from screen capture")
    if wayland():
        if prefer not in ("auto", "portal"):
            raise CaptureError("Wayland needs portal screen sharing. Use auto.")
        return WaylandBackend()
    if prefer not in ("auto", "mss") or not os.getenv("DISPLAY"):
        raise CaptureError("X11 capture needs DISPLAY and the mss backend")
    return MSSBackend()


def spectacle_diagnostic_size():
    """Explicit KDE one-shot diagnostic only. Never supply pixels to a session."""
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder) / "diagnostic.png"
        subprocess.run(["spectacle", "-b", "-n", "-o", str(output)], check=True,
                       timeout=15, capture_output=True)
        with Image.open(output) as image:
            return image.size
