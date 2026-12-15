"""zwlr_layer_shell_unstable_v1 client bindings.

Opcodes match wlr-layer-shell-unstable-v1 (Drew DeVault, MIT-style licence
in the protocol XML). Only the requests the overlay sends are called;
get_popup is declared so later opcodes stay aligned.
"""

from __future__ import annotations

from pywayland.protocol.wayland import WlOutput, WlSurface
from pywayland.protocol_core import (
    Argument,
    ArgumentType,
    Global,
    Interface,
    Proxy,
    Resource,
)


class ZwlrLayerSurfaceV1(Interface):
    name = "zwlr_layer_surface_v1"
    version = 4


class ZwlrLayerSurfaceV1Proxy(Proxy[ZwlrLayerSurfaceV1]):
    interface = ZwlrLayerSurfaceV1

    @ZwlrLayerSurfaceV1.request(
        Argument(ArgumentType.Uint),
        Argument(ArgumentType.Uint),
    )
    def set_size(self, width: int, height: int) -> None:
        self._marshal(0, int(width), int(height))

    @ZwlrLayerSurfaceV1.request(
        Argument(ArgumentType.Uint),
    )
    def set_anchor(self, anchor: int) -> None:
        self._marshal(1, int(anchor))

    @ZwlrLayerSurfaceV1.request(
        Argument(ArgumentType.Int),
    )
    def set_exclusive_zone(self, zone: int) -> None:
        self._marshal(2, int(zone))

    @ZwlrLayerSurfaceV1.request(
        Argument(ArgumentType.Int),
        Argument(ArgumentType.Int),
        Argument(ArgumentType.Int),
        Argument(ArgumentType.Int),
    )
    def set_margin(self, top: int, right: int, bottom: int, left: int) -> None:
        self._marshal(3, int(top), int(right), int(bottom), int(left))

    @ZwlrLayerSurfaceV1.request(
        Argument(ArgumentType.Uint),
    )
    def set_keyboard_interactivity(self, keyboard_interactivity: int) -> None:
        self._marshal(4, int(keyboard_interactivity))

    @ZwlrLayerSurfaceV1.request(
        Argument(ArgumentType.Object),
    )
    def get_popup(self, popup) -> None:
        self._marshal(5, popup)

    @ZwlrLayerSurfaceV1.request(
        Argument(ArgumentType.Uint),
    )
    def ack_configure(self, serial: int) -> None:
        self._marshal(6, int(serial))

    @ZwlrLayerSurfaceV1.request()
    def destroy(self) -> None:
        self._marshal(7)
        self._destroy()

    @ZwlrLayerSurfaceV1.request(
        Argument(ArgumentType.Uint),
        version=2,
    )
    def set_layer(self, layer: int) -> None:
        self._marshal(8, int(layer))


class ZwlrLayerSurfaceV1Resource(Resource):
    interface = ZwlrLayerSurfaceV1

    @ZwlrLayerSurfaceV1.event(
        Argument(ArgumentType.Uint),
        Argument(ArgumentType.Uint),
        Argument(ArgumentType.Uint),
    )
    def configure(self, serial: int, width: int, height: int) -> None:
        self._post_event(0, serial, width, height)

    @ZwlrLayerSurfaceV1.event()
    def closed(self) -> None:
        self._post_event(1)


class ZwlrLayerSurfaceV1Global(Global):
    interface = ZwlrLayerSurfaceV1


ZwlrLayerSurfaceV1._gen_c()
ZwlrLayerSurfaceV1.proxy_class = ZwlrLayerSurfaceV1Proxy
ZwlrLayerSurfaceV1.resource_class = ZwlrLayerSurfaceV1Resource
ZwlrLayerSurfaceV1.global_class = ZwlrLayerSurfaceV1Global


class ZwlrLayerShellV1(Interface):
    name = "zwlr_layer_shell_v1"
    version = 4


class ZwlrLayerShellV1Proxy(Proxy[ZwlrLayerShellV1]):
    interface = ZwlrLayerShellV1

    @ZwlrLayerShellV1.request(
        Argument(ArgumentType.NewId, interface=ZwlrLayerSurfaceV1),
        Argument(ArgumentType.Object, interface=WlSurface),
        Argument(ArgumentType.Object, interface=WlOutput, nullable=True),
        Argument(ArgumentType.Uint),
        Argument(ArgumentType.String),
    )
    def get_layer_surface(self, surface, output, layer: int, namespace: str):
        return self._marshal_constructor(
            0, ZwlrLayerSurfaceV1, surface, output, int(layer), namespace
        )

    @ZwlrLayerShellV1.request()
    def destroy(self) -> None:
        self._marshal(1)
        self._destroy()


class ZwlrLayerShellV1Resource(Resource):
    interface = ZwlrLayerShellV1


class ZwlrLayerShellV1Global(Global):
    interface = ZwlrLayerShellV1


ZwlrLayerShellV1._gen_c()
ZwlrLayerShellV1.proxy_class = ZwlrLayerShellV1Proxy
ZwlrLayerShellV1.resource_class = ZwlrLayerShellV1Resource
ZwlrLayerShellV1.global_class = ZwlrLayerShellV1Global
