# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Printable pack for the usability sessions (A4, Turkish): the observer's checklist, the five case cards
to cut out, the observation form and the questionnaire. One copy of the checklist and the cards serves all
sessions; print the observation form and the questionnaire once per participant.

Text from session_content.py and the SUS-TR items of sus_tr_questionnaire.md. Needs reportlab.
Run: python tests/usability/make_session_pack.py   ->  tests/usability/usability_session_pack.pdf
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import session_content as S

OUT = HERE / "usability_session_pack.pdf"
FONT_CANDIDATES = [  # (regular, bold, italic)
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf"),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
     "/System/Library/Fonts/Supplemental/Arial Italic.ttf"),
    ("/Library/Fonts/Arial.ttf", "/Library/Fonts/Arial Bold.ttf", "/Library/Fonts/Arial Italic.ttf"),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/ariali.ttf"),
]
CHECKLIST = [
    ("Hazırlık", [
        "Uygulamayı açın ve kendiniz bir kez baştan sona deneyin; ses geliyor ve mikrofon çalışıyor olmalı.",
        "Sessiz bir oda seçin. Telefonun sesini açın, ekran parlaklığını yükseltin.",
        "Bu paketten her katılımcı için bir gözlem formu ve bir anket yazdırın; kartları kesin.",
        "Saatinizde ya da başka bir telefonda kronometreyi hazır tutun.",
    ]),
    ("Oturum (yaklaşık 20 dakika)", [
        "Bilgilendirme metnini okuyun, \"evet\" cevabını alın. Katılımcıya bir kod verin (K1, K2, …).",
        "Bir vaka kartı verin; okuması için bir dakika bekleyin. Karttaki dört kuralı birlikte okuyun.",
        "Uygulamanın karşılama ekranını açıp telefonu verin: \"Sesli görüşmeye dokunup kartınızdaki kişi olarak "
        "soruları cevaplayın. Ben yardım etmeyeceğim, yalnız not alacağım.\"",
        "Kronometreyi \"Sesli görüşme\"ye dokunduğu anda başlatın, sonuç ekranı gelince durdurun.",
        "Görüşme sırasında konuşmayın. Takılırsa önce 10 saniye bekleyin; ilerleyemiyorsa tek cümlelik bir ipucu "
        "verin ve o görevi \"Yardımla\" işaretleyin.",
        "Sonuç ekranı gelince sorun: \"Size ne yapmanız öneriliyor?\" Cevabı kelimesi kelimesine yazın.",
        "\"Doktor raporunu aç\"a basmasını isteyin; okuyunca sorun: \"Bu rapora göre şimdi ne yapmanız "
        "öneriliyor?\" Cevabı kelimesi kelimesine yazın.",
        "Anketi verin; doldururken yorum yapmayın. Sonra iki açık soruyu sorup cevapları yazın.",
    ]),
    ("Oturumdan sonra", [
        "Gözlem formundaki boş alanları hemen doldurun; sonra hatırlamak zor olur.",
        "Uygulamada \"Yeni değerlendirme\"ye basın; sıradaki katılımcı temiz bir ekranla başlasın.",
        "Akşam formları sus_answers.csv dosyasına girin (her katılımcı bir satır).",
    ]),
]


def sus_items():
    """The ten SUS-TR statements and the four extra ones, read from the questionnaire file."""
    rows = re.findall(r"^\| (\d+|E\d) \| (.+?) \| ☐", (HERE / "sus_tr_questionnaire.md").read_text(encoding="utf-8"), re.M)
    return [(k, t) for k, t in rows if k.isdigit()], [(k, t) for k, t in rows if not k.isdigit()]


def build(out_path: Path = OUT) -> str:
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.pdfmetrics import registerFontFamily
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError:
        return "reportlab is not installed (pip install reportlab)"
    fonts = next((f for f in FONT_CANDIDATES if all(Path(p).exists() for p in f)), None)
    if fonts is None:
        return "no Unicode font found (DejaVu Sans or Arial)"
    for name, path in zip(("PF", "PF-B", "PF-I"), fonts):
        pdfmetrics.registerFont(TTFont(name, path))
    registerFontFamily("PF", normal="PF", bold="PF-B", italic="PF-I", boldItalic="PF-B")

    INK, GREY, RULE, TINT = colors.HexColor("#1a1a1a"), colors.HexColor("#555555"), colors.HexColor("#8a8a8a"), \
        colors.HexColor("#f1f3f5")
    st = lambda name, **kw: ParagraphStyle(name, **{"fontName": "PF", "textColor": INK, **kw})
    ST = {"title": st("title", fontSize=16, leading=20, fontName="PF-B", spaceAfter=2),
          "sub": st("sub", fontSize=9, leading=12, textColor=GREY, spaceAfter=6),
          "h": st("h", fontSize=12, leading=15, fontName="PF-B", spaceBefore=8, spaceAfter=4),
          "body": st("body", fontSize=10, leading=14), "small": st("small", fontSize=8.5, leading=11.5),
          "card": st("card", fontSize=12, leading=17), "rule": st("rule", fontSize=10, leading=13.5), "cardh": st("cardh", fontSize=14, leading=18, fontName="PF-B"),
          "th": st("th", fontSize=8.5, leading=10.5, fontName="PF-B")}
    esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    P = lambda text, style="body": Paragraph(re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc(text)), ST[style])
    W = A4[0] - 30 * mm
    grid = lambda extra=(): TableStyle([("GRID", (0, 0), (-1, -1), 0.6, RULE), ("BACKGROUND", (0, 0), (-1, 0), TINT),
                                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 4),
                                        ("RIGHTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 4),
                                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5), *extra])
    blank = lambda label, w=45: f"{label}: " + "_" * w
    head = lambda text: [P("Praevidio AI — Kullanılabilirlik testi", "sub"), P(text, "title")]

    # 1) the observer's checklist
    story = head("Uygulayıcı için adım adım")
    for title, steps in CHECKLIST:
        story.append(P(title, "h"))
        t = Table([[P(f"**{i}**"), P(s)] for i, s in enumerate(steps, 1)], colWidths=[8 * mm, W - 8 * mm])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 2),
                               ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        story.append(t)
    story += [P("Bilgilendirme metni (okunur)", "h"), P(S.CONSENT), PageBreak()]

    # 2) the cards
    story += head("Vaka kartları (kesip katılımcıya verin)")
    for cid, profile, _, _ in S.CARDS:
        rules = [P(f"• {r}", "rule") for r in S.CARD_RULES]
        card = Table([[[P(f"Kart {cid}", "cardh"), Spacer(1, 2 * mm), P(profile, "card"), Spacer(1, 2.5 * mm)] + rules]],
                     colWidths=[W])
        card.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1.2, INK), ("LEFTPADDING", (0, 0), (-1, -1), 10),
                                  ("RIGHTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 8),
                                  ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]))
        story += [KeepTogether([card]), Spacer(1, 5 * mm)]
    story.append(PageBreak())

    # 3) the observation form
    story += head("Gözlem formu (her katılımcı için bir sayfa; katılımcı görmez)")
    story += [P("   ".join([blank("Katılımcı kodu", 8), blank("Tarih", 10), blank("Kart", 6), blank("Cihaz (telefon / bilgisayar)", 12)])),
              Spacer(1, 3 * mm)]
    rows = [[P("Görev", "th"), P("Tamamlandı sayılır", "th")] + [P(o, "th") for o in S.OUTCOMES] + [P("Not", "th")]]
    rows += [[P(f"**{g}** {task}", "small"), P(done, "small"), "", "", "", ""] for g, task, done in S.TASKS]
    t = Table(rows, colWidths=[58 * mm, 34 * mm, 20 * mm, 19 * mm, 15 * mm, W - 146 * mm], repeatRows=1)
    t.setStyle(grid())
    story += [t, Spacer(1, 3 * mm)]
    t = Table([[P(f"**{k}**", "small"), P(d, "small"), ""] for k, d in S.OBSERVER_COUNTS], colWidths=[18 * mm, 122 * mm, W - 140 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, RULE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    story += [t, Spacer(1, 3 * mm), P("**G5 — \"Size ne yapmanız öneriliyor?\"** (cevabı aynen yazın)"), Spacer(1, 9 * mm),
              P("_" * 96), Spacer(1, 3 * mm),
              P("**G6 — \"Bu rapora göre şimdi ne yapmanız öneriliyor?\"** (cevabı aynen yazın)"), Spacer(1, 9 * mm),
              P("_" * 96), Spacer(1, 3 * mm), P("G5 ve G6 nasıl işaretlenir", "h")]
    t = Table([[P(f"**{k}**", "small"), P(d, "small")] for k, d in S.COMPREHENSION], colWidths=[36 * mm, W - 36 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
    story += [t, P("Uygulamanın karta göre vermesi beklenen öneri", "h")]
    t = Table([[P(f"**{cid}**", "small"), P(expected, "small")] for cid, _, expected, _ in S.CARDS], colWidths=[14 * mm, W - 14 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c4c4c4")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    story += [t, PageBreak()]

    # 4) the questionnaire
    sus, extra = sus_items()
    story += head("Anket (katılımcı doldurur)")
    story += [P("   ".join([blank("Katılımcı kodu", 8), "Yaş grubu:  [  ] 18–34   [  ] 35–49   [  ] 50–64   [  ] 65+"])),
              Spacer(1, 2 * mm),
              P("Akıllı telefonu ne sıklıkla kullanıyorsunuz?  [  ] Her gün, uzun süre   [  ] Her gün, kısa süre   "
                "[  ] Haftada birkaç kez   [  ] Nadiren"), Spacer(1, 3 * mm),
              P("Aşağıdaki ifadelerde **\"sistem\"**, az önce kullandığınız uygulamadır. Her ifade için size en uygun "
                "kutuya çarpı koyun. **1 = Hiç katılmıyorum · 5 = Tamamen katılıyorum.** Çok düşünmeden, ilk izleniminize "
                "göre cevaplayın."), Spacer(1, 2 * mm)]
    likert = lambda items: [[P("#", "th"), P("İfade", "th")] + [P(str(i), "th") for i in range(1, 6)]] + \
                           [[P(k, "small"), P(t, "body"), "", "", "", "", ""] for k, t in items]
    for items in (sus, extra):
        t = Table(likert(items), colWidths=[9 * mm, W - 59 * mm] + [10 * mm] * 5, repeatRows=1)
        t.setStyle(grid((("ALIGN", (2, 0), (-1, 0), "CENTER"),)))
        story += [t, Spacer(1, 4 * mm)]
    story.append(P("Açık sorular (uygulayıcı sorar ve cevabı yazar)", "h"))
    for q in S.INTERVIEW:
        story += [P(f"**{q}**"), Spacer(1, 8 * mm), P("_" * 96), Spacer(1, 2 * mm)]
    doc = SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=13 * mm,
                            bottomMargin=13 * mm, title="Praevidio AI — Kullanılabilirlik testi", author="Praevidio AI",
                            invariant=1)
    doc.build(story)
    return ""


if __name__ == "__main__":
    why = build()
    print(f"{OUT.name}: " + (f"not written, {why}" if why else "written"))
