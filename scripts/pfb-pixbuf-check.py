#!/usr/bin/env python3
"""PFB fork check (t-1631): the Linux bundle's own gdk-pixbuf decodes PNG and SVG on a bare host.

A bundle whose gdk-pixbuf has no loaders (Ubuntu's glycin build) makes the GTK GUI abort with
"No image loaders are configured" on a server without desktop files (found by t-1629). This loads the
bundle's libgdk_pixbuf (its lib/ first on the path), with no GDK_PIXBUF_MODULE_FILE and an XDG_DATA_DIRS
holding no MIME database, and decodes a PNG and an SVG. Usage: pfb-pixbuf-check.py <runtime root>
"""
import ctypes, os, struct, subprocess, sys, tempfile, zlib

root = os.path.abspath(sys.argv[1])
if os.environ.get("PFB_PIXBUF_CHILD") != "1":
    empty = tempfile.mkdtemp()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GDK_PIXBUF", "XDG_DATA", "LD_"))}
    env.update(PFB_PIXBUF_CHILD="1", XDG_DATA_DIRS=empty, XDG_DATA_HOME=empty)
    # the bundle carries its own glibc: run under its loader, its lib/ first, as bin/kicad does
    sys.exit(subprocess.run([f"{root}/lib/ld-linux-x86-64.so.2", "--library-path", f"{root}/lib",
                             sys.executable, "-I", __file__, root], env=env).returncode)

lib = ctypes.CDLL(f"{root}/lib/libgdk_pixbuf-2.0.so.0")
print("libgdk_pixbuf:", os.path.realpath(f"{root}/lib/libgdk_pixbuf-2.0.so.0"))
lib.gdk_pixbuf_get_formats.restype = ctypes.c_void_p
lib.gdk_pixbuf_format_get_name.restype = ctypes.c_char_p
lib.gdk_pixbuf_format_get_name.argtypes = [ctypes.c_void_p]
lib.gdk_pixbuf_new_from_file.restype = ctypes.c_void_p
lib.gdk_pixbuf_new_from_file.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
lib.gdk_pixbuf_get_width.argtypes = [ctypes.c_void_p]


class GSList(ctypes.Structure):
    _fields_ = [("data", ctypes.c_void_p), ("next", ctypes.c_void_p)]


class GError(ctypes.Structure):
    _fields_ = [("domain", ctypes.c_uint32), ("code", ctypes.c_int), ("message", ctypes.c_char_p)]


names, node = [], lib.gdk_pixbuf_get_formats()
while node:
    n = GSList.from_address(node)
    names.append(lib.gdk_pixbuf_format_get_name(n.data).decode())
    node = n.next
print("formats:", " ".join(sorted(names)) or "(none)")

d = tempfile.mkdtemp()
png = os.path.join(d, "t.png")
raw = b"".join(b"\0" + b"\xff\0\0" * 4 for _ in range(4))
chunk = lambda t, b: struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b))
open(png, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
                      + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
svg = os.path.join(d, "t.svg")
open(svg, "w").write('<svg xmlns="http://www.w3.org/2000/svg" width="6" height="6"><rect width="6" height="6"/></svg>')
bad = 0
for path, want in ((png, 4), (svg, 6)):
    err = ctypes.c_void_p()
    pb = lib.gdk_pixbuf_new_from_file(path.encode(), ctypes.byref(err))
    if pb and lib.gdk_pixbuf_get_width(pb) == want:
        print(f"ok   {os.path.basename(path)} decodes ({want} px)")
    else:
        msg = GError.from_address(err.value).message.decode() if err.value else "no pixbuf"
        print(f"FAIL {os.path.basename(path)}: {msg}")
        bad += 1
sys.exit(1 if bad else 0)
