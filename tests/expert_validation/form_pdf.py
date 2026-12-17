# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Printable PDF of the expert form (A4, to be filled in by hand). Built from form_content.py with ReportLab;
check boxes and write-in lines are drawn, so the output does not depend on special glyphs in the font.
Called by run_expert_validation.py; needs `pip install reportlab` and a Unicode font with Turkish letters.
"""
import re
from pathlib import Path

import form_content as C

FONT_CANDIDATES = [  # (regular, bold, italic)
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf"),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
     "/System/Library/Fonts/Supplemental/Arial Italic.ttf"),
    ("/Library/Fonts/Arial.ttf", "/Library/Fonts/Arial Bold.ttf", "/Library/Fonts/Arial Italic.ttf"),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/ariali.ttf"),
]


def _markup(text: str) -> str:
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    return re.sub(r"\*(.+?)\*", r"<i>\1</i>", text)


def build_pdf(cases: list, out_path: Path) -> str:
    """Writes the form; returns '' on success or the reason it was skipped."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.pdfmetrics import registerFontFamily, stringWidth
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfgen import canvas
        from reportlab.platypus import (Flowable, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                        TableStyle)
    except ImportError:
        return "reportlab is not installed (pip install reportlab)"
    fonts = next((f for f in FONT_CANDIDATES if all(Path(p).exists() for p in f)), None)
    if fonts is None:
        return "no Unicode font found (DejaVu Sans or Arial)"
    for name, path in zip(("PF", "PF-B", "PF-I"), fonts):
        pdfmetrics.registerFont(TTFont(name, path))
    registerFontFamily("PF", normal="PF", bold="PF-B", italic="PF-I", boldItalic="PF-B")

    INK, GREY, RULE, TINT = colors.HexColor("#1a1a1a"), colors.HexColor("#555555"), colors.HexColor("#9a9a9a"), \
        colors.HexColor("#f1f3f5")
    st = lambda name, **kw: ParagraphStyle(name, **{"fontName": "PF", "textColor": INK, **kw})
    S = {
        "title": st("title", fontSize=17, leading=21, fontName="PF-B"),
        "sub": st("sub", fontSize=9, leading=12, textColor=GREY),
        "h": st("h", fontSize=13, leading=16, fontName="PF-B", spaceBefore=6, spaceAfter=4),
        "body": st("body", fontSize=10, leading=14),
        "intro": st("intro", fontSize=9.6, leading=13),
        "small": st("small", fontSize=8.5, leading=11.5),
        "case": st("case", fontSize=10, leading=13.5),
        "th": st("th", fontSize=8.5, leading=10.5, fontName="PF-B"),
        "thl": st("thl", fontSize=7.3, leading=9.2, textColor=GREY),
        "no": st("no", fontSize=10, leading=13, fontName="PF-B"),
    }
    P = lambda text, style="body": Paragraph(_markup(text), S[style])
    BOX = 4.4 * mm

    class Inline(Flowable):
        """A row of check boxes and write-in blanks that wraps like text.
        items: ("check", label) | ("blank", prefix, width, suffix)"""

        def __init__(self, items, size=10, gap=6 * mm, line_h=8.5 * mm, center=False):
            super().__init__()
            self.items, self.size, self.gap, self.line_h, self.center = items, size, gap, line_h, center

        def _w(self, it):
            if it[0] == "check":
                return BOX + 1.6 * mm + stringWidth(it[1], "PF", self.size)
            _, pre, width, suf = it
            return (stringWidth(pre, "PF", self.size) + 1.5 * mm if pre else 0) + width + \
                   (1.5 * mm + stringWidth(suf, "PF", self.size) if suf else 0)

        def wrap(self, avail_w, avail_h):
            self.rows, row, x = [], [], 0.0
            for it in self.items:
                w = self._w(it)
                if row and x + w > avail_w:
                    self.rows.append((row, x - self.gap))
                    row, x = [], 0.0
                row.append((it, x, w))
                x += w + self.gap
            if row:
                self.rows.append((row, x - self.gap))
            self.width, self.height = avail_w, len(self.rows) * self.line_h
            return self.width, self.height

        def draw(self):
            c = self.canv
            c.setLineWidth(0.9)
            for i, (row, used) in enumerate(self.rows):
                base = self.height - (i + 1) * self.line_h + (self.line_h - BOX) / 2
                off = (self.width - used) / 2 if self.center else 0
                for it, x, w in row:
                    x += off
                    c.setStrokeColor(INK)
                    c.setFillColor(INK)
                    c.setFont("PF", self.size)
                    if it[0] == "check":
                        c.rect(x, base, BOX, BOX, stroke=1, fill=0)
                        c.drawString(x + BOX + 1.6 * mm, base + 1.0 * mm, it[1])
                    else:
                        _, pre, width, suf = it
                        if pre:
                            c.drawString(x, base + 1.0 * mm, pre)
                            x += stringWidth(pre, "PF", self.size) + 1.5 * mm
                        c.setStrokeColor(RULE)
                        c.line(x, base, x + width, base)
                        if suf:
                            c.drawString(x + width + 1.5 * mm, base + 1.0 * mm, suf)

    class Lines(Flowable):
        def __init__(self, n, line_h=9 * mm):
            super().__init__()
            self.n, self.line_h = n, line_h

        def wrap(self, avail_w, avail_h):
            self.width, self.height = avail_w, self.n * self.line_h
            return self.width, self.height

        def draw(self):
            self.canv.setStrokeColor(RULE)
            self.canv.setLineWidth(0.7)
            for i in range(self.n):
                y = self.height - (i + 1) * self.line_h + 1.5 * mm
                self.canv.line(0, y, self.width, y)

    def boxed(flowables, width):
        t = Table([[flowables]], colWidths=[width])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), TINT), ("BOX", (0, 0), (-1, -1), 0.6, RULE),
                               ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                               ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
        return t

    W = A4[0] - 30 * mm

    class NumberedCanvas(canvas.Canvas):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._pages = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._pages)
            for state in self._pages:
                self.__dict__.update(state)
                self.setFont("PF", 8)
                self.setFillColor(GREY)
                self.drawString(15 * mm, 9 * mm, C.TITLE)
                self.drawRightString(A4[0] - 15 * mm, 9 * mm, f"Sayfa {self._pageNumber} / {total}")
                super().showPage()
            super().save()

    story = [P(C.TITLE, "title"), P(C.SUBTITLE, "sub"), Spacer(1, 3.5 * mm),
             Inline([("blank", lbl + ":", w * mm, "") for lbl, w in C.HEADER_FIELDS], size=9.5, gap=5 * mm, line_h=7.5 * mm),
             Inline([("blank", C.INSTITUTION[0] + ":", 0, "")] + [("check", o) for o in C.INSTITUTION[1]], size=9.5,
                    gap=4 * mm, line_h=7.5 * mm),
             Spacer(1, 1.5 * mm), P(C.GREETING), Spacer(1, 1 * mm), P(C.INTRO.format(n=len(cases)), "intro"), Spacer(1, 1 * mm),
             P(C.PART1_TITLE, "h"), P(C.PART1_LEAD), Spacer(1, 1.5 * mm)]
    how = []
    key_style = TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 6),
                            ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)])
    for letter, head, text in C.INSTRUCTIONS:
        how += [P(f"**({letter}) {head}.** {text}"), Spacer(1, 1 * mm)]
        if letter == "a":                      # the six ranges, three to a row: number, per cent, natural frequency
            cells = [[P(f"**{code}**"), P(f"{pct} · *{freq}*", "small")] for code, pct, freq in C.RISK_BANDS]
            half = (len(cells) + 1) // 2
            bands = Table([cells[i] + cells[i + half] for i in range(half)],
                          colWidths=[8 * mm, (W - 16) / 2 - 8 * mm] * 2)
            bands.setStyle(key_style)
            how += [bands, Spacer(1, 1.5 * mm)]
    adv = Table([[P(f"**{k}**"), P(v)] for k, v in C.SYMPTOM_ADVICE.items()], colWidths=[8 * mm, W - 16 - 14 * mm])
    adv.setStyle(key_style)
    how += [adv, Spacer(1, 1.5 * mm), P(C.ASSUMPTION_NOTE)]
    story += [boxed(how, W), Spacer(1, 2 * mm)]
    ab = Table([[P(f"**{a}**", "small"), P(t, "small")] for a, t in C.ABBREVIATIONS], colWidths=[24 * mm, W - 24 * mm])
    ab.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                            ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
                            ("LINEBELOW", (0, 0), (-1, -2), 0.3, colors.HexColor("#d5d5d5"))]))
    story += [KeepTogether([P(C.ABBREVIATIONS_TITLE, "th"), Spacer(1, 1.5 * mm), ab]), PageBreak()]

    # ── the cases ──
    H = C.TABLE_HEAD
    widths = [12 * mm, 76 * mm, 34 * mm, 24 * mm, 34 * mm]
    head = [P(H["no"], "th"), P(H["case"], "th"), [P(H["a"], "th")] + [P(x, "thl") for x in H["a_legend"]],
            [P(H["b"], "th"), P(H["b_legend"], "thl")], [P(H["c"], "th")] + [P(x, "thl") for x in H["c_legend"]]]
    data = [head]
    for c in cases:
        data.append([P(c["id"], "no"), P(c["vignette"], "case"),
                     Inline([("check", str(code)) for code, _, _ in C.RISK_BANDS], gap=2.6 * mm, line_h=8.5 * mm,
                            center=True),
                     Inline([("check", "E"), ("check", "H")], gap=3.2 * mm, line_h=11 * mm, center=True),
                     Inline([("check", "0"), ("check", "1"), ("check", "2")], gap=2.6 * mm, line_h=11 * mm, center=True)])
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), TINT), ("LINEBELOW", (0, 0), (-1, 0), 0.9, INK),
        ("LINEBELOW", (0, 1), (-1, -1), 0.5, RULE), ("LINEAFTER", (0, 0), (-2, -1), 0.4, colors.HexColor("#c4c4c4")),
        ("BACKGROUND", (2, 1), (-1, -1), colors.HexColor("#fbfbfc")),
        ("BOX", (0, 0), (-1, -1), 0.9, INK),
        ("VALIGN", (0, 0), (-1, 0), "MIDDLE"), ("VALIGN", (0, 1), (1, -1), "TOP"), ("VALIGN", (2, 1), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 1), (-1, -1), 5), ("BOTTOMPADDING", (0, 1), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, 0), 4), ("BOTTOMPADDING", (0, 0), (-1, 0), 4),
    ]))
    story += [P(C.PART1_TITLE, "h"), t, Spacer(1, 4 * mm), KeepTogether([P(C.CASE_NOTES, "small"), Lines(3)]), PageBreak()]

    # ── part 2 ──
    story += [boxed([P(f"**{C.PART2_LEAD}**")], W), Spacer(1, 3 * mm), P(C.PART2_TITLE, "h"), Spacer(1, 2 * mm)]
    for n, (title, text, (kind, spec)) in enumerate(C.QUESTIONS, 1):
        block = [P(f"**{n}. {title}.** {text}" if text else f"**{n}. {title}**"), Spacer(1, 1.2 * mm)]
        if kind == "fields":
            block.append(Inline([("blank", lbl, 18 * mm, suf) for lbl, suf in spec], gap=12 * mm))
        elif kind == "options":
            items = []
            for o in spec:
                items.append(("check", o))
                if o.endswith(":"):
                    items.append(("blank", "", 30 * mm, ""))
            block.append(Inline(items))
        else:
            block.append(Lines(spec))
        story += [KeepTogether(block), Spacer(1, 4.5 * mm)]
    story += [Spacer(1, 2 * mm),
              KeepTogether([Inline([("blank", C.CONSENT, 0, "")] + [("check", o) for o in C.CONSENT_OPTIONS], gap=5 * mm),
                            Inline([("blank", C.NAME_FIELD + ":", 70 * mm, "")]),
                            Spacer(1, 3 * mm), P(f"*{C.THANKS}*")])]

    doc = SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm,
                            bottomMargin=17 * mm, title=C.TITLE, author="Praevidio AI", invariant=1)
    doc.build(story, canvasmaker=NumberedCanvas)
    return ""
