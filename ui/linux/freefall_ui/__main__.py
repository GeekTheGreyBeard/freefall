"""freefall-ui entry point."""

from __future__ import annotations

import argparse
import os
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="freefall-ui", description="Freefall companion for Linux.")
    parser.add_argument("--socket", help="Control socket path. Defaults to $XDG_RUNTIME_DIR/freefall/control.sock.")
    parser.add_argument("--fake", action="store_true", help="Start the built-in fake control server.")
    parser.add_argument("--headless", action="store_true", help="Exercise the UI against the fake server and exit.")
    parser.add_argument("--shots", metavar="DIR", help="Write PNG screenshots to DIR and exit.")
    args = parser.parse_args(argv)
    if args.headless or args.shots:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    if args.shots:
        from freefall_ui.shots import render_shots

        return render_shots(args.shots)
    if args.headless:
        from freefall_ui.app import run_headless

        return run_headless(args.socket)
    from freefall_ui.app import Controller

    controller = Controller(args.socket, fake=args.fake)
    controller.start()
    return controller.app.exec()


if __name__ == "__main__":
    sys.exit(main())
