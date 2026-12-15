const rows = [];
for (const w of workspace.windowList()) {
    if ((!w.normalWindow && !w.dialog) || !(w.pid > 0)) continue;
    const r = w.frameGeometry;
    const here = w.onAllDesktops || w.desktops.includes(workspace.currentDesktop);
    const active = !w.activities.length || w.activities.includes(workspace.currentActivity);
    rows.push([w.pid, r.x, r.y, r.width, r.height, here && active && !w.minimized].join(","));
}
callDBus("@DEST@", "/Windows", "ai.freefall.Windows", "Snapshot", rows.join("\n"));
