"""End-to-end dry run through the UI control socket: real Linux backends
inside Xvfb, a real brain with the scripted demo model. No live input."""
import json, os, queue, socket, sys, threading, time

SOCK = os.environ["FREEFALL_UI_SOCKET"]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
for _ in range(100):
    try:
        s.connect(SOCK)
        break
    except OSError:
        time.sleep(0.1)
else:
    raise SystemExit("no control socket")
f = s.makefile("rwb")
lines = queue.Queue()
threading.Thread(target=lambda: [lines.put(l) for l in iter(f.readline, b"")], daemon=True).start()
n = 0
events = []

def send(method, params=None):
    global n
    n += 1
    rid = f"r{n}"
    f.write(json.dumps({"id": rid, "method": method, "params": params or {}}).encode() + b"\n")
    f.flush()
    while True:
        msg = json.loads(lines.get(timeout=20))
        if "event" in msg:
            events.append(msg)
            print("EVENT", msg["event"], json.dumps(msg["data"])[:200])
        elif msg.get("id") == rid:
            print("RESP ", method, json.dumps(msg)[:300])
            return msg

print("hello:", send("hello", {"client": "e2e", "version": "1"})["ok"])
send("subscribe", {})
r = send("session.start", {"text": "show me a dry run", "mode": "dry-run"})
if not r["ok"]:
    raise SystemExit("session.start failed: " + json.dumps(r["error"]))
end = time.time() + 30
task_done = False
while time.time() < end and not task_done:
    try:
        msg = json.loads(lines.get(timeout=1))
    except queue.Empty:
        continue
    if "event" not in msg:
        continue
    events.append(msg)
    print("EVENT", msg["event"], json.dumps(msg["data"])[:200])
    if msg["event"] == "task" and msg["data"].get("state") in ("done", "stopped"):
        task_done = True
send("session.stop")
print("task_done:", task_done, "events:", sorted({e["event"] for e in events}))
sys.exit(0 if task_done else 1)
