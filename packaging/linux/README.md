# Local Linux packages

Run `packaging/linux/build-appimage.sh` from the checkout on x86-64 Linux with
uv, Cargo, curl and mksquashfs. The script checks the type 2 runtime digest.
If the upstream continuous runtime changes, supply the reviewed file with
`APPIMAGE_RUNTIME=/path/to/runtime-x86_64`. The build includes managed Python
3.12 with a private package tree, the release client and the desktop icon.
Set `FREEFALL_TRAY` to a self-contained tray executable if the UI build uses
a different output path. Without a tray the default action is terminal doctor.

Run `dist/Freefall-x86_64.AppImage --demo` for an offline dry run or pass
`doctor --json` to check the desktop. Use `--client` to pass arguments directly
to the Rust client. On machines without FUSE mount permission, prefix the
command with `APPIMAGE_EXTRACT_AND_RUN=1`. The desktop and optional autostart
entries assume the image is available as `freefall` on PATH. Install those
entries only after including a tray. No build changes login settings.

For a local Flatpak build with flatpak-builder and the Freedesktop 25.08 SDK
and runtime already installed, use a fresh extraction directory.

```sh
(cd dist && ./Freefall-x86_64.AppImage --appimage-extract)
flatpak-builder dist/flatpak packaging/linux/ai.freefall.app.json
flatpak-builder --run dist/flatpak packaging/linux/ai.freefall.app.json freefall --demo
```

This experimental manifest reuses the local payload. Native libraries must
match the runtime. It uses Wayland portals and does not grant raw device
access. Host command-line utilities such as secret-tool and busctl may be
absent inside the sandbox. Neither recipe publishes a release.
