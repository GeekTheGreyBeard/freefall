# Freefall: one-word entry points. Everything stays inside this folder (.venv, app/build).
PY := .venv/bin/python
OS := $(shell uname -s)
CLI := $(PY) -m freefall.cli

.PHONY: app app-debug app-stable brain-only open brain doctor demo test test-python test-swift clean help

help:
	@echo "make linux       Python 3.12 brain, Linux release client and available tray"
	@echo "make app         Python brain + Freefall.app in one go (scripts/install.sh)"
	@echo "make app-debug   same, with a faster debug build of the app"
	@echo "make app-stable  same, signed with a local identity so rebuilds keep macOS permissions"
	@echo "make open        open app/build/Freefall.app"
	@echo "make doctor      check permissions, keys and models, with fixes in plain words"
	@echo "make demo        safe dry run in the terminal with the scripted demo model (no key)"
	@echo "make brain       run the brain on ws://127.0.0.1:8765 (the app starts one by itself)"
	@echo "make test        Python tests and Swift tests"
	@echo "make test-all    brain, macOS, Windows and Linux clients, protocol (clients/MONOREPO.md)"
	@echo "make clean       remove .venv and build output"

app:
	scripts/install.sh

app-debug:
	scripts/install.sh --debug

app-stable:
	FREEFALL_LOCAL_SIGN=1 scripts/install.sh

.PHONY: linux
linux:
	scripts/install-linux.sh

ifeq ($(OS),Linux)
brain-only venv:
	@scripts/install-linux.sh --brain

$(PY): venv
else
brain-only:
	scripts/install.sh --brain

$(PY):
	scripts/install.sh --brain
endif

open:
	open app/build/Freefall.app

brain: $(PY)
	$(CLI) serve

doctor: $(PY)
	@$(CLI) doctor $(DOCTOR_ARGS)

ifeq ($(OS),Linux)
demo: venv
	cargo build --release --locked --manifest-path $(CLIENTS) -p freefall-linux
	$(PY) packaging/linux/demo.py
else
demo: $(PY)
	$(CLI) run --provider fake:demo --decider local --text "show me a dry run"
endif

test: test-python test-swift

test-python: $(PY)
	$(PY) -m pip install --quiet --disable-pip-version-check -e '.[dev]' 2>/dev/null || uv pip install --quiet --python $(PY) -e '.[dev]'
	$(PY) -m pytest -p no:cacheprovider

test-swift:
	app/scripts/test.sh

clean:
	rm -rf .venv app/build app/.build

# ---------------------------------------------------------------- monorepo parts (clients/MONOREPO.md)
# These targets never write the installed app's brain path: `make venv` builds
# .venv for tests only.
CLIENTS := clients/Cargo.toml

.PHONY: venv test-all test-brain test-protocol test-clients test-windows test-linux test-macos build-clients

ifneq ($(OS),Linux)
venv:
	@if [ ! -x $(PY) ]; then if command -v uv >/dev/null 2>&1; then uv venv --quiet --python ">=3.11" .venv; else python3 -m venv .venv; fi; fi
	@if command -v uv >/dev/null 2>&1; then uv pip install --quiet --python $(PY) -e '.[dev]'; else $(PY) -m pip install --quiet --disable-pip-version-check -e '.[dev]'; fi

endif

test-all: test-brain test-macos test-clients

test-brain: venv
ifeq ($(OS),Linux)
	# The trusted-executable fixtures must start without group write access.
	umask 077 && $(PY) -m pytest -p no:cacheprovider
else
	$(PY) -m pytest -p no:cacheprovider
endif

test-protocol: venv
	$(PY) -m pytest -p no:cacheprovider tests/test_protocol_spec.py
	app/scripts/test.sh --filter ProtocolSpecTests
	cargo test --locked --manifest-path $(CLIENTS) -p freefall-client-core --test spec

test-clients: venv
	FREEFALL_PYTHON=$(abspath $(PY)) cargo test --locked --manifest-path $(CLIENTS)

test-windows:
	cargo test --locked --manifest-path $(CLIENTS) -p freefall-windows

ifeq ($(OS),Linux)
test-linux: venv
	$(PY) -m pytest -p no:cacheprovider $(wildcard tests/test_linux*.py tests/test_secrets*.py)
else
test-linux:
endif
	cargo test --locked --manifest-path $(CLIENTS) -p freefall-linux

test-macos:
	app/scripts/test.sh

build-clients:
	cargo build --locked --release --manifest-path $(CLIENTS)

