"""Bounded GTK3 accessibility fixture. No network, files or global input."""
import gi

gi.require_version("Atk", "1.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Atk, GLib, Gtk

window = Gtk.Window(title="Freefall accessibility fixture")
window.connect("destroy", Gtk.main_quit)
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
window.add(box)
entry = Gtk.Entry()
entry.get_accessible().set_name("Fixture input")
password = Gtk.Entry()
password.set_visibility(False)
password.get_accessible().set_name("Excluded field")
password.set_text("excluded-fixture-content")
protected = Gtk.Box()
protected.get_accessible().set_role(Atk.Role.PASSWORD_TEXT)
protected.add(Gtk.Button(label="Excluded descendant"))
button = Gtk.Button(label="Fixture button")
button.connect("clicked", lambda widget: widget.set_label("Pressed"))
protect = Gtk.Button(label="Protect input")
protect.connect("clicked", lambda widget: entry.set_visibility(False))
for widget in (entry, password, protected, button, protect):
    box.pack_start(widget, False, False, 0)
window.show_all()
GLib.timeout_add_seconds(20, Gtk.main_quit)
Gtk.main()
