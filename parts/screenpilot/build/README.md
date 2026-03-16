# ScreenPilot

`ScreenPilot` is a Linux/Ubuntu desktop app built with PySide6 to switch display modes quickly.

## Features

1. PC Screen Only
2. Duplicate
3. Extend
4. Second Screen Only
5. Selected Screen Only

## Requirements

- Python 3.9+
- `xrandr` (Ubuntu package: `x11-xserver-utils`)
- PySide6

## Install

```bash
sudo apt update
sudo apt install -y x11-xserver-utils python3-pip
pip install PySide6
```

## Run

```bash
python3 main.py
```

## Bind Super+P on Ubuntu GNOME

This sets `Super+P` to launch ScreenPilot and removes GNOME's default `Super+P` display popup.

```bash
chmod +x scripts/run_screenpilot.sh scripts/setup_super_p_shortcut.sh
./scripts/setup_super_p_shortcut.sh
```

## Publish To Ubuntu App Center (Snap Store)

Ubuntu App Center shows snaps and debs, but third-party app publishing is through Snap Store.

### 0) Set your store metadata

Edit `snap/snapcraft.yaml` and set at least:

- `name` (must be unique)
- `version`
- `summary`
- `description`

Recommended before publishing:

- `title`
- `contact`
- `license`
- `website`
- `issues`
- `source-code`

### 1) Install Snapcraft

```bash
sudo snap install snapcraft --classic
```

### 2) Login and register your snap name

```bash
snapcraft login
snapcraft register screenpilot
```

If `screenpilot` is already taken, change `name:` in `snap/snapcraft.yaml` and register that name instead.

### 3) Build the snap

```bash
snapcraft --destructive-mode
```

This creates `screenpilot_0.1.0_amd64.snap` in the project root.

### 4) Upload and release

```bash
snapcraft upload --release=stable screenpilot_0.1.0_amd64.snap
```

### 5) Complete store listing

Open your snap page on `snapcraft.io` and add store metadata/screenshots.

## Notes

- This app uses `xrandr`, so it works best on X11 sessions.
- On Wayland sessions, display changes may be limited or fail depending on your compositor.
