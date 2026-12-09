"""An assignment sheet drawn as a PNG, the picture the Toad Bot's /postassigns posts to Discord and officers download
from the hub (docs/assignments.md "Posting to Discord"). Names are in their class colours from the sheet's roster and
rows carry their raid markers, drawn here so nothing is fetched from the game or the web."""

from __future__ import annotations

import io
import math
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont

from toads_api.assignments.catalog import GROUPS, SECTIONS, GroupSpec
from toads_api.assignments.repository import GroupBody, Row, Sheet

WIDTH = 1200
PAD = 24
GAP = 20
COLUMN = (WIDTH - 2 * PAD - 3 * GAP) // 4
LINE = 26
# The most lines of notes drawn for a group and for the whole sheet; the hub keeps every word.
GROUP_NOTE_LINES = 12
SHEET_NOTE_LINES = 20
ICON = 16
BACKGROUND = (12, 14, 13)
BAR = (32, 34, 33)
RULE = (190, 30, 30)
TEXT = (235, 235, 230)
MUTED = (165, 170, 165)
# The game's class colours, as Raid-Helper and Warcraft Logs show them.
CLASS_COLOURS: dict[str, tuple[int, int, int]] = {
    "warrior": (198, 155, 109),
    "paladin": (244, 140, 186),
    "hunter": (170, 211, 114),
    "rogue": (255, 244, 104),
    "priest": (255, 255, 255),
    "shaman": (0, 112, 221),
    "mage": (63, 199, 235),
    "warlock": (135, 136, 238),
    "druid": (255, 124, 10),
}
_MARKER_COLOURS = {
    "star": (255, 220, 40),
    "circle": (255, 140, 20),
    "diamond": (200, 70, 230),
    "triangle": (60, 200, 60),
    "moon": (200, 215, 235),
    "square": (40, 140, 255),
    "cross": (230, 40, 40),
    "skull": (240, 240, 240),
}


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return ImageFont.load_default(size=size)


BODY = _font(17)
HEAD = _font(18)
TITLE = _font(26)


def _star(cx: float, cy: float, r: float) -> list[tuple[float, float]]:
    points = []
    for i in range(10):
        angle = -math.pi / 2 + i * math.pi / 5
        radius = r if i % 2 == 0 else r * 0.45
        points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return points


def draw_marker(draw: ImageDraw.ImageDraw, marker: str, x: float, y: float, size: float = ICON) -> None:
    """The raid marker `marker` in a `size` square whose top left is (x, y); nothing for an unknown one."""
    colour = _MARKER_COLOURS.get(marker)
    if colour is None:
        return
    r = size / 2
    cx, cy = x + r, y + r
    box = (x, y, x + size, y + size)
    if marker == "star":
        draw.polygon(_star(cx, cy, r), fill=colour)
    elif marker == "circle":
        draw.ellipse(box, fill=colour)
    elif marker == "diamond":
        draw.polygon([(cx, y), (x + size, cy), (cx, y + size), (x, cy)], fill=colour)
    elif marker == "triangle":
        draw.polygon([(cx, y), (x + size, y + size), (x, y + size)], fill=colour)
    elif marker == "moon":
        draw.ellipse(box, fill=colour)
        draw.ellipse((x + r * 0.6, y - r * 0.2, x + size + r * 0.6, y + size - r * 0.2), fill=BACKGROUND)
    elif marker == "square":
        draw.rectangle((x + 1, y + 1, x + size - 1, y + size - 1), fill=colour)
    elif marker == "cross":
        draw.line((x + 2, y + 2, x + size - 2, y + size - 2), fill=colour, width=4)
        draw.line((x + size - 2, y + 2, x + 2, y + size - 2), fill=colour, width=4)
    else:  # skull
        draw.ellipse((x + 1, y, x + size - 1, y + size * 0.8), fill=colour)
        draw.rectangle((x + r * 0.55, y + size * 0.6, x + size - r * 0.55, y + size), fill=colour)
        for ex in (cx - r * 0.4, cx + r * 0.4):
            draw.ellipse((ex - r * 0.25, cy - r * 0.3, ex + r * 0.25, cy + r * 0.2), fill=BACKGROUND)


def _width(text: str, font: ImageFont.FreeTypeFont | ImageFont.ImageFont) -> float:
    return float(font.getlength(text))


def _clip(text: str, width: float, font: ImageFont.FreeTypeFont | ImageFont.ImageFont) -> str:
    if _width(text, font) <= width:
        return text
    while text and _width(text + "…", font) > width:
        text = text[:-1]
    return text + "…"


def _pieces(word: str, width: float, font: ImageFont.FreeTypeFont | ImageFont.ImageFont) -> list[str]:
    """`word` cut into pieces no wider than `width`, so a long link or name runs on rather than being cut off."""
    pieces: list[str] = []
    while _width(word, font) > width:
        cut = next((n for n in range(len(word) - 1, 0, -1) if _width(word[:n], font) <= width), 1)
        pieces.append(word[:cut])
        word = word[cut:]
    return [*pieces, word]


def wrap(text: str, width: float, font: ImageFont.FreeTypeFont | ImageFont.ImageFont, limit: int = 0) -> list[str]:
    """`text` broken into lines no wider than `width`, keeping the officer's own line breaks; with a `limit`, at most
    that many lines, the last ending in "…" when some were left out."""
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        line = ""
        for word in paragraph.split():
            for piece in _pieces(word, width, font):
                candidate = f"{line} {piece}".strip() if line else piece
                if line and _width(candidate, font) > width:
                    lines.append(line)
                    line = piece
                else:
                    line = candidate
        lines.append(line)
    if limit and len(lines) > limit:
        lines = [*lines[: limit - 1], _clip(lines[limit - 1] + " …", width, font)]
    return lines


@dataclass(frozen=True)
class _Block:
    spec: GroupSpec
    body: GroupBody
    notes: list[str]

    @property
    def height(self) -> int:
        return LINE + 8 + LINE * len(self.body.rows) + (LINE - 6) * len(self.notes) + 10


class _Painter:
    def __init__(self, sheet: Sheet, night: str) -> None:
        self.sheet = sheet
        self.night = night
        self.classes = {e.name.casefold(): e.wow_class for e in sheet.roster.entries}

    def colour_of(self, name: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
        return CLASS_COLOURS.get(self.classes.get(name.casefold(), ""), fallback)

    def sections(self) -> list[tuple[str, list[list[_Block]]]]:
        """Each section with a group, its groups in rows of up to four columns."""
        out = []
        for section, heading in SECTIONS.items():
            blocks = [
                _Block(spec, body, wrap(body.notes, COLUMN, BODY, GROUP_NOTE_LINES) if body.notes else [])
                for gid, spec in GROUPS.items()
                if spec.section == section and (body := self.sheet.body.groups.get(gid)) is not None
            ]
            if blocks:
                out.append((heading, [blocks[i : i + 4] for i in range(0, len(blocks), 4)]))
        return out

    def height(self, sections: list[tuple[str, list[list[_Block]]]], notes: list[str]) -> int:
        h = PAD + 40 + (LINE - 6) * len(notes) + (10 if notes else 0)
        for _, lines in sections:
            h += 44 + sum(max(b.height for b in line) + GAP for line in lines)
        return h + (0 if sections else LINE) + 34 + PAD

    def row(self, draw: ImageDraw.ImageDraw, spec: GroupSpec, row: Row, x: int, y: int) -> None:
        left = x
        if spec.marker:
            if row.marker:
                draw_marker(draw, row.marker, x, y + 4)
            left = x + ICON + 8
        has_to = spec.to is not None and bool(row.to)
        who_width = (COLUMN - (left - x)) * (0.55 if has_to else 1.0)
        draw.text((left, y + 2), _clip(row.who, who_width - 6, BODY), font=BODY, fill=self.colour_of(row.who, TEXT))
        if has_to:
            to_x = left + who_width
            draw.line((to_x - 4, y + 2, to_x - 4, y + LINE - 2), fill=(90, 90, 90), width=1)
            text = _clip(row.to, COLUMN - (to_x - x) - 2, BODY)
            draw.text((to_x + 2, y + 2), text, font=BODY, fill=self.colour_of(row.to, MUTED))

    def block(self, draw: ImageDraw.ImageDraw, block: _Block, x: int, y: int) -> None:
        draw.rectangle((x, y, x + COLUMN, y + LINE), fill=BAR)
        draw.text((x + 8, y + 3), block.spec.name, font=HEAD, fill=TEXT, stroke_width=0.4, stroke_fill=TEXT)
        y += LINE + 8
        for row in block.body.rows:
            self.row(draw, block.spec, row, x + 4, y)
            y += LINE
        for line in block.notes:
            draw.text((x + 4, y + 2), line, font=BODY, fill=MUTED)
            y += LINE - 6

    def paint(self) -> bytes:
        notes = wrap(self.sheet.body.notes, WIDTH - 2 * PAD, BODY, SHEET_NOTE_LINES) if self.sheet.body.notes else []
        sections = self.sections()
        image = Image.new("RGB", (WIDTH, self.height(sections, notes)), BACKGROUND)
        draw = ImageDraw.Draw(image)
        y = PAD
        draw.text((PAD, y), _clip(f"{self.sheet.title} · {self.night}", WIDTH - 2 * PAD, TITLE), font=TITLE, fill=TEXT)
        y += 40
        for note in notes:
            draw.text((PAD, y), note, font=BODY, fill=MUTED)
            y += LINE - 6
        y += 10 if notes else 0
        for heading, lines in sections:
            draw.rectangle((PAD, y, WIDTH - PAD, y + 30), fill=BAR)
            draw.text((PAD + 10, y + 5), heading, font=HEAD, fill=TEXT, stroke_width=0.4, stroke_fill=TEXT)
            draw.line((PAD, y + 31, WIDTH - PAD, y + 31), fill=RULE, width=3)
            y += 44
            for blocks in lines:
                for i, block in enumerate(blocks):
                    self.block(draw, block, PAD + i * (COLUMN + GAP), y)
                y += max(b.height for b in blocks) + GAP
        if not sections:
            draw.text((PAD, y), "No assignments yet.", font=BODY, fill=MUTED)
        footer = f"toads · assignment sheet {self.sheet.id}"
        draw.text((PAD, image.height - PAD - 20), footer, font=_font(14), fill=MUTED)
        out = io.BytesIO()
        image.save(out, format="PNG", optimize=True)
        return out.getvalue()


def render(sheet: Sheet, night: str) -> bytes:
    """The sheet as a PNG, headed with its title and the night's name."""
    return _Painter(sheet, night).paint()
