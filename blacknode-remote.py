#!/usr/bin/env python3
"""Blacknode Remote - use your phone as the keyboard + mouse for your PC.

One file. Python standard library only - nothing to install, no pip.
Windows 10 / 11. The project page on this PC shows a QR your phone can scan.

HOW TO USE
1. Put this file on your PC and double-click it.
   If Windows Firewall asks, click "Allow access".
   (If double-clicking does nothing, install Python 3 from python.org
    and tick "Add python.exe to PATH".)
2. On the SAME PC, open the project page and click Connect phone.
   Allow the browser to reach this app if it asks, then scan the QR
   with your phone and tap Start.
3. Drag on the pad to move the mouse, tap to click, type in the box.

Only devices that have the current session can control the PC.
Stop it with Ctrl+C in the black window, or just close the window.
Nothing leaves your network.
"""

import json
import secrets
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


# version -> (data codewords, ecc codewords)
CAP_L = {1: (19, 7), 2: (34, 10), 3: (55, 15), 4: (80, 20), 5: (108, 26)}
ALIGN = {1: None, 2: 18, 3: 22, 4: 26, 5: 30}

# Galois field 256, primitive 0x11d
EXP = [0] * 512
LOG = [0] * 256
_x = 1
for _i in range(255):
    EXP[_i] = _x
    LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]


def _mul(a, b):
    if a == 0 or b == 0:
        return 0
    return EXP[LOG[a] + LOG[b]]


def _rs_encode(data, nsym):
    gen = [1]
    for i in range(nsym):
        nxt = [0] * (len(gen) + 1)
        for j, c in enumerate(gen):
            nxt[j] ^= c
            nxt[j + 1] ^= _mul(c, EXP[i])
        gen = nxt
    ecc = [0] * nsym
    for byte in data:
        coef = byte ^ ecc[0]
        ecc = ecc[1:] + [0]
        if coef:
            for i in range(nsym):
                ecc[i] ^= _mul(coef, gen[i + 1])
    return ecc


def _format_bits(mask):
    # ECC L = 01
    data = (0b01 << 3) | mask
    rem = data << 10
    gen = 0b10100110111
    for i in range(14, 9, -1):
        if (rem >> i) & 1:
            rem ^= gen << (i - 10)
    return ((data << 10) | (rem & 0x3FF)) ^ 0b101010000010010


def _masks(r, c, m):
    if m == 0:
        return (r + c) % 2 == 0
    if m == 1:
        return r % 2 == 0
    if m == 2:
        return c % 3 == 0
    if m == 3:
        return (r + c) % 3 == 0
    if m == 4:
        return (r // 2 + c // 3) % 2 == 0
    if m == 5:
        return (r * c) % 2 + (r * c) % 3 == 0
    if m == 6:
        return ((r * c) % 2 + (r * c) % 3) % 2 == 0
    return ((r + c) % 2 + (r * c) % 3) % 2 == 0


def _encode_data(payload: bytes, data_cw: int) -> list[int]:
    bits = [0, 1, 0, 0]  # byte mode
    n = len(payload)
    bits.extend((n >> (7 - i)) & 1 for i in range(8))
    for b in payload:
        bits.extend((b >> (7 - i)) & 1 for i in range(8))
    cap = data_cw * 8
    term = min(4, cap - len(bits))
    bits.extend([0] * term)
    while len(bits) % 8:
        bits.append(0)
    pads = [0xEC, 0x11]
    i = 0
    while len(bits) // 8 < data_cw:
        p = pads[i % 2]
        i += 1
        bits.extend((p >> (7 - k)) & 1 for k in range(8))
    bits = bits[:cap]
    return [int("".join(str(x) for x in bits[i:i + 8]), 2) for i in range(0, cap, 8)]


def _finder(mat, reserved, r, c):
    pat = [
        [1, 1, 1, 1, 1, 1, 1],
        [1, 0, 0, 0, 0, 0, 1],
        [1, 0, 1, 1, 1, 0, 1],
        [1, 0, 1, 1, 1, 0, 1],
        [1, 0, 1, 1, 1, 0, 1],
        [1, 0, 0, 0, 0, 0, 1],
        [1, 1, 1, 1, 1, 1, 1],
    ]
    n = len(mat)
    for i in range(7):
        for j in range(7):
            mat[r + i][c + j] = pat[i][j]
            reserved[r + i][c + j] = 1
    # separators
    for i in range(-1, 8):
        for j in range(-1, 8):
            rr, cc = r + i, c + j
            if 0 <= rr < n and 0 <= cc < n and not (0 <= i < 7 and 0 <= j < 7):
                mat[rr][cc] = 0
                reserved[rr][cc] = 1


def _place_functions(mat, reserved, ver):
    n = len(mat)
    _finder(mat, reserved, 0, 0)
    _finder(mat, reserved, 0, n - 7)
    _finder(mat, reserved, n - 7, 0)
    # timing
    for i in range(n):
        if not reserved[6][i]:
            mat[6][i] = 1 if i % 2 == 0 else 0
            reserved[6][i] = 1
        if not reserved[i][6]:
            mat[i][6] = 1 if i % 2 == 0 else 0
            reserved[i][6] = 1
    # alignment
    a = ALIGN[ver]
    if a is not None:
        for i in range(-2, 3):
            for j in range(-2, 3):
                mat[a + i][a + j] = 1 if max(abs(i), abs(j)) in (0, 2) else 0
                reserved[a + i][a + j] = 1
    # format reserved + dark module
    for i in range(9):
        reserved[8][i] = 1
        reserved[i][8] = 1
    for i in range(8):
        reserved[8][n - 1 - i] = 1
        reserved[n - 1 - i][8] = 1
    reserved[n - 8][8] = 1
    mat[n - 8][8] = 1  # dark module


def _place_data(mat, reserved, bits):
    n = len(mat)
    k = 0
    upward = True
    col = n - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(n - 1, -1, -1) if upward else range(n)
        for r in rows:
            for c in (col, col - 1):
                if not reserved[r][c]:
                    mat[r][c] = bits[k] if k < len(bits) else 0
                    k += 1
        upward = not upward
        col -= 2


def _apply_format(mat, mask):
    n = len(mat)
    bits = _format_bits(mask)
    seq = [(bits >> (14 - i)) & 1 for i in range(15)]
    # copy 1: around top-left
    pos1 = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
            (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
    for (r, c), b in zip(pos1, seq):
        mat[r][c] = b
    # copy 2
    for i in range(7):
        mat[n - 1 - i][8] = seq[i]
    for i in range(8):
        mat[8][n - 8 + i] = seq[7 + i]
    mat[n - 8][8] = 1


def _penalty(mat):
    n = len(mat)
    s = 0
    # N1
    for r in range(n):
        run = 1
        for c in range(1, n):
            if mat[r][c] == mat[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    s += run - 2
                run = 1
        if run >= 5:
            s += run - 2
    for c in range(n):
        run = 1
        for r in range(1, n):
            if mat[r][c] == mat[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    s += run - 2
                run = 1
        if run >= 5:
            s += run - 2
    # N2
    for r in range(n - 1):
        for c in range(n - 1):
            if mat[r][c] == mat[r][c + 1] == mat[r + 1][c] == mat[r + 1][c + 1]:
                s += 3
    # N3
    pat = (1, 0, 1, 1, 1, 0, 1)
    for r in range(n):
        row = mat[r]
        for c in range(n - 6):
            if tuple(row[c:c + 7]) == pat:
                left = c >= 4 and all(x == 0 for x in row[c - 4:c])
                right = c + 10 <= n and all(x == 0 for x in row[c + 7:c + 11])
                if left or right:
                    s += 40
    for c in range(n):
        col = [mat[r][c] for r in range(n)]
        for r in range(n - 6):
            if tuple(col[r:r + 7]) == pat:
                up = r >= 4 and all(x == 0 for x in col[r - 4:r])
                down = r + 10 <= n and all(x == 0 for x in col[r + 7:r + 11])
                if up or down:
                    s += 40
    # N4
    dark = sum(sum(row) for row in mat)
    k = abs(dark * 20 - n * n * 10) // (n * n)
    # more standard: ratio, steps of 5% from 50
    perc = dark * 100 / (n * n)
    s += (abs(perc - 50) // 5) * 10
    return s


def qr_matrix(text: str):
    payload = text.encode("utf-8")
    ver = None
    for v, (dc, ec) in CAP_L.items():
        # 4 mode + 8 count + 8*len + 4 term, rounded up
        need = (12 + 8 * len(payload) + 7) // 8
        if need <= dc:
            ver = v
            data_cw, ecc_cw = dc, ec
            break
    if ver is None:
        raise ValueError("data too long for version 5 L")
    data = _encode_data(payload, data_cw)
    ecc = _rs_encode(data, ecc_cw)
    bits = []
    for b in data + ecc:
        bits.extend((b >> (7 - i)) & 1 for i in range(8))
    # remainder bits for v2-5: 7
    if ver >= 2:
        bits.extend([0] * 7)
    n = 21 + 4 * (ver - 1)
    base = [[0] * n for _ in range(n)]
    reserved = [[0] * n for _ in range(n)]
    _place_functions(base, reserved, ver)
    _place_data(base, reserved, bits)
    best = None
    best_score = 10 ** 9
    for mask in range(8):
        mat = [row[:] for row in base]
        for r in range(n):
            for c in range(n):
                if not reserved[r][c] and _masks(r, c, mask):
                    mat[r][c] ^= 1
        _apply_format(mat, mask)
        sc = _penalty(mat)
        if sc < best_score:
            best_score = sc
            best = mat
    return best


def qr_svg(text: str, module=8, quiet=4) -> str:
    mat = qr_matrix(text)
    n = len(mat)
    dim = (n + 2 * quiet) * module
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" width="{dim}" height="{dim}" shape-rendering="crispEdges">',
             f'<rect width="{dim}" height="{dim}" fill="#fff"/>']
    for r, row in enumerate(mat):
        for c, v in enumerate(row):
            if v:
                x = (c + quiet) * module
                y = (r + quiet) * module
                parts.append(f'<rect x="{x}" y="{y}" width="{module}" height="{module}" fill="#000"/>')
    parts.append("</svg>")
    return "\n".join(parts)


import ctypes

PORT = 8080
IS_WINDOWS = sys.platform.startswith("win")
PAGES_ORIGIN = "https://blacknodedev.github.io"
CONNECT_PAGE = PAGES_ORIGIN + "/blacknode-remote/connect.html"
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
COOKIE = "bnr"

_lock = threading.Lock()
_session = {"code": "", "port": PORT}


def new_code():
    return "".join(secrets.choice(ALPHABET) for _ in range(6))


def set_session(port):
    with _lock:
        _session["code"] = new_code()
        _session["port"] = port
        return dict(_session)


def current_session():
    with _lock:
        return dict(_session)


def join_url(code=None, port=None):
    info = current_session()
    code = info["code"] if code is None else code
    port = info["port"] if port is None else port
    return "http://%s:%s/?k=%s" % (lan_ip(), port, code)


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


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def session_payload():
    info = current_session()
    url = join_url(info["code"], info["port"])
    return {
        "ok": True,
        "ip": lan_ip(),
        "port": info["port"],
        "code": info["code"],
        "url": url,
        "qr_svg": qr_svg(url, module=8, quiet=4),
    }


PAGE = """<!DOCTYPE html>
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
  #gate{min-height:80vh;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:24px 8px}
  #gate.hidden,#app.hidden{display:none}
  .start{flex:none;width:100%;max-width:320px;min-height:72px;border:0;border-radius:18px;background:var(--orange);color:#1a0a00;font-size:28px;font-family:Georgia,serif;cursor:pointer}
  .start:active{opacity:.9}
  #gate .hint{max-width:22rem}
</style>
</head>
<body>
<div id="gate">
  <h1 style="font-size:28px;margin-bottom:8px">Blacknode Remote</h1>
  <p class="hint">This phone becomes the mouse and keyboard for the PC.</p>
  <button type="button" class="start" id="startBtn">Start</button>
</div>
<div id="app" class="hidden">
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
<p class="hint">Same Wi-Fi only. Keep this page open while you use it. If the mouse stops moving, check the black window is still open on the PC. If it says no connection, scan a new QR.</p>
</div>
<script>
document.getElementById('startBtn').addEventListener('click', function(){
  document.getElementById('gate').classList.add('hidden');
  document.getElementById('app').classList.remove('hidden');
});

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
    dot.classList.add('off'); statusEl.textContent = 'No connection — scan a new QR';
  });
}, 3000);
</script>
</body>
</html>
"""

FORBIDDEN = """<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Blacknode Remote</title>
<style>body{margin:0;background:#000;color:#f4f1ea;font:16px/1.55 system-ui,sans-serif;padding:40px 22px;max-width:28rem}
h1{font-family:Georgia,serif;font-weight:400;font-size:2rem}p{color:#9c978c}</style>
</head><body>
<h1>Session needed</h1>
<p>This link is missing a valid session. On the PC, open the project page, click Connect phone, and scan the new QR.</p>
</body></html>
"""


def _cookie_k(header):
    if not header:
        return None
    for part in header.split(";"):
        part = part.strip()
        if part.startswith(COOKIE + "="):
            return part.split("=", 1)[1].strip()
    return None


def _codes_match(given, expected):
    if not given or not expected or len(given) != len(expected):
        return False
    return secrets.compare_digest(given, expected)


# ---------------------------------------------------------------------- server

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _local(self):
        host = self.client_address[0]
        return host in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def _cors(self):
        origin = self.headers.get("Origin", "")
        allowed = (
            origin == PAGES_ORIGIN
            or origin.startswith("http://127.0.0.1")
            or origin.startswith("http://localhost")
        )
        if allowed and origin:
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Vary", "Origin")

    def _send(self, code, body, ctype, cookie=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        if urlparse(self.path).path == "/session":
            self._cors()
        self.end_headers()
        self.wfile.write(data)

    def _token(self):
        q = parse_qs(urlparse(self.path).query)
        k = (q.get("k") or [None])[0]
        if not k:
            k = _cookie_k(self.headers.get("Cookie", ""))
        return k

    def _authorized(self):
        return _codes_match(self._token(), current_session()["code"])

    def _cookie_header(self):
        return "%s=%s; Path=/; SameSite=Lax" % (COOKIE, current_session()["code"])

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/session":
            if not self._local():
                self._send(403, json.dumps({"ok": False, "error": "local only"}),
                           "application/json")
                return
            self._send(200, json.dumps(session_payload()), "application/json")
            return
        if path in ("/", "/index.html"):
            if not self._authorized():
                self._send(403, FORBIDDEN, "text/html; charset=utf-8")
                return
            self._send(200, PAGE, "text/html; charset=utf-8",
                       cookie=self._cookie_header())
            return
        if path == "/ping":
            if not self._authorized():
                self._send(403, json.dumps({"ok": False}), "application/json")
                return
            self._send(200, json.dumps({"ok": True, "windows": IS_WINDOWS}),
                       "application/json")
            return
        self._send(404, "not found", "text/plain")

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/session":
            if not self._local():
                self._send(403, json.dumps({"ok": False, "error": "local only"}),
                           "application/json")
                return
            set_session(current_session()["port"])
            self._send(200, json.dumps(session_payload()), "application/json")
            print("New session", current_session()["code"], flush=True)
            return
        if path != "/event":
            self._send(404, "not found", "text/plain")
            return
        if not self._authorized():
            self._send(403, json.dumps({"ok": False, "error": "forbidden"}),
                       "application/json")
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            ev = json.loads(self.rfile.read(n) or b"{}")
            handle_event(ev)
            self._send(200, json.dumps({"ok": True}), "application/json")
        except Exception as e:
            self._send(400, json.dumps({"ok": False, "error": str(e)}),
                       "application/json")


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else PORT
    set_session(port)
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    info = session_payload()
    print("Blacknode Remote is running.")
    print("On this PC, open the project page and click Connect phone:")
    print("    " + CONNECT_PAGE)
    print("Or on your phone, open:")
    print("    " + info["url"])
    print("Session code:", info["code"])
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
