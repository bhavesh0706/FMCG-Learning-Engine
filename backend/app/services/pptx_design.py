"""
Design system and layout library for every PowerPoint the app makes (services/report_composer.py
draws the standard deck and every request with these layouts).

A 16:9 deck in the ShelfVoice brand: deep navy #001D39, blue #0A4174, amber #F5A623, white cards
on a soft background, one font, a footer with the source line and the slide number on every slide.
Only python-pptx shapes and native charts are used, so every slide stays editable.

Frame
  cover, divider, frame (kicker + one-sentence headline + chips + footer), speaker notes
Layouts (each fills the content area whatever the number of items; text shrinks to a minimum size,
then is cut with "…", so nothing overflows or overlaps)
  big_numbers, point_cards, chart_takeaways, before_after, comparison, table, quotes, statement,
  action_plan, unavailable
Positive / concern colours are teal / orange (readable with colour blindness) and always come with
▲ ▼ ● or a word.
"""

from __future__ import annotations

import math
from datetime import datetime

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

# ---- palette (the application's colours) ----
DEEP = RGBColor(0x00, 0x1D, 0x39)
NAVY = RGBColor(0x0A, 0x41, 0x74)
NAVY_2 = RGBColor(0x12, 0x55, 0x93)
SKY = RGBColor(0x3D, 0x8B, 0xD8)
AMBER = RGBColor(0xF5, 0xA6, 0x23)
AMBER_SOFT = RGBColor(0xFE, 0xF3, 0xDE)
GOLD = AMBER
INK = RGBColor(0x1B, 0x2A, 0x3A)
MUTED = RGBColor(0x5B, 0x6B, 0x7C)
LINE = RGBColor(0xDD, 0xE5, 0xEE)
BG = RGBColor(0xF4, 0xF7, 0xFB)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
SOFT = RGBColor(0xE7, 0xEF, 0xF8)
# Colour-blind-safe pair (teal / orange), always with a sign and a word
POS, POS_SOFT = RGBColor(0x0E, 0x7C, 0x7B), RGBColor(0xE0, 0xF2, 0xF1)
NEG, NEG_SOFT = RGBColor(0xC4, 0x5A, 0x0C), RGBColor(0xFB, 0xEC, 0xDF)
MIX, MIX_SOFT = RGBColor(0x6B, 0x5B, 0x3E), RGBColor(0xF1, 0xEC, 0xE2)
TONES = {"pos": (POS, POS_SOFT, "▲"), "neg": (NEG, NEG_SOFT, "▼"), "mix": (MIX, MIX_SOFT, "●"), "neu": (MIX, MIX_SOFT, "●")}
ACCENTS = (NAVY, SKY, AMBER, NAVY_2)  # one per content slide, in turn
FONT = "Calibri"
SCRIPT_FONT = "Nirmala UI"  # Devanagari and other Indian scripts (PowerPoint and LibreOffice fall back from it)
W, H = 13.333, 7.5  # inches
# The content area of a content slide (below the headline, above the footer)
CX, CY, CW, CH = 0.6, 2.1, W - 1.2, 4.65
MIN_TEXT = 14  # card text never smaller
MIN_SMALL = 11  # chips and footers never smaller


def _wide(text: str) -> bool:
    return any(ord(c) > 0x24F and not 0x2000 <= ord(c) <= 0x2BFF for c in str(text))


def _cut(text, n) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: max(1, n - 1)].rstrip() + "…"


def text_lines(text, w: float, size: float, bold: bool = False) -> int:
    """Lines the text takes in a box w inches wide (a slightly generous estimate: words don't split)."""
    per = (0.6 if _wide(text) else 0.56 if bold else 0.52) * size / 72
    width = max(w - 0.08, 0.3)
    return sum(max(1, math.ceil(len(p) * per * 1.08 / width)) for p in str(text or "").split("\n"))


def fit(text, w: float, h: float, size: float, min_size: float, bold: bool = False) -> tuple:
    """(font size, text, height used): the largest size from size down to min_size at which the text fits
    the box; at min_size, the text cut with "…" to the lines that fit."""
    text = str(text or "")
    s = size
    while s > min_size and text_lines(text, w, s, bold) * s * 1.2 / 72 > h:
        s -= 1
    lines = text_lines(text, w, s, bold)
    if lines * s * 1.2 / 72 > h:
        keep = max(1, int(h * 72 / (s * 1.2)))
        per_line = max(6, int((max(w - 0.08, 0.3)) * 72 / ((0.6 if _wide(text) else 0.56 if bold else 0.52) * s * 1.08)))
        text = _cut(text.replace("\n", " "), keep * per_line)
        lines = text_lines(text, w, s, bold)
    return s, text, min(h, lines * s * 1.2 / 72)


class Deck:
    """A presentation in the brand; layouts draw into a slide's content area."""

    def __init__(self, brand: str = "ShelfVoice", footer: str = ""):
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Inches(W), Inches(H)
        self.blank = self.prs.slide_layouts[6]
        self.brand, self.footer = brand, footer
        self.count = 0

    # ---------------------------------------------------------------- primitives
    @staticmethod
    def box(slide, x, y, w, h, fill=None, line=None, shape=MSO_SHAPE.RECTANGLE, radius=None, line_w=0.75):
        s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(max(w, 0.01)), Inches(max(h, 0.01)))
        if fill is None:
            s.fill.background()
        else:
            s.fill.solid()
            s.fill.fore_color.rgb = fill
        if line is None:
            s.line.fill.background()
        else:
            s.line.color.rgb = line
            s.line.width = Pt(line_w)
        if radius is not None and shape == MSO_SHAPE.ROUNDED_RECTANGLE:
            s.adjustments[0] = radius
        s.shadow.inherit = False
        s.text_frame.text = ""
        return s

    @staticmethod
    def _run(r, size, bold=False, color=INK, italic=False):
        r.font.size, r.font.bold, r.font.italic, r.font.name = Pt(size), bold, italic, FONT
        r.font.color.rgb = color
        rpr = r._r.get_or_add_rPr()
        for tag in ("a:ea", "a:cs"):  # Indian scripts render in a font that has them
            el = rpr.find(qn(tag))
            if el is None:
                el = rpr.makeelement(qn(tag), {})
                rpr.append(el)
            el.set("typeface", SCRIPT_FONT)

    def text(self, slide, x, y, w, h, value, size=14, bold=False, color=INK, align=PP_ALIGN.LEFT, italic=False,
             anchor=MSO_ANCHOR.TOP, min_size=None):
        """A text box; with min_size the text is fitted to the box (shrunk, then cut with "…")."""
        value = "" if value is None else str(value)
        if min_size is not None:
            size, value, _ = fit(value, w, h, size, min_size, bold)
        tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(max(w, 0.1)), Inches(max(h, 0.1)))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = Inches(0.02)
        tf.margin_top = tf.margin_bottom = Inches(0.01)
        tf.vertical_anchor = anchor
        for i, line in enumerate(value.split("\n")):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.alignment = align
            r = p.add_run()
            r.text = line
            self._run(r, size, bold, color, italic)
        tb.fitted_size = size
        return tb

    def _shape_text(self, shape, value, size, bold, color, align=PP_ALIGN.CENTER):
        tf = shape.text_frame
        tf.text = ""
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = Inches(0.06)
        tf.margin_top = tf.margin_bottom = Inches(0.01)
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.alignment = align
        r = p.add_run()
        r.text = str(value)
        self._run(r, size, bold, color)

    def notes(self, slide, text: str):
        """Speaker notes: the full detail and the sources, so the slide itself stays short."""
        if text:
            slide.notes_slide.notes_text_frame.text = text[:6000]

    @staticmethod
    def tone(tone, accent=NAVY) -> tuple:
        return TONES.get(tone) or (accent, SOFT, "●")

    def chip(self, slide, x, y, value, tone=None, max_w=4.0, fill=WHITE, accent=NAVY) -> float:
        """A proof chip: a pill with the source of a point ("1 of 5 consumers · Q4"). Returns its width."""
        color = self.tone(tone, accent)[0]
        size = MIN_SMALL
        value = _cut(value, max(6, int((max_w - 0.3) * 72 / (0.55 * size))))
        w = min(max_w, 0.34 + len(value) * 0.55 * size / 72)
        c = self.box(slide, x, y, w, 0.34, fill=fill, line=LINE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.5)
        self._shape_text(c, value, size, True, color)
        return w

    def badge(self, slide, x, y, size, mark, color, soft):
        b = self.box(slide, x, y, size, size, fill=soft, shape=MSO_SHAPE.OVAL)
        self._shape_text(b, mark, max(13, int(size * 40)), True, color)

    # ---------------------------------------------------------------- frames
    def logo(self, slide, x, y, size=0.5, on_dark=True):
        """The application mark: a speech bubble with a play button and an amber spark."""
        k = size / 1024
        self.box(slide, x, y, size, size, fill=NAVY_2 if on_dark else NAVY, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.22)
        self.box(slide, x + 232 * k, y + 248 * k, 560 * k, 440 * k, fill=WHITE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.27)
        tail = self.box(slide, x + 300 * k, y + 640 * k, 150 * k, 160 * k, fill=WHITE, shape=MSO_SHAPE.RIGHT_TRIANGLE)
        tail.rotation = 180
        play = self.box(slide, x + 430 * k, y + 360 * k, 200 * k, 216 * k, fill=NAVY, shape=MSO_SHAPE.ISOSCELES_TRIANGLE)
        play.rotation = 90
        self.box(slide, x + 716 * k, y + 218 * k, 88 * k, 88 * k, fill=AMBER, shape=MSO_SHAPE.OVAL)

    def cover(self, title: str, subtitle: str, facts: list = (), date: str = ""):
        """Dark cover: brand, title, what the report covers, and 0–3 key facts (only when asked for)."""
        s = self.prs.slides.add_slide(self.blank)
        self.count += 1
        self.box(s, 0, 0, W, H, fill=DEEP)
        self.box(s, 8.6, -2.4, 7.4, 7.4, fill=NAVY, shape=MSO_SHAPE.OVAL)
        self.box(s, 10.9, 4.9, 3.6, 3.6, fill=NAVY_2, shape=MSO_SHAPE.OVAL)
        self.box(s, 11.75, 1.15, 0.55, 0.55, fill=AMBER, shape=MSO_SHAPE.OVAL)
        self.logo(s, 0.8, 0.65, 0.5)
        self.text(s, 1.45, 0.72, 6, 0.4, self.brand, 14, True, WHITE)
        facts = list(facts or [])[:3]
        top = 2.0 if facts else 2.45
        self.box(s, 0.8, top + 0.1, 0.09, 2.0, fill=AMBER)
        self.text(s, 1.1, top, 8.4, 0.4, "CONSUMER INSIGHTS REPORT", 12, True, AMBER)
        self.text(s, 1.1, top + 0.38, 8.4, 1.45, title, 40, True, WHITE, min_size=26)
        used = fit(title, 8.4, 1.45, 40, 26, True)[2]
        self.text(s, 1.1, top + 0.5 + used, 8.2, 0.75, subtitle, 16, False, RGBColor(0xB9, 0xC9, 0xDA), min_size=12)
        x = 1.1
        for value, label in facts:
            card = self.box(s, x, 5.05, 2.55, 1.25, fill=NAVY, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.12)
            card.line.color.rgb = NAVY_2
            self.text(s, x + 0.22, 5.17, 2.2, 0.6, value, 26, True, WHITE, min_size=16)
            self.text(s, x + 0.22, 5.78, 2.2, 0.4, label, 12, False, RGBColor(0xB9, 0xC9, 0xDA), min_size=11)
            x += 2.75
        self.text(s, 1.1, 6.75, 6, 0.3, date or datetime.utcnow().strftime("%d %B %Y"), 12, False, RGBColor(0x8F, 0xA6, 0xBE))
        return s

    def divider(self, kicker: str, title: str, subtitle: str = ""):
        """A section opener (decks longer than about 8 slides)."""
        s = self.prs.slides.add_slide(self.blank)
        self.count += 1
        self.box(s, 0, 0, W, H, fill=NAVY)
        self.box(s, -1.6, 3.2, 6.2, 6.2, fill=NAVY_2, shape=MSO_SHAPE.OVAL)
        self.box(s, 1.0, 2.75, 0.09, 1.6, fill=AMBER)
        self.text(s, 1.3, 2.65, 10, 0.3, _cut(kicker, 70).upper(), 13, True, AMBER, min_size=11)
        self.text(s, 1.3, 3.0, 10.5, 1.0, title, 40, True, WHITE, min_size=24)
        if subtitle:
            self.text(s, 1.3, 4.0, 10.5, 0.5, subtitle, 16, False, RGBColor(0xC9, 0xD6, 0xE4), min_size=12)
        self.text(s, W - 1.3, H - 0.5, 0.8, 0.3, str(self.count), 11, False, RGBColor(0xC9, 0xD6, 0xE4), PP_ALIGN.RIGHT)
        return s

    def frame(self, kicker: str, headline: str, accent=NAVY, chip: str = "", tag: str = "", source: str = ""):
        """A content slide: kicker, one-sentence headline, product chip, a "Directional · n = X" tag on small
        samples, and a footer with the deck title, the source line and the slide number."""
        s = self.prs.slides.add_slide(self.blank)
        self.count += 1
        self.box(s, 0, 0, W, H, fill=BG)
        self.box(s, 0, 0, W, 0.09, fill=DEEP)
        self.box(s, 0.6, 0.48, 0.5, 0.07, fill=accent)
        head_w = 9.0 if chip or tag else 12.1
        self.text(s, 0.6, 0.6, head_w, 0.32, (kicker or "").upper(), 12, True, NAVY if accent == AMBER else accent, min_size=11)
        self.text(s, 0.6, 0.92, head_w + 0.6, 1.08, headline, 30, True, DEEP, min_size=20)
        if chip:
            w = min(3.4, 0.34 + 0.085 * len(chip))
            c = self.box(s, W - 0.6 - w, 0.6, w, 0.38, fill=WHITE, line=LINE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.5)
            self._shape_text(c, _cut(chip, int((w - 0.3) / 0.085)), 11, True, NAVY)
        if tag:
            w = min(3.4, 0.34 + 0.08 * len(tag))
            c = self.box(s, W - 0.6 - w, 1.06, w, 0.34, fill=AMBER_SOFT, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.5)
            self._shape_text(c, tag, 11, True, MIX)
        self.box(s, 0.6, H - 0.5, W - 1.2, 0.012, fill=LINE)
        foot = " · ".join(x for x in (self.footer or self.brand, f"Source: {source}" if source else "") if x)
        self.text(s, 0.6, H - 0.44, 11.0, 0.3, _cut(foot, 150), 11, False, MUTED)
        self.text(s, W - 1.4, H - 0.44, 0.8, 0.3, str(self.count), 11, True, NAVY, PP_ALIGN.RIGHT)
        return s

    # ---------------------------------------------------------------- building blocks
    def card(self, slide, x, y, w, h, headline, detail="", chip="", tone=None, badge="", accent=NAVY):
        """A point: badge (number or ▲ ▼ ●), headline, one-line detail, proof chip. Sizes follow the card."""
        color, soft, mark = self.tone(tone, accent)
        self.box(slide, x, y, w, h, fill=WHITE, line=LINE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.05)
        self.box(slide, x + 0.12, y, w - 0.24, 0.07, fill=color)
        pad = 0.26 if min(w, h) < 2.6 else 0.36
        big = h >= 2.8 and w >= 3.2
        bsz = 0.62 if big else 0.46
        head_size, detail_size = (24 if big else 18), (17 if big else 14)
        chip_h = 0.46 if chip else 0.0
        inner = w - 2 * pad
        if h < 1.25 or h - 2 * pad - bsz - 0.22 - chip_h < 0.45:  # a short card: badge left, text right
            side = bool(chip) and w >= 7  # a wide row: the chip on the right, else under the text
            self.badge(slide, x + pad, y + (h - bsz) / 2 if side or h < 1.25 else y + 0.2, bsz, badge or mark, color, soft)
            tx = x + pad + bsz + 0.2
            tw = w - (tx - x) - pad - (2.6 if side else 0)
            room = h - 0.24 - (0.42 if chip and not side else 0)
            hs, ht, hh = fit(headline, tw, max(0.3, room * (0.55 if detail else 1.0)), 17, MIN_TEXT, True)
            self.text(slide, tx, y + 0.12, tw, hh + 0.05, ht, hs, True, DEEP)
            if detail and room - hh - 0.04 >= MIN_TEXT * 1.2 / 72:
                ds, dt, dh = fit(detail, tw, room - hh - 0.04, 14, MIN_TEXT)
                self.text(slide, tx, y + 0.14 + hh, tw, dh + 0.05, dt, ds, False, INK)
            if side:
                self.chip(slide, x + w - pad - 2.5, y + (h - 0.34) / 2, chip, tone, max_w=2.5, accent=accent)
            elif chip:
                self.chip(slide, tx, y + h - 0.12 - 0.34, chip, tone, max_w=tw, accent=accent)
            return
        self.badge(slide, x + pad, y + pad + 0.06, bsz, badge or mark, color, soft)
        top = y + pad + bsz + 0.22
        avail = y + h - pad - chip_h - top
        hs, ht, hh = fit(headline, inner, avail * (0.55 if detail else 1.0), head_size, MIN_TEXT + 1, True)
        ds, dt, dh = fit(detail, inner, max(0.3, avail - hh - 0.12), detail_size, MIN_TEXT) if detail else (0, "", 0)
        block = hh + (dh + 0.12 if detail else 0)
        off = max(0.0, (avail - block) / 2) if big else 0.0  # a big card with little text: the text sits mid-card
        self.text(slide, x + pad, top + off, inner, hh + 0.08, ht, hs, True, DEEP)
        if detail:
            self.text(slide, x + pad, top + off + hh + 0.12, inner, dh + 0.08, dt, ds, False, INK)
        if chip:
            self.chip(slide, x + pad, y + h - pad - 0.34, chip, tone, max_w=inner, accent=accent)

    def table(self, slide, x, y, w, headers, rows, col_w=None, max_rows=12, highlight=(), h=None):
        """A styled table; highlighted rows (e.g. the leader, the rows asked about) are tinted amber."""
        rows = rows[:max_rows]
        n = len(rows) + 1
        row_h = min(0.62, max(0.38, (h or CH) / n))
        size = 15 if len(rows) <= 5 else 13 if len(rows) <= 9 else 12
        shape = slide.shapes.add_table(n, len(headers), Inches(x), Inches(y), Inches(w), Inches(row_h * n))
        t = shape.table
        widths = col_w or ([w * 0.34] + [w * 0.66 / max(1, len(headers) - 1)] * (len(headers) - 1) if len(headers) > 1 else [w])
        for i, cw in enumerate(widths):
            t.columns[i].width = Inches(cw)
        for r in range(n):
            t.rows[r].height = Inches(row_h)
            for c in range(len(headers)):
                cell = t.cell(r, c)
                value = str(headers[c]) if r == 0 else ("–" if rows[r - 1][c] is None else str(rows[r - 1][c]))
                cell.text = ""
                p = cell.text_frame.paragraphs[0]
                p.alignment = PP_ALIGN.LEFT if c == 0 else PP_ALIGN.CENTER
                run = p.add_run()
                run.text = _cut(value, int(widths[c] * 72 / (0.55 * size)) * 2)
                self._run(run, size if r else 13, r == 0 or c == 0, WHITE if r == 0 else INK)
                cell.fill.solid()
                cell.fill.fore_color.rgb = NAVY if r == 0 else (AMBER_SOFT if (r - 1) in highlight else (WHITE if r % 2 else BG))
                cell.margin_left = cell.margin_right = Inches(0.12)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        return shape

    # ---------------------------------------------------------------- charts (native, editable)
    @staticmethod
    def _chart_text(chart, size=12):
        chart.has_title = False  # the headline says what the chart shows
        chart.font.size, chart.font.name = Pt(size), FONT
        chart.font.color.rgb = MUTED
        return chart

    def bar_chart(self, slide, x, y, w, h, categories, values, horizontal=False, color=NAVY, number_format='0',
                  max_value=None, colors=None, labels=None):
        """A bar (horizontal: long labels) or column chart with data labels; labels = text per bar ("1 of 5")."""
        data = CategoryChartData()
        data.categories = [_cut(c, 40) for c in categories]
        data.add_series("Value", [v if v is not None else 0 for v in values])
        kind = XL_CHART_TYPE.BAR_CLUSTERED if horizontal else XL_CHART_TYPE.COLUMN_CLUSTERED
        chart = slide.shapes.add_chart(kind, Inches(x), Inches(y), Inches(w), Inches(h), data).chart
        self._chart_text(chart)
        chart.has_legend = False
        plot = chart.plots[0]
        plot.gap_width = 60 if len(values) > 3 else 110
        plot.has_data_labels = True
        dl = plot.data_labels
        dl.number_format, dl.number_format_is_linked = number_format, False
        dl.font.size, dl.font.bold, dl.font.color.rgb = Pt(13), True, DEEP
        dl.position = XL_LABEL_POSITION.OUTSIDE_END
        series = plot.series[0]
        series.format.fill.solid()
        series.format.fill.fore_color.rgb = color
        for i, c in enumerate(colors or []):
            pt = series.points[i]
            pt.format.fill.solid()
            pt.format.fill.fore_color.rgb = c
        for i, text in enumerate(labels or []):
            tf = series.points[i].data_label.text_frame
            tf.text = str(text)
            for p in tf.paragraphs:
                for r in p.runs:
                    r.font.size, r.font.bold, r.font.color.rgb = Pt(13), True, DEEP
            series.points[i].data_label.position = XL_LABEL_POSITION.OUTSIDE_END
        va = chart.value_axis
        va.has_major_gridlines = False
        va.visible = False
        if max_value:
            va.maximum_scale = max_value
        va.minimum_scale = 0
        ca = chart.category_axis
        ca.format.line.color.rgb = LINE
        ca.tick_labels.font.size = Pt(13)
        ca.tick_labels.font.color.rgb = INK
        if horizontal:
            ca.reverse_order = True
        return chart

    def stacked_bar(self, slide, x, y, w, h, categories, series: dict, colors: list):
        """One stacked bar per category (e.g. positive / mixed / negative), with a legend."""
        data = CategoryChartData()
        data.categories = [_cut(c, 40) for c in categories]
        for name, values in series.items():
            data.add_series(name, values)
        chart = slide.shapes.add_chart(XL_CHART_TYPE.BAR_STACKED, Inches(x), Inches(y), Inches(w), Inches(h), data).chart
        self._chart_text(chart)
        chart.has_legend = True
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.include_in_layout = False
        chart.legend.font.size = Pt(12)
        plot = chart.plots[0]
        plot.gap_width = 50
        plot.has_data_labels = True
        plot.data_labels.number_format, plot.data_labels.number_format_is_linked = '0;;;', False
        plot.data_labels.font.size, plot.data_labels.font.bold = Pt(13), True
        plot.data_labels.font.color.rgb = WHITE
        for s, c in zip(plot.series, colors):
            s.format.fill.solid()
            s.format.fill.fore_color.rgb = c
        chart.value_axis.visible = False
        chart.value_axis.has_major_gridlines = False
        chart.category_axis.tick_labels.font.size = Pt(13)
        chart.category_axis.reverse_order = True
        return chart

    # ---------------------------------------------------------------- layouts
    @staticmethod
    def grid(n: int) -> list:
        """Cell boxes (x, y, w, h) that fill the content area for n cards: 1, 2, 3 across; 4 as 2×2;
        5–6 as 3×2 (5: the second row has 2 wider cards)."""
        gap = 0.25
        if n <= 3:
            w = (CW - gap * (n - 1)) / max(1, n)
            return [(CX + i * (w + gap), CY, w, CH) for i in range(n)]
        rows = [2, 2] if n == 4 else [3, n - 3]
        h = (CH - gap) / 2
        out = []
        for r, k in enumerate(rows):
            w = (CW - gap * (k - 1)) / k
            out += [(CX + i * (w + gap), CY + r * (h + gap), w, h) for i in range(k)]
        return out

    def point_cards(self, slide, points: list, accent=NAVY, numbered=False):
        """2–6 cards in a grid that fills the width (each: badge, headline, detail, proof chip)."""
        points = points[:6]
        for i, (p, (x, y, w, h)) in enumerate(zip(points, self.grid(len(points)))):
            self.card(slide, x, y, w, h, p.get("headline"), p.get("detail"), p.get("chip"), p.get("tone"),
                      str(i + 1) if numbered or not p.get("tone") else "", accent)

    def big_numbers(self, slide, items: list, accent=NAVY):
        """1–4 large figures, each with a label and a proof line."""
        items = items[:4]
        gap = 0.3
        w = (CW - gap * (len(items) - 1)) / max(1, len(items))
        left = CX
        if len(items) == 1:  # one figure: a centred card, not a wide box with an empty half
            w = min(CW, 7.0)
            left = CX + (CW - w) / 2
        value_size = 88 if len(items) == 1 else 66 if len(items) == 2 else 54
        for i, it in enumerate(items):
            x = left + i * (w + gap)
            color, soft, _ = self.tone(it.get("tone"), accent)
            self.box(slide, x, CY, w, CH, fill=WHITE, line=LINE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.04)
            self.box(slide, x, CY + 0.3, 0.09, CH - 0.6, fill=color if it.get("tone") else (AMBER if i % 2 else accent))
            pad = 0.45
            vs, vt, vh = fit(it.get("value"), w - 2 * pad, 1.6, value_size, 30, True)
            ls, lt, lh = fit(it.get("label"), w - 2 * pad, 1.0, 20, MIN_TEXT, True)
            block = vh + 0.15 + lh + (0.6 if it.get("chip") else 0)
            top = CY + max(0.3, (CH - block) / 2)
            self.text(slide, x + pad, top, w - 2 * pad, vh + 0.1, vt, vs, True, color if it.get("tone") else DEEP)
            self.text(slide, x + pad, top + vh + 0.15, w - 2 * pad, lh + 0.08, lt, ls, True, INK)
            if it.get("chip"):
                self.chip(slide, x + pad, top + vh + lh + 0.4, it["chip"], it.get("tone"), max_w=w - 2 * pad, accent=accent)

    def chart_takeaways(self, slide, draw_chart, takeaways: list, accent=NAVY):
        """A native chart on the left (draw_chart(x, y, w, h)), 1–3 takeaway cards on the right. Without
        takeaways the chart takes the whole width."""
        takeaways = takeaways[:3]
        if not takeaways:
            draw_chart(CX, CY, CW, CH)
            return
        cw = CW * 0.6
        self.box(slide, CX, CY, cw, CH, fill=WHITE, line=LINE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.03)
        draw_chart(CX + 0.15, CY + 0.15, cw - 0.3, CH - 0.3)
        x, w = CX + cw + 0.25, CW - cw - 0.25
        gap = 0.2
        h = (CH - gap * (len(takeaways) - 1)) / len(takeaways)
        for i, p in enumerate(takeaways):
            self.card(slide, x, CY + i * (h + gap), w, h, p.get("headline"), p.get("detail"), p.get("chip"), p.get("tone"),
                      "" if p.get("tone") else str(i + 1), accent)

    def before_after(self, slide, changes: list, strip: list = (), accent=NAVY):
        """One card per change (≤3 as columns, more as rows): name, before → after, direction, reason, proof;
        and an optional cost strip below (label, before → after, change)."""
        changes = changes[:6]
        strip = list(strip or [])[:3]
        strip_h = 1.25 if strip else 0.0
        area_h = CH - (strip_h + 0.25 if strip else 0)
        if changes and len(changes) <= 3:
            gap = 0.25
            w = (CW - gap * (len(changes) - 1)) / len(changes)
            for i, c in enumerate(changes):
                x = CX + i * (w + gap)
                color, soft, mark = self.tone(c.get("tone"), accent)
                self.box(slide, x, CY, w, area_h, fill=WHITE, line=LINE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.05)
                self.box(slide, x + 0.12, CY, w - 0.24, 0.07, fill=color)
                pad = 0.35
                inner = w - 2 * pad
                ns, nt, nh = fit(c.get("name"), inner, 0.8, 22, 15, True)
                self.text(slide, x + pad, CY + 0.3, inner, nh + 0.1, nt, ns, True, DEEP)
                y = CY + 0.4 + nh
                vs, vt, vh = fit(f"{c.get('before')}  →  {c.get('after')}", inner, 1.0, 36, 18, True)
                self.text(slide, x + pad, y, inner, vh + 0.1, vt, vs, True, color)
                y += vh + 0.15
                if c.get("direction"):
                    self.chip(slide, x + pad, y, f"{mark} {c['direction']}", c.get("tone"), max_w=inner, fill=soft, accent=accent)
                    y += 0.5
                chip_y = CY + area_h - 0.34 - 0.3
                if c.get("detail"):
                    self.text(slide, x + pad, y, inner, max(0.3, chip_y - y - 0.1), c["detail"], 15, False, INK, min_size=MIN_TEXT)
                if c.get("chip"):
                    self.chip(slide, x + pad, chip_y, c["chip"], None, max_w=inner, accent=accent)
        elif changes:
            gap = 0.15
            h = (area_h - gap * (len(changes) - 1)) / len(changes)
            for i, c in enumerate(changes):
                y = CY + i * (h + gap)
                color, soft, mark = self.tone(c.get("tone"), accent)
                self.box(slide, CX, y, CW, h, fill=WHITE, line=LINE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.08)
                self.box(slide, CX, y + 0.1, 0.07, h - 0.2, fill=color)
                self.text(slide, CX + 0.3, y, 3.0, h, c.get("name"), 16, True, DEEP, anchor=MSO_ANCHOR.MIDDLE, min_size=MIN_TEXT)
                self.text(slide, CX + 3.4, y, 3.6, h, f"{c.get('before')}  →  {c.get('after')}", 18, True, color,
                          anchor=MSO_ANCHOR.MIDDLE, min_size=MIN_TEXT)
                self.text(slide, CX + 7.1, y, CW - 7.1 - 2.9, h, f"{mark} {c.get('direction') or ''}  {c.get('detail') or ''}".strip(),
                          14, False, INK, anchor=MSO_ANCHOR.MIDDLE, min_size=MIN_TEXT)
                if c.get("chip"):
                    self.chip(slide, CX + CW - 2.75, y + (h - 0.34) / 2, c["chip"], None, max_w=2.6, accent=accent)
        if strip:
            y = CY + CH - strip_h
            gap = 0.25
            w = (CW - gap * (len(strip) - 1)) / len(strip)
            for i, (label, value, delta) in enumerate(strip):
                x = CX + i * (w + gap)
                self.box(slide, x, y, w, strip_h, fill=SOFT if i % 2 else AMBER_SOFT, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.08)
                self.text(slide, x + 0.3, y + 0.14, w - 0.6, 0.32, label.upper(), 12, True, MUTED, min_size=MIN_SMALL)
                self.text(slide, x + 0.3, y + 0.46, w - 0.6, 0.45, value, 20, True, DEEP, min_size=MIN_TEXT)
                if delta:
                    self.text(slide, x + 0.3, y + 0.86, w - 0.6, 0.32, delta, 14, True, NAVY, min_size=MIN_SMALL)

    def comparison(self, slide, columns: list, accent=NAVY):
        """Side-by-side columns (products, surveys, groups); the leader is highlighted."""
        columns = columns[:4]
        gap = 0.25
        w = (CW - gap * (len(columns) - 1)) / max(1, len(columns))
        for i, col in enumerate(columns):
            x = CX + i * (w + gap)
            lead = col.get("leader")
            self.box(slide, x, CY, w, CH, fill=WHITE, line=AMBER if lead else LINE, shape=MSO_SHAPE.ROUNDED_RECTANGLE,
                     radius=0.04, line_w=2.5 if lead else 0.75)
            self.box(slide, x + 0.12, CY, w - 0.24, 0.08, fill=AMBER if lead else accent)
            pad = 0.32
            inner = w - 2 * pad
            ns, nt, nh = fit(col.get("name"), inner, 0.9, 20, MIN_TEXT, True)
            self.text(slide, x + pad, CY + 0.3, inner, nh + 0.1, nt, ns, True, DEEP)
            y = CY + 0.4 + nh
            if lead:
                self.chip(slide, x + pad, y, "▲ " + (col.get("lead_label") or "Leader"), "pos", max_w=inner, fill=AMBER_SOFT)
                y += 0.5
            if col.get("value"):
                vs, vt, vh = fit(col["value"], inner, 1.0, 48, 24, True)
                self.text(slide, x + pad, y, inner, vh + 0.1, vt, vs, True, NAVY)
                self.text(slide, x + pad, y + vh + 0.05, inner, 0.35, col.get("value_label", ""), 13, False, MUTED, min_size=MIN_SMALL)
                y += vh + 0.55
            rows = col.get("metrics") or []
            row_h = min(0.62, max(0.4, (CY + CH - 0.25 - y) / max(1, len(rows))))
            for label, value in rows:
                self.box(slide, x + pad, y, inner, 0.012, fill=LINE)
                self.text(slide, x + pad, y + 0.08, inner * 0.55, row_h - 0.1, label, 14, False, MUTED, min_size=12)
                self.text(slide, x + pad + inner * 0.55, y + 0.08, inner * 0.45, row_h - 0.1, value, 15, True, DEEP,
                          PP_ALIGN.RIGHT, min_size=12)
                y += row_h
                if y > CY + CH - 0.4:
                    break

    def quotes(self, slide, quotes: list, accent=NAVY):
        """1–4 quote cards: the consumer's words (and the original, when the data has a translation), who said
        it and a tone tag."""
        quotes = quotes[:4]
        cells = self.grid(len(quotes)) if len(quotes) > 1 else [(CX, CY, CW, CH)]
        for q, (x, y, w, h) in zip(quotes, cells):
            color, soft, mark = self.tone(q.get("tone"), accent)
            self.box(slide, x, y, w, h, fill=WHITE, line=LINE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.05)
            self.box(slide, x, y + 0.2, 0.08, h - 0.4, fill=color)
            pad = 0.4
            self.text(slide, x + pad - 0.05, y + 0.05, 1.0, 1.1, "“", 64, True, AMBER)
            foot = 0.5
            body_h = h - 0.9 - foot - (0.5 if q.get("original") else 0)
            size = 26 if len(quotes) == 1 else 20 if len(quotes) <= 3 else 17
            ts, tt, th = fit(q.get("text"), w - 2 * pad, body_h, size, MIN_TEXT)
            self.text(slide, x + pad, y + 0.85, w - 2 * pad, body_h, tt, ts, False, DEEP, italic=True)
            if q.get("original"):
                self.text(slide, x + pad, y + 0.85 + min(body_h, th) + 0.1, w - 2 * pad, 0.45, q["original"], 13, False, MUTED,
                          min_size=MIN_SMALL)
            cw = self.chip(slide, x + pad, y + h - 0.6, f"{mark} {q.get('tone_label') or 'Consumer'}", q.get("tone"),
                           max_w=2.2, fill=soft, accent=accent)
            self.text(slide, x + pad + cw + 0.15, y + h - 0.6, w - 2 * pad - cw - 0.15, 0.34, q.get("who", ""), 12, False, MUTED,
                      anchor=MSO_ANCHOR.MIDDLE, min_size=MIN_SMALL)

    def statement(self, slide, text: str, why: list = (), accent=NAVY):
        """One recommendation or conclusion as a prominent card, with 1–3 "why" chips from the data."""
        why = list(why or [])[:3]
        room = CH - (1.05 if why else 0.0)
        size, value, used = fit(text, CW - 1.6, room - 1.2, 40, 20, True)
        h = min(room, max(2.6, used + 1.5))  # the card fits its sentence; card and chips sit mid-area
        top = CY + (CH - h - (1.05 if why else 0.0)) / 2
        self.box(slide, CX, top, CW, h, fill=WHITE, line=LINE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.06)
        self.box(slide, CX, top, 0.12, h, fill=AMBER)
        self.text(slide, CX + 0.5, top + 0.05, 1.5, 1.35, "“", 80, True, SOFT)
        self.text(slide, CX + 0.8, top + 0.4, CW - 1.6, h - 0.8, value, size, True, DEEP, anchor=MSO_ANCHOR.MIDDLE)
        if why:
            y = top + h + 0.3
            gap = 0.25
            w = (CW - gap * (len(why) - 1)) / len(why)
            for i, (label, tone) in enumerate(why):
                color, soft, mark = self.tone(tone, accent)
                b = self.box(slide, CX + i * (w + gap), y, w, 0.75, fill=soft, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.3)
                self._shape_text(b, _cut(f"{mark}  {label}", int(w * 72 / (0.55 * 15)) * 2), 15, True, color)

    def action_plan(self, slide, steps: list, accent=NAVY):
        """Numbered steps: ≤4 as a timeline of columns, 5–6 as rows; owner, priority and measure as chips."""
        steps = steps[:6]
        if len(steps) <= 4:
            n = len(steps)
            gap = 0.25
            w = (CW - gap * (n - 1)) / max(1, n)
            pad = 0.32
            inner = w - 2 * pad
            head_size, detail_size = (26 if n <= 2 else 20), (17 if n <= 2 else 15)
            full = CH - 0.85
            # each card as tall as the fullest step needs (between 2.2 in and the whole area), all mid-area
            need = 0.0
            for st in steps:
                chips = [c for c in (st.get("owner"), st.get("priority"), st.get("measure"), st.get("chip")) if c]
                hh = fit(st.get("headline"), inner, full * 0.5, head_size, MIN_TEXT + 1, True)[2]
                dh = fit(st.get("detail"), inner, full * 0.4, detail_size, MIN_TEXT)[2] + 0.15 if st.get("detail") else 0
                need = max(need, 2 * pad + hh + dh + 0.45 * len(chips) + 0.2)
            h = min(full, max(2.2, need))
            line_y = CY + (CH - h - 0.85) / 2 + 0.32
            if n > 1:
                self.box(slide, CX + w / 2, line_y, CW - w, 0.05, fill=LINE)
            for i, st in enumerate(steps):
                x = CX + i * (w + gap)
                b = self.box(slide, x + w / 2 - 0.32, line_y - 0.3, 0.64, 0.64, fill=AMBER if i == 0 else accent, shape=MSO_SHAPE.OVAL)
                self._shape_text(b, str(i + 1), 20, True, DEEP if i == 0 else WHITE)
                y = line_y + 0.53
                self.box(slide, x, y, w, h, fill=WHITE, line=LINE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.05)
                self.box(slide, x + 0.12, y, w - 0.24, 0.07, fill=AMBER if i == 0 else accent)
                chips = [c for c in (st.get("owner"), st.get("priority"), st.get("measure"), st.get("chip")) if c]
                chips_h = 0.45 * len(chips)
                avail = h - 2 * pad - chips_h
                hs, ht, hh = fit(st.get("headline"), inner, avail * (0.55 if st.get("detail") else 1), head_size, MIN_TEXT + 1, True)
                self.text(slide, x + pad, y + pad, inner, hh + 0.08, ht, hs, True, DEEP)
                if st.get("detail"):
                    self.text(slide, x + pad, y + pad + hh + 0.15, inner, max(0.3, avail - hh - 0.15), st["detail"], detail_size,
                              False, INK, min_size=MIN_TEXT)
                cy = y + h - pad - chips_h + 0.05
                for c in chips:
                    self.chip(slide, x + pad, cy, c, None, max_w=inner, accent=accent)
                    cy += 0.45
            return
        gap = 0.15
        h = (CH - gap * (len(steps) - 1)) / len(steps)
        for i, st in enumerate(steps):
            chip = " · ".join(c for c in (st.get("owner"), st.get("priority"), st.get("chip")) if c)
            self.card(slide, CX, CY + i * (h + gap), CW, h, st.get("headline"), st.get("detail"), chip, None, str(i + 1), accent)

    def unavailable(self, slide, items: list):
        """What the request asked for but the surveys don't contain."""
        items = items[:6]
        gap = 0.15
        h = min(1.0, (CH - gap * (len(items) - 1)) / max(1, len(items)))
        for i, t in enumerate(items):
            self.card(slide, CX, CY + i * (h + gap), CW, h, t, "", "", "mix", "–")

    def save(self, buf):
        self.prs.save(buf)


def stars(rating) -> str:
    if rating is None:
        return ""
    full = int(round(rating))
    return "★" * full + "☆" * (5 - full)


def pct(part, whole) -> str:
    return f"{round(100 * part / whole)}%" if whole else "–"


def emu(inches: float) -> Emu:
    return Emu(int(inches * 914400))
