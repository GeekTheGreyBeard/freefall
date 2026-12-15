"""wlr-layer-shell client for the companion overlay.

Used on KDE Plasma and other compositors that advertise
zwlr_layer_shell_v1. GNOME never takes this path. If the connection or the
first configure fails, the caller uses the always-on-top window instead.

The surface is anchored to all four edges of each output, on the overlay
layer, with keyboard interactivity none. The input region stays empty
(click-through) until a confirmation pill is showing, and then it is only
that pill. Buffer scale follows the output scale.
"""

from __future__ import annotations

import mmap
import os
from dataclasses import dataclass, field

from freefall_ui.geometry import Rect, buffer_size
from freefall_ui.shell import (
    ANCHOR_ALL,
    EXCLUSIVE_ZONE_OVERLAY,
    KEYBOARD_NONE,
    KEYBOARD_ON_DEMAND,
    LAYER_NAMESPACE,
    LAYER_OVERLAY,
)


def premultiply_argb(raw: bytes | bytearray, width: int, height: int, stride: int) -> bytearray:
    """Qt ARGB32 (unpremultiplied BGRA) to wl_shm ARGB8888 (premultiplied)."""
    out = bytearray(raw)
    for y in range(height):
        row = y * stride
        for x in range(width):
            i = row + x * 4
            b, g, r, a = out[i], out[i + 1], out[i + 2], out[i + 3]
            if a == 255 or a == 0:
                continue
            out[i] = b * a // 255
            out[i + 1] = g * a // 255
            out[i + 2] = r * a // 255
    return out


@dataclass
class OutputState:
    name: str
    registry_name: int
    scale: int = 1
    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0
    proxy: object | None = None
    surface: object | None = None
    layer: object | None = None
    configured: bool = False
    serial: int = 0
    size: tuple[int, int] = (0, 0)
    pool_fd: int | None = None
    mapping: mmap.mmap | None = None
    buffer: object | None = None


@dataclass
class LayerSession:
    """Live zwlr_layer_shell_v1 session. `connect` is false when it cannot be used."""

    advertised: bool = False
    connected: bool = False
    outputs: list[OutputState] = field(default_factory=list)
    reason: str = ""
    _display: object | None = None
    _compositor: object | None = None
    _shm: object | None = None
    _layer_shell: object | None = None

    def connect(self) -> bool:
        if not os.environ.get("WAYLAND_DISPLAY"):
            self.reason = "No WAYLAND_DISPLAY."
            return False
        try:
            from pywayland.client import Display
            from pywayland.protocol.wayland import WlCompositor, WlOutput, WlShm

            from freefall_ui.wlr_layer_shell import ZwlrLayerShellV1, ZwlrLayerSurfaceV1
        except Exception as exc:  # pragma: no cover - import/environment
            self.reason = f"Wayland client unavailable ({exc.__class__.__name__})."
            return False

        try:
            display = Display()
            display.connect()
        except Exception as exc:
            self.reason = f"Could not connect to Wayland ({exc.__class__.__name__})."
            return False
        self._display = display
        registry = display.get_registry()
        pending: list[OutputState] = []

        def on_global(reg, name, interface, version):
            if interface == "wl_compositor":
                self._compositor = reg.bind(name, WlCompositor, min(int(version), 4))
            elif interface == "wl_shm":
                self._shm = reg.bind(name, WlShm, min(int(version), 1))
            elif interface == "zwlr_layer_shell_v1":
                self.advertised = True
                self._layer_shell = reg.bind(name, ZwlrLayerShellV1, min(int(version), 4))
            elif interface == "wl_output":
                proxy = reg.bind(name, WlOutput, min(int(version), 4))
                state = OutputState(name=f"output-{name}", registry_name=int(name), proxy=proxy)
                pending.append(state)

                def geometry(output, x, y, *_rest):
                    state.x, state.y = int(x), int(y)

                def mode(output, _flags, width, height, _refresh):
                    state.width, state.height = int(width), int(height)

                def scale(output, factor):
                    state.scale = max(1, int(factor))

                def named(output, output_name):
                    state.name = str(output_name)

                proxy.dispatcher["geometry"] = geometry
                proxy.dispatcher["mode"] = mode
                proxy.dispatcher["scale"] = scale
                proxy.dispatcher["name"] = named

        registry.dispatcher["global"] = on_global
        try:
            display.roundtrip()
            display.roundtrip()
        except Exception as exc:
            self.reason = f"Wayland roundtrip failed ({exc.__class__.__name__})."
            self.close()
            return False
        self.outputs = pending
        if self._layer_shell is None or self._compositor is None or self._shm is None:
            self.reason = "Compositor has no zwlr_layer_shell_v1."
            self.connected = False
            return False
        self.connected = True
        self.reason = "zwlr_layer_shell_v1 bound."
        # Keep the class referenced so the configure dispatcher stays valid.
        _ = ZwlrLayerSurfaceV1
        return True

    def map_outputs(self) -> None:
        if not self.connected:
            return
        from freefall_ui.wlr_layer_shell import ZwlrLayerSurfaceV1

        compositor = self._compositor
        shell = self._layer_shell
        assert compositor is not None and shell is not None
        for state in self.outputs:
            if state.layer is not None:
                continue
            surface = compositor.create_surface()
            layer = shell.get_layer_surface(surface, state.proxy, LAYER_OVERLAY, LAYER_NAMESPACE)
            state.surface = surface
            state.layer = layer

            def on_configure(layer_surface, serial, width, height, st=state):
                st.serial = int(serial)
                st.size = (int(width), int(height))
                st.configured = True
                layer_surface.ack_configure(int(serial))

            layer.dispatcher["configure"] = on_configure
            layer.set_anchor(ANCHOR_ALL)
            layer.set_exclusive_zone(EXCLUSIVE_ZONE_OVERLAY)
            layer.set_keyboard_interactivity(KEYBOARD_NONE)
            layer.set_size(0, 0)
            surface.commit()
        display = self._display
        assert display is not None
        display.roundtrip()

    def set_click_target(self, output_name: str, pill: Rect | None, logical_size: tuple[int, int]) -> None:
        """Empty input region is click-through. A pill rect receives the click."""
        state = self._output(output_name)
        if state is None or state.surface is None or self._compositor is None:
            return
        region = self._compositor.create_region()
        if pill is not None:
            clipped = pill.clip(*logical_size)
            if clipped is not None:
                region.add(int(clipped.x), int(clipped.y), int(clipped.width), int(clipped.height))
        state.surface.set_input_region(region)
        if state.layer is not None and state.configured:
            interactive = pill is not None
            state.layer.set_keyboard_interactivity(KEYBOARD_ON_DEMAND if interactive else KEYBOARD_NONE)

    def present(self, output_name: str, pixels: bytes, logical_w: int, logical_h: int, scale: int) -> bool:
        """Attach a premultiplied ARGB8888 buffer. pixels cover logical size times scale."""
        state = self._output(output_name)
        if state is None or state.surface is None or not state.configured or self._shm is None:
            return False
        bw, bh = buffer_size(logical_w, logical_h, scale)
        stride = bw * 4
        size = stride * bh
        if len(pixels) < size:
            return False
        self._ensure_buffer(state, bw, bh, stride, size)
        if state.mapping is None or state.buffer is None:
            return False
        state.mapping.seek(0)
        state.mapping.write(pixels[:size])
        state.surface.set_buffer_scale(max(1, int(scale)))
        state.surface.attach(state.buffer, 0, 0)
        state.surface.damage(0, 0, logical_w, logical_h)
        state.surface.commit()
        display = self._display
        if display is not None:
            display.flush()
        return True

    def close(self) -> None:
        display = self._display
        self._display = None
        self.connected = False
        for state in self.outputs:
            if state.mapping is not None:
                state.mapping.close()
                state.mapping = None
            if state.pool_fd is not None:
                try:
                    os.close(state.pool_fd)
                except OSError:
                    pass
                state.pool_fd = None
        if display is not None:
            try:
                display.disconnect()
            except Exception:
                pass

    def _output(self, name: str) -> OutputState | None:
        for state in self.outputs:
            if state.name == name:
                return state
        if name.isdigit():
            index = int(name)
            if 0 <= index < len(self.outputs):
                return self.outputs[index]
        return self.outputs[0] if self.outputs else None

    def _ensure_buffer(self, state: OutputState, width: int, height: int, stride: int, size: int) -> None:
        if state.mapping is not None and state.mapping.size() == size and state.buffer is not None:
            return
        if state.mapping is not None:
            state.mapping.close()
            state.mapping = None
        if state.pool_fd is not None:
            os.close(state.pool_fd)
        fd = os.memfd_create("freefall-overlay", 0)
        os.ftruncate(fd, size)
        state.pool_fd = fd
        state.mapping = mmap.mmap(fd, size)
        assert self._shm is not None
        pool = self._shm.create_pool(fd, size)
        from pywayland.protocol.wayland import WlShm

        state.buffer = pool.create_buffer(0, width, height, stride, int(WlShm.format.argb8888))
        pool.destroy()
