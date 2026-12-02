# Blacknode Remote

Use your phone as the keyboard and mouse for your Windows PC. One Python file, over the same Wi-Fi. Nothing to pip-install.

[Project page](https://blacknodedev.github.io/blacknode-remote/) · [Download blacknode-remote.py](https://blacknodedev.github.io/blacknode-remote/blacknode-remote.py) · [Connect phone](https://blacknodedev.github.io/blacknode-remote/connect.html)

## Setup

1. **Put the file on your PC.** Download it in a browser on the Windows machine. You need Python 3 from [python.org](https://www.python.org/) — tick “Add python.exe to PATH” when you install it.

2. **Double-click to start.** A black window opens on the PC. If Windows Firewall asks, click Allow access. Leave the window open while you use it.

3. **Connect your phone.** On the same PC, open the project page and click Connect phone. Allow the browser if it asks to reach the app. Scan the QR with your phone, then tap Start.

## On the phone

**Touchpad:** drag to move the mouse, tap to left-click, two fingers to scroll, plus buttons for left, right, and scroll.

**Keyboard:** type in the box straight onto the PC. Keys include Enter, Esc, Tab, Backspace, Delete, Home, End, PgUp, PgDn, F5 and Win, plus Ctrl+C, Ctrl+V, Ctrl+Z, Alt+Tab, and arrow keys.

## If something doesn’t work

- **Mouse doesn’t move** — check the black window is still open on the PC, and the phone page still says Connected. If it says no connection, scan a new QR.
- **Phone can’t open the page** — stay on the same Wi-Fi, and click Allow access if Windows Firewall asked.
- **Browser warns it isn’t secure** — that’s because it stays on your Wi-Fi and uses plain http. You can continue.
- **To stop it** — press Ctrl+C in the black window, or just close the window.

## Requirements

- Windows 10 or 11
- Python 3, on PATH
- Phone and PC on the same Wi-Fi

## Good to know

Only devices that scan the current QR can control the PC. The app only answers on your local network, on port 8080. There’s no account and no cloud — traffic stays on your Wi-Fi. Don’t run it on a public or untrusted network.

If a new QR is made, older sessions stop working.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).
