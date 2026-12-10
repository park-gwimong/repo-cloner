"""Render docs/assets/demo.gif from the real TUI drawing code with sample data.

Every frame is what `TerminalUI.draw` and `Progress.render` write to the terminal;
only the repositories, paths and Git output lines are made up. Needs Pillow:

    python -m pip install pillow
    python .github/scripts/render_demo.py docs/assets/demo.gif

Run it again after a change to the screens so the picture in the README stays true.
"""

import io
import os
import re
import shutil
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from repo_cloner import progress as repo_cloner_progress  # noqa: E402
from repo_cloner import tui as repo_cloner_tui  # noqa: E402

COLUMNS, ROWS = 84, 20
BACKGROUND, TEXT, DIM = (13, 17, 23), (201, 209, 217), (125, 133, 144)
FONTS = (
    "C:/Windows/Fonts/consola.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/System/Library/Fonts/Menlo.ttc",
)
HOME = "/home/me/Git"
NAMES = ["api-gateway", "billing-service", "design-system", "docs", "infra-terraform", "mobile-app",
         "web-admin", "web-frontend"]
TAGS = {"design-system": " [archived]", "web-admin": " [fork]"}
SELECT_FOOTER = "Up/Down: move | Left/Right: pan | Space: select | A: all | N: none | Enter: next | Q: cancel"
CHOOSE_FOOTER = "Up/Down: move | Enter: choose | Q: cancel"


def parse(screen):
    """Split what a drawing call wrote into (text, reversed) lines."""
    screen = screen.replace("\x1b[H\x1b[2J", "")
    lines = []
    for line in screen.split("\n"):
        highlighted = "\x1b[7m" in line
        lines.append((re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", line), highlighted))
    return lines


def capture(draw):
    """Run a drawing call that writes to standard output and return its screen."""
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        draw()
    return parse(buffer.getvalue())


def tui_frames():
    ui = object.__new__(repo_cloner_tui.TerminalUI)
    ui.offset = 0
    frames = []

    def choose(title, labels, cursor, hold):
        frames.append((capture(lambda: ui.draw(title, labels, cursor, set(), CHOOSE_FOOTER,
                                               selecting=False, status="Choose one option")), hold))

    def select(cursor, chosen, hold):
        labels = [f"acme/{name}{TAGS.get(name, '')} -> {HOME}/acme/{name}" for name in NAMES]
        frames.append((capture(lambda: ui.draw("Repositories", labels, cursor, set(chosen), SELECT_FOOTER)), hold))

    providers = ["Bitbucket Cloud", "GitHub (Personal / Organization)", "Bitbucket Server / Data Center",
                 "Direct Git URLs"]
    choose("Repository provider", providers, 0, 900)
    choose("Repository provider", providers, 1, 900)
    choose("GitHub account type", ["Personal account (my repositories)", "Organization"], 0, 500)
    choose("GitHub account type", ["Personal account (my repositories)", "Organization"], 1, 900)

    chosen = []
    select(0, chosen, 700)
    for cursor, pick in ((0, True), (1, True), (2, False), (3, False), (4, False), (5, True), (6, False), (7, True)):
        if pick:
            chosen.append(cursor)
        select(cursor, chosen, 450 if pick else 220)
    select(7, chosen, 900)

    actions = {"api-gateway": "CLONE", "billing-service": "UPDATE?", "mobile-app": "CLONE", "web-frontend": "UPDATE?"}
    preview = [f"{action} | acme/{name} -> {HOME}/acme/{name}" for name, action in actions.items()]
    frames.append((capture(lambda: ui.draw(
        "Review execution targets", preview, 0, set(),
        "Arrows/PgUp/PgDn: scroll/pan | Enter/Y: execute | N/Esc/Q: cancel", selecting=False)), 1800))
    return ui, frames, actions


def progress_frames(ui, actions):
    counts = {key: 0 for key in ("cloned", "updated", "unchanged", "skipped", "planned", "failed")}
    progress = repo_cloner_progress.Progress(ui, len(actions), counts)
    frames = []
    elapsed = 0

    def shot(hold, current):
        progress.started = time.monotonic() - elapsed
        progress.current_started = progress.last_output = time.monotonic() - current
        progress.output = io.StringIO()
        progress.render()
        frames.append((parse(progress.output.getvalue()), hold))

    outcomes = {"CLONE": "cloned", "UPDATE?": "updated"}
    for name, action in actions.items():
        progress.label = f"acme/{name}"
        progress.logs.clear()
        if action == "CLONE":
            progress.write(f"Cloning into '{HOME}/acme/.clone-7f3a9c'...")
            shot(450, 0)
            elapsed += 1
            progress.write("remote: Enumerating objects: 1543, done.")
            progress.write("Receiving objects: 100% (1543/1543), 2.31 MiB | 4.20 MiB/s, done.")
            progress.write("Resolving deltas: 100% (812/812), done.")
            shot(650, 1)
        else:
            progress.write("From github.com:acme/" + name)
            progress.write("   4c1d2e7..9a0b3f5  main       -> origin/main")
            shot(550, 0)
        elapsed += 1
        outcome = outcomes[action]
        counts[outcome] += 1
        progress.completed += 1
        summary = f"{outcome.upper()} {progress.label}"
        progress.results.append(summary)
        progress.write(summary)
        shot(500, 1)
    progress.finished = True
    shot(2600, 1)
    return frames


def render(frames, target, font_path):
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(font_path, 17)
    left, top, right, bottom = font.getbbox("M")
    cell_width = font.getlength("M")
    cell_height = int((bottom - top) * 1.75)
    pad = 16
    size = (int(cell_width * COLUMNS) + pad * 2, cell_height * ROWS + pad * 2)
    images, durations = [], []
    for lines, hold in frames:
        image = Image.new("RGB", size, BACKGROUND)
        pen = ImageDraw.Draw(image)
        for row, (text, highlighted) in enumerate(lines[:ROWS]):
            y = pad + row * cell_height
            if highlighted:
                pen.rectangle([pad, y, pad + cell_width * max(len(text), 1), y + cell_height - 1], fill=TEXT)
            dim = set(text) <= {"-"} and text
            pen.text((pad, y + 2), text, font=font,
                     fill=BACKGROUND if highlighted else DIM if dim else TEXT)
        images.append(image.quantize(colors=16, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE))
        durations.append(hold)
    target.parent.mkdir(parents=True, exist_ok=True)
    images[0].save(target, save_all=True, append_images=images[1:], duration=durations, loop=0, optimize=True)
    return size, len(images)


def main(argv):
    target = Path(argv[1] if len(argv) > 1 else ROOT / "docs" / "assets" / "demo.gif")
    font_path = next((path for path in (*argv[2:3], *FONTS) if os.path.exists(path)), None)
    if font_path is None:
        print("No monospace font found; pass a .ttf path as the second argument.", file=sys.stderr)
        return 1
    real_size = shutil.get_terminal_size
    shutil.get_terminal_size = lambda fallback=None: os.terminal_size((COLUMNS, ROWS))
    try:
        ui, frames, actions = tui_frames()
        frames += progress_frames(ui, actions)
    finally:
        shutil.get_terminal_size = real_size
    size, count = render(frames, target, font_path)
    print(f"{target}: {count} frames, {size[0]}x{size[1]} px, {target.stat().st_size // 1024} KiB")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
