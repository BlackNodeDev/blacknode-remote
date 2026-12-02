#!/usr/bin/env python3
"""Blacknode Remote - use your phone as the keyboard + mouse for your PC.

One file. Python standard library only - nothing to install, no pip.
Windows 10 / 11.

HOW TO USE
1. Put this file on your PC (download it from the project page).
2. Double-click it. A black window opens and prints an address like:
       http://192.168.1.5:8080
   If Windows Firewall asks, click "Allow access".
   (If double-clicking does nothing, Python is not installed yet:
    get it from python.org, tick "Add python.exe to PATH", then try again.)
3. On your phone, on the SAME Wi-Fi, open that address in the browser.
4. Drag on the pad to move the mouse, tap to click, type in the box,
   use the buttons for Enter, Esc, arrows and the rest.

Stop it with Ctrl+C in the black window, or just close the window.
Only devices on your own Wi-Fi can reach it. Nothing leaves your network.
"""

import ctypes
import json
import socket
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8080
IS_WINDOWS = sys.platform.startswith("win")

# ---------------------------------------------------------------- Windows input

if IS_WINDOWS:
    user32 = ctypes.windll.user32

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                    ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                    ("time", ctypes.c_ulong),
                    ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                    ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                    ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", ctypes.c_ulong), ("u", _INPUT_UNION)]

    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1
    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    MOUSEEVENTF_MIDDLEDOWN = 0x0020
    MOUSEEVENTF_MIDDLEUP = 0x0040
    MOUSEEVENTF_WHEEL = 0x0800
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004

    def _send_input(*inputs):
        arr = (INPUT * len(inputs))(*inputs)
        user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))

    def _mouse(flags, dx=0, dy=0, data=0):
        mi = MOUSEINPUT(dx, dy, data, flags, 0, None)
        _send_input(INPUT(type=INPUT_MOUSE, u=_INPUT_UNION(mi=mi)))

    def _key(vk, flags=0, scan=0):
        ki = KEYBDINPUT(vk, scan, flags, 0, None)
        _send_input(INPUT(type=INPUT_KEYBOARD, u=_INPUT_UNION(ki=ki)))

    def mouse_move(dx, dy):
        _mouse(MOUSEEVENTF_MOVE, dx, dy)

    def mouse_click(button):
        down, up = {
            "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
            "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
            "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
        }[button]
        _mouse(down)
        _mouse(up)

    def mouse_scroll(lines):
        _mouse(MOUSEEVENTF_WHEEL, data=lines * 120)

    def key_press(vk):
        _key(vk)
        _key(vk, KEYEVENTF_KEYUP)

    def key_combo(vks):
        for vk in vks:
            _key(vk)
        for vk in reversed(vks):
            _key(vk, KEYEVENTF_KEYUP)

    def type_text(text):
        for ch in text:
            _key(0, KEYEVENTF_UNICODE, scan=ord(ch))
            _key(0, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, scan=ord(ch))
else:
    # Not Windows - used only to test the server itself. Events are accepted
    # and logged, but there is no desktop to send them to.
    def mouse_move(dx, dy):
        print("move", dx, dy, flush=True)

    def mouse_click(button):
        print("click", button, flush=True)

    def mouse_scroll(lines):
        print("scroll", lines, flush=True)

    def key_press(vk):
        print("key", hex(vk), flush=True)

    def key_combo(vks):
        print("combo", [hex(v) for v in vks], flush=True)

    def type_text(text):
        print("type", repr(text), flush=True)

VK = {
    "Enter": 0x0D, "Escape": 0x1B, "Tab": 0x09, "Backspace": 0x08,
    "Space": 0x20, "Delete": 0x2E, "Insert": 0x2D,
    "Home": 0x24, "End": 0x23, "PageUp": 0x21, "PageDown": 0x22,
    "ArrowUp": 0x26, "ArrowDown": 0x28, "ArrowLeft": 0x25, "ArrowRight": 0x27,
    "F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73, "F5": 0x74, "F6": 0x75,
    "F7": 0x76, "F8": 0x77, "F9": 0x78, "F10": 0x79, "F11": 0x7A, "F12": 0x7B,
    "Control": 0x11, "Alt": 0x12, "Shift": 0x10, "Meta": 0x5B,
}


def _vk(name):
    if len(name) == 1:
        return ord(name.upper())
    return VK[name]


def handle_event(ev):
    t = ev.get("t")
    if t == "move":
        mouse_move(int(ev.get("dx", 0)), int(ev.get("dy", 0)))
    elif t == "click":
        mouse_click(ev.get("b", "left"))
    elif t == "scroll":
        mouse_scroll(int(ev.get("dy", 0)))
    elif t == "key":
        key_press(_vk(ev["k"]))
    elif t == "combo":
        key_combo([_vk(n) for n in ev["keys"]])
    elif t == "type":
        type_text(ev.get("text", ""))
    else:
        raise ValueError("unknown event " + repr(t))


# ------------------------------------------------------------------- web page

PAGE = '''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<title>Blacknode Remote</title>
<style>
  :root{--bg:#121418;--ink:#f2f2ec;--muted:#b6bbc2;--orange:#ff6f3d;--teal:#3ec9b8;--panel:#1a1d21;--line:#2a2e35}
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
  html,body{margin:0;padding:0;background:var(--bg);color:var(--ink);font-family:system-ui,-apple-system,sans-serif;overscroll-behavior:none}
  body{padding:14px 14px 28px;touch-action:manipulation}
  header{display:flex;align-items:center;gap:10px;margin-bottom:12px}
  h1{font-size:19px;margin:0;font-family:Georgia,serif}
  .dot{width:10px;height:10px;border-radius:50%;background:var(--teal);flex:none}
  .dot.off{background:#ff5a4d}
  #status{color:var(--muted);font-size:13px}
  #pad{height:300px;background:var(--panel);border:1px solid var(--line);border-radius:14px;touch-action:none;display:flex;align-items:center;justify-content:center;color:var(--muted);font-size:14px;text-align:center;padding:20px;user-select:none;-webkit-user-select:none}
  .row{display:flex;gap:10px;margin-top:10px}
  button{flex:1;background:var(--panel);color:var(--ink);border:1px solid var(--line);border-radius:12px;padding:14px 6px;font-size:15px;cursor:pointer}
  button:active{background:#2a2e35}
  button.accent{border-color:var(--orange);color:var(--orange)}
  #typebox{width:100%;margin-top:10px;background:var(--panel);color:var(--ink);border:1px solid var(--line);border-radius:12px;padding:14px;font-size:16px;outline:none}
  .keys{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-top:10px}
  .keys button{padding:12px 4px;font-size:14px}
  .arrows{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:10px}
  .arrows button{padding:12px 4px;font-size:16px}
  .hint{color:var(--muted);font-size:12px;margin-top:14px;line-height:1.5}
</style>
</head>
<body>
<header><span class="dot" id="dot"></span><h1>Blacknode Remote</h1><span id="status">Connected</span></header>
<div id="pad">Drag to move the mouse<br>Tap to left-click<br>Two fingers to scroll</div>
<div class="row">
  <button id="leftBtn">Left click</button>
  <button id="rightBtn">Right click</button>
  <button id="upBtn">Scroll up</button>
  <button id="downBtn">Scroll down</button>
</div>
<input id="typebox" type="text" placeholder="Tap here to type on the PC" autocomplete="off" autocapitalize="off" autocorrect="off">
<div class="keys">
  <button data-key="Escape">Esc</button>
  <button data-key="Tab">Tab</button>
  <button data-key="Backspace">Bksp</button>
  <button data-key="Delete">Del</button>
  <button data-combo="Control,c">Ctrl+C</button>
  <button data-combo="Control,v">Ctrl+V</button>
  <button data-combo="Control,z">Ctrl+Z</button>
  <button data-combo="Alt,Tab">Alt+Tab</button>
  <button data-key="Home">Home</button>
  <button data-key="End">End</button>
  <button data-key="PageUp">PgUp</button>
  <button data-key="PageDown">PgDn</button>
</div>
<div class="arrows">
  <span></span><button data-key="ArrowUp">&#8593;</button><span></span>
  <button data-key="ArrowLeft">&#8592;</button><button data-key="ArrowDown">&#8595;</button><button data-key="ArrowRight">&#8594;</button>
</div>
<div class="row"><button data-key="Enter" class="accent">Enter</button><button data-key="Meta">Win</button><button data-key="F5">F5</button></div>
<p class="hint">Same Wi-Fi only. Keep this page open while you use it. If the mouse stops moving, check the black window is still open on the PC.</p>
<script>
var pad = document.getElementById('pad');
var dot = document.getElementById('dot');
var statusEl = document.getElementById('status');

function send(ev){
  fetch('/event', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(ev)}).catch(function(){});
}

var moveX = 0, moveY = 0, moveTimer = null;
function queueMove(dx, dy){
  moveX += dx; moveY += dy;
  if(!moveTimer){
    moveTimer = setTimeout(function(){
      moveTimer = null;
      if(moveX || moveY){ send({t:'move', dx: Math.round(moveX), dy: Math.round(moveY)}); moveX = 0; moveY = 0; }
    }, 16);
  }
}

var lastT = null, startT = 0, totalMove = 0, twoFinger = false, lastTwoY = 0, scrollAcc = 0;

pad.addEventListener('touchstart', function(e){
  e.preventDefault();
  if(e.touches.length === 2){ twoFinger = true; lastTwoY = e.touches[0].clientY; scrollAcc = 0; return; }
  var t = e.touches[0];
  lastT = {x: t.clientX, y: t.clientY};
  startT = Date.now(); totalMove = 0; twoFinger = false;
}, {passive:false});

pad.addEventListener('touchmove', function(e){
  e.preventDefault();
  if(twoFinger && e.touches.length === 2){
    var y = e.touches[0].clientY;
    var dy = y - lastTwoY; lastTwoY = y;
    scrollAcc += -dy;
    var lines = Math.trunc(scrollAcc / 40);
    if(lines !== 0){ scrollAcc -= lines * 40; send({t:'scroll', dy: lines}); }
    return;
  }
  if(e.touches.length !== 1 || !lastT) return;
  var t = e.touches[0];
  var dx = (t.clientX - lastT.x) * 1.6, dy = (t.clientY - lastT.y) * 1.6;
  lastT = {x: t.clientX, y: t.clientY};
  totalMove += Math.abs(dx) + Math.abs(dy);
  queueMove(dx, dy);
}, {passive:false});

pad.addEventListener('touchend', function(e){
  e.preventDefault();
  if(twoFinger){ twoFinger = false; return; }
  if(Date.now() - startT < 250 && totalMove < 12){ send({t:'click', b:'left'}); }
  lastT = null;
}, {passive:false});

var mouseDown = false, mStartT = 0, mTotal = 0, mLast = null;
pad.addEventListener('mousedown', function(e){
  mouseDown = true; mStartT = Date.now(); mTotal = 0; mLast = {x: e.clientX, y: e.clientY};
});
pad.addEventListener('mousemove', function(e){
  if(!mouseDown || !mLast) return;
  var dx = (e.clientX - mLast.x) * 1.6, dy = (e.clientY - mLast.y) * 1.6;
  mLast = {x: e.clientX, y: e.clientY};
  mTotal += Math.abs(dx) + Math.abs(dy);
  queueMove(dx, dy);
});
pad.addEventListener('mouseup', function(){
  if(mouseDown && Date.now() - mStartT < 250 && mTotal < 12){ send({t:'click', b:'left'}); }
  mouseDown = false; mLast = null;
});

function bindClick(id, ev){ document.getElementById(id).addEventListener('click', function(){ send(ev); }); }
bindClick('leftBtn', {t:'click', b:'left'});
bindClick('rightBtn', {t:'click', b:'right'});
bindClick('upBtn', {t:'scroll', dy: 3});
bindClick('downBtn', {t:'scroll', dy: -3});

document.querySelectorAll('[data-key]').forEach(function(b){
  b.addEventListener('click', function(){ send({t:'key', k: b.getAttribute('data-key')}); });
});
document.querySelectorAll('[data-combo]').forEach(function(b){
  b.addEventListener('click', function(){ send({t:'combo', keys: b.getAttribute('data-combo').split(',')}); });
});

var box = document.getElementById('typebox');
box.addEventListener('input', function(){
  var v = box.value;
  if(v){ send({t:'type', text: v}); box.value = ''; }
});
box.addEventListener('keydown', function(e){
  if(e.key === 'Enter'){ e.preventDefault(); send({t:'key', k:'Enter'}); box.value = ''; box.blur(); }
});

setInterval(function(){
  fetch('/ping').then(function(r){
    if(!r.ok) throw 0;
    dot.classList.remove('off'); statusEl.textContent = 'Connected';
  }).catch(function(){
    dot.classList.add('off'); statusEl.textContent = 'No connection';
  });
}, 3000);
</script>
</body>
</html>
'''

# ---------------------------------------------------------------------- server

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # keep the window quiet

    def _send(self, code, body, ctype):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif self.path == "/ping":
            self._send(200, json.dumps({"ok": True, "windows": IS_WINDOWS}),
                       "application/json")
        else:
            self._send(404, "not found", "text/plain")

    def do_POST(self):
        if self.path != "/event":
            self._send(404, "not found", "text/plain")
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            ev = json.loads(self.rfile.read(n) or b"{}")
            handle_event(ev)
            self._send(200, json.dumps({"ok": True}), "application/json")
        except Exception as e:
            self._send(400, json.dumps({"ok": False, "error": str(e)}),
                       "application/json")


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else PORT
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print("Blacknode Remote is running.")
    print("On your phone (same Wi-Fi) open:")
    print("    http://" + lan_ip() + ":" + str(port))
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
