"""Smoke test of the Linux UI control socket in --fake mode (protocol/ui-control.v1.json)."""
import json, os, queue, socket, subprocess, sys, threading, time

SOCK = os.environ["FREEFALL_UI_SOCKET"]
BIN = sys.argv[1]
env = dict(os.environ)
proc = subprocess.Popen([BIN, "--fake", "--serve-ui", "--exit-after", "60"], env=env,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
try:
    for _ in range(100):
        if os.path.exists(SOCK):
            break
        time.sleep(0.05)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(SOCK)
    f = s.makefile("rwb")
    lines = queue.Queue()
    threading.Thread(target=lambda: [lines.put(l) for l in iter(f.readline, b"")], daemon=True).start()

    n = 0
    events = []

    def next_msg(timeout=5):
        return json.loads(lines.get(timeout=timeout))

    def send(method, params=None):
        global n
        n += 1
        rid = f"r{n}"
        f.write(json.dumps({"id": rid, "method": method, "params": params or {}}).encode() + b"\n")
        f.flush()
        while True:
            msg = next_msg()
            if "event" in msg:
                events.append(msg)
                print("EVENT", msg["event"], json.dumps(msg["data"])[:160])
            elif msg.get("id") == rid:
                print("RESP ", method, json.dumps(msg)[:220])
                return msg

    def drain(seconds, on_event=None):
        end = time.time() + seconds
        while time.time() < end:
            try:
                msg = next_msg(timeout=max(0.01, end - time.time()))
            except queue.Empty:
                return
            if "event" in msg:
                events.append(msg)
                print("EVENT", msg["event"], json.dumps(msg["data"])[:160])
                if on_event:
                    on_event(msg)

    send("hello", {"client": "smoke", "version": "1"})
    send("subscribe", {})
    send("status")
    send("apps.list")
    send("settings.get")
    send("secrets.has", {"name": "OPENROUTER_API_KEY"})
    send("secrets.set", {"name": "OPENROUTER_API_KEY", "value": "not-a-real-key"})
    send("secrets.has", {"name": "OPENROUTER_API_KEY"})
    send("doctor")
    send("session.start", {"text": "open the fixture and click Search", "mode": "dry-run"})

    def on_event(msg):
        if msg["event"] == "confirm.request":
            send("confirm.reply", {"confirm_id": msg["data"]["confirm_id"], "approved": True})

    drain(4.5, on_event)
    send("session.stop")
    send("status")
    names = [e["event"] for e in events]
    expected = {"state", "say", "label", "pointer.cue", "task", "ink", "confirm.request"}
    missing = expected - set(names)
    print("events:", sorted(set(names)))
    print("missing:", sorted(missing))
    assert not missing, missing
    s.close()
finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    print("--- server output ---")
    print(proc.stdout.read())
