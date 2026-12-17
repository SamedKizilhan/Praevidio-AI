# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Text of the expert form, in Turkish, as data. All three renderings of the form are built from it:
the Markdown file (run_expert_validation.py), the printable PDF (form_pdf.py) and the Google Form
(make_google_form.py), so the wording an expert sees is the same whichever way the form reaches them.

Markup: **bold** and *italic* only. Abbreviations are spelled out at first use, because the reader
should not have to know the project's vocabulary.
"""

TITLE = "Praevidio AI — Uzman Değerlendirme Formu"
SUBTITLE = "Boğaziçi Üniversitesi, Bilgisayar Mühendisliği Bölümü · Bitirme projesi (CMPE 492)"

# Filled in at the top of the printed form: (label, width of the blank in mm) or (label, [options])
HEADER_FIELDS = [("Tarih", 26), ("Uzmanlık alanı", 40), ("Uzmanlıkta kaçıncı yılınız", 12)]
INSTITUTION = ("Kurum", ["Üniversite hastanesi", "Eğitim ve araştırma hastanesi", "Devlet hastanesi", "Özel"])

GREETING = "Değerli Hocam,"
# Reworded on 15 December 2026: the first sentence used to open with "sesli bir görüşmeyle …", and a reader asked
# whether they were expected to take part in a voice interview. The text now says what the app does, then what
# the reader is asked to do, and mentions the acknowledgement. The cases and the questions are unchanged.
INTRO = ("Praevidio AI, kullanıcısına yaşını, sigara öyküsünü, risk etkenlerini ve belirtilerini sorup akciğer kanseri "
         "açısından ona uygun adımı öneren bir **risk farkındalığı** uygulamasıdır; tanı aracı değildir. **Sizden "
         "uygulamayı kullanmanız istenmiyor; yalnızca bu formdaki {n} kısa, kurgusal vakayı okuyup her biri için üç "
         "soruyu işaretlemeniz yeterli.** Amaç, uygulamanın önerilerinin klinik yargıyla ne kadar örtüştüğünü ölçmek; "
         "uygulamanın sonuçlarını formda görmeyeceksiniz. Doğru ya da yanlış cevap yoktur, klinik kanaatiniz "
         "yeterlidir. Yaklaşık süre: 30–35 dakika. Adınızın projenin teşekkür bölümünde yer almasını isterseniz formun "
         "sonunda \"Evet\"i seçip adınızı yazmanız yeterlidir.")

PART1_TITLE = "Bölüm 1 — Vakalar"
PART1_LEAD = "Her vaka için lütfen üç şey belirtin:"
SYMPTOM_ADVICE = {0: "Bir şey gerekmez (ya da şikâyet yok)",
                  1: "Belirtiler sürerse ya da artarsa aile hekimine başvuru (acil değil)",
                  2: "Kısa sürede hekim değerlendirmesi (göğüs röntgeni / sevk)"}
# (a) is answered with a range, not a number (amended 7 December 2026, before any answer existed): physicians are
# reluctant to commit to a percentage, and the ranking of the cases is what the analysis uses. The edges contain
# the model's two band limits (1.5 % and 5 %). (code, range, the same range as a natural frequency)
RISK_BANDS = [
    (1, "%0,5'ten az", "1.000 kişide 5'ten az"),
    (2, "%0,5 – %1,5", "1.000 kişide 5–15"),
    (3, "%1,5 – %3", "1.000 kişide 15–30"),
    (4, "%3 – %5", "1.000 kişide 30–50"),
    (5, "%5 – %10", "1.000 kişide 50–100"),
    (6, "%10'dan fazla", "1.000 kişide 100'den fazla"),
]
RISK_BAND_EDGES = [0.5, 1.5, 3.0, 5.0, 10.0]      # per cent; a value on an edge belongs to the upper range


def risk_band(percent: float) -> int:
    """The range (1–6) a risk in per cent falls into."""
    return 1 + sum(percent >= e for e in RISK_BAND_EDGES)


def band_label(code: int) -> str:
    """"%0,5 – %1,5 (1.000 kişide 5–15)" — the wording of one answer option."""
    _, pct, freq = RISK_BANDS[code - 1]
    return f"{pct} ({freq})"


# (letter, heading, text)
INSTRUCTIONS = [
    ("a", "Tahmini 6 yıllık risk",
     "Bu kişinin önümüzdeki **6 yıl içinde akciğer kanseri tanısı alma** olasılığı sizce hangi aralıkta? **Kesin bir "
     "sayı beklenmiyor;** klinik sezginize en yakın aralığı işaretlemeniz yeterli. Bizim için önemli olan, vakaları "
     "birbirine göre nasıl sıraladığınızdır. *Fikir vermesi için: NLST (National Lung Screening Trial; ABD'de yaklaşık "
     "53 bin yüksek riskli kişiyle yapılan akciğer kanseri tarama çalışması) verisinde, 55–74 yaşında ve en az 30 "
     "paket-yıl (günde içilen paket sayısı × içilen yıl) sigara içmiş kişilerin yaklaşık %4'ü (1.000 kişide 40) "
     "6 yıl içinde tanı aldı.*"),
    ("b", "Tarama",
     "Bu kişiye **tarama amacıyla** düşük doz BT (bilgisayarlı tomografi) önerir misiniz? **E** (evet) ya da **H** "
     "(hayır) kutusunu işaretleyin. Bu soru yalnız taramayı sorar; belirtiler nedeniyle isteyeceğiniz tetkikler "
     "(c)'ye girer."),
    ("c", "Belirtiler için öneriniz",
     "Bu kişinin şikâyetleri için ne önerirsiniz? **0**, **1** ya da **2** kutusunu işaretleyin:"),
]
ASSUMPTION_NOTE = ("Vaka metninde belirtilmeyen bilgileri (ör. KOAH tanısı, meslek, aile öyküsü) **yok ya da bilinmiyor** "
                   "kabul edebilirsiniz.")

ABBREVIATIONS_TITLE = "Formda geçen kısaltmalar"
ABBREVIATIONS = [
    ("BT", "Bilgisayarlı tomografi. Düşük doz BT, akciğer kanseri taramasında kullanılan düşük radyasyonlu çekimdir."),
    ("Paket-yıl", "Günde içilen paket sayısı × içilen yıl. Günde 1 paket, 30 yıl = 30 paket-yıl."),
    ("NLST", "National Lung Screening Trial. ABD'de 55–74 yaşında, en az 30 paket-yıl içmiş yaklaşık 53 bin kişide "
             "düşük doz BT taramasını sınayan çalışma."),
    ("NICE NG12", "National Institute for Health and Care Excellence (İngiltere Ulusal Sağlık ve Bakım Mükemmeliyeti "
                  "Enstitüsü) tarafından yayımlanan \"Şüpheli kanser: tanıma ve sevk\" kılavuzu."),
    ("PLCOm2012", "PLCO (Prostate, Lung, Colorectal and Ovarian) tarama çalışmasının verisinden geliştirilen, sigara "
                  "içmiş kişilerde 6 yıllık akciğer kanseri riskini hesaplayan ve tarama için kişi seçiminde kullanılan "
                  "model (Tammemägi ve ark., 2013)."),
]

TABLE_HEAD = {"no": "No", "case": "Vaka", "a": "(a) 6 yıllık risk",
              "a_legend": [f"{code}: {pct}" for code, pct, _ in RISK_BANDS],
              "b": "(b) Tarama amaçlı düşük doz BT",
              "b_legend": "E: evet · H: hayır", "c": "(c) Belirtiler için öneri",
              "c_legend": ["0: gerekmez", "1: sürerse aile hekimi", "2: kısa sürede hekim"]}
CASE_NOTES = "Vakalarla ilgili eklemek istediğiniz notlar (isteğe bağlı; vaka numarasını belirtiniz):"

PART2_TITLE = "Bölüm 2 — Model varsayımları hakkında görüşünüz"
PART2_LEAD = "Lütfen bu bölümü Bölüm 1'i tamamladıktan sonra doldurun."
# answer: ("fields", [(label, suffix), ...]) | ("options", [text, ...]; an option ending in ":" gets a blank) | ("lines", n)
QUESTIONS = [
    ("Belirti verme oranı",
     "Önümüzdeki 6 yıl içinde akciğer kanseri tanısı alacak 100 kişiden kaçının *bugün* (tanıdan aylar ya da yıllar "
     "önce) en az bir belirti (öksürük, nefes darlığı, kilo kaybı vb.) göstermesini beklersiniz?",
     ("fields", [("", "/ 100")])),
    ("KOAH sıklığı",
     "Sizin hasta profilinizde sigara içenlerin yaklaşık yüzde kaçında KOAH ya da kronik bronşit tanısı vardır?",
     ("fields", [("Hâlen içenlerde: %", ""), ("Bırakmış olanlarda: %", "")])),
    ("Taban risk",
     "*62 yaşında, 30 yıldır günde 1 paket içen, belirtisi olmayan bir erkek* için 6 yıllık risk tahmininiz hangisine "
     "yakın?",
     ("options", ["yaklaşık %1,5–2", "yaklaşık %3", "yaklaşık %5", "Diğer:"])),
    ("Kısa sürede değerlendirme kuralı",
     "İngiltere'nin NICE NG12 kılavuzu (NICE: National Institute for Health and Care Excellence; NG12: şüpheli "
     "kanserde tanıma ve sevk kılavuzu), 40 yaş üstü, sigara öyküsü olan ve açıklanamayan **tek bir** belirtisi (ör. "
     "hafif öksürük) bulunan kişiye iki hafta içinde göğüs röntgeni önerir. Türkiye pratiği için bu kural sizce:",
     ("options", ["Uygun", "Aşırı temkinli", "Yetersiz"])),
    ("Belirtiler için sevk eşiği",
     "Bir hastanın bugünkü belirtilerinin akciğer kanserine bağlı olma olasılığı en az yüzde kaç olduğunda onu "
     "beklemeden değerlendirirsiniz (göğüs röntgeni ya da sevk)? NICE bu eşiği %3 alır; uygulama da şu an %3 "
     "kullanıyor.",
     ("options", ["%1", "%2", "%3", "%5", "Diğer:"])),
    ("Tarama eşiği",
     "Belirtisi olmayan bir kişide 6 yıllık akciğer kanseri riski en az yüzde kaç olduğunda düşük doz BT taraması "
     "önerirsiniz? Uygulama şu an %1,5 kullanıyor; bu, PLCOm2012 modelinin (PLCO tarama çalışması verisinden "
     "geliştirilen 6 yıllık akciğer kanseri risk modeli) tarama eşiğidir.",
     ("options", ["%1", "%1,5", "%2", "%3", "Yüzdeye değil ölçütlere (yaş, paket-yıl) bakarım", "Diğer:"])),
    ("Eksik sorular",
     "Uygulama şu belirti ve risk etkenlerini soruyor: öksürük, nefes darlığı, göğüs ağrısı, hırıltı, halsizlik, kan "
     "tükürme, kilo kaybı; sigara, aile öyküsü, mesleki maruziyet, KOAH, yaşanan il. Eklenmesini önerdiğiniz bir şey "
     "var mı? (ör. ses kısıklığı, iştahsızlık, geçirilmiş tüberküloz, biyokütle ya da tandır dumanı)",
     ("lines", 2)),
    ("Genel yorumunuz (isteğe bağlı)", "", ("lines", 3)),
]

# ── Google Form only: question titles (they become the column names of the exported answers) ──
GF_ABOUT_TITLE = "Hakkınızda"
# Help text under a question of the "about you" block. It is not part of the title, so the column names of the
# exported answers stay the same. (13 December 2026: a resident answered "2" to the years question, which reads
# the same as a specialist in the second year after qualifying.)
GF_ABOUT_HELP = {"Uzmanlıkta kaçıncı yılınız": "Uzmanlık eğitiminiz sürüyorsa lütfen belirtin (ör. \"asistan, 2. yıl\")."}
GF_CASE_PAGE = "Vaka {k} / {n}"
GF_Q_RISK = "{id} (a) Önümüzdeki 6 yılda akciğer kanseri tanısı alma olasılığı"
GF_Q_SCREENING = "{id} (b) Tarama amacıyla düşük doz BT önerir misiniz?"
GF_Q_SYMPTOMS = "{id} (c) Bu kişinin şikâyetleri için öneriniz"
GF_Q_NOTE = "{id} Bu vakayla ilgili notunuz (isteğe bağlı)"
GF_SCREENING_OPTIONS = ["Evet", "Hayır"]
GF_PERCENT_HINT = "Yüzde olarak yazınız (yaklaşık bir değer yeterli)."
GF_PER_100_HINT = "100 kişide kaç kişi? Yaklaşık bir sayı yeterli."

CONSENT = "Adımın projenin teşekkür bölümünde yer almasına izin veriyorum:"
CONSENT_OPTIONS = ["Evet", "Hayır"]
NAME_FIELD = "Ad Soyad (isteğe bağlı)"
THANKS = "Değerli katkınız için teşekkür ederiz."
