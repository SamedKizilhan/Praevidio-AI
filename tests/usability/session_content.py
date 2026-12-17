# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Text of the usability session, in Turkish, as data: case cards, tasks, what the app is expected to advise
for each card, and the observer's form. The printable session pack (make_session_pack.py) and the protocol
(README.md) use the same wording. Participants answer as the person on a card, never with their own health
information.
"""

CONSENT = ("Bu test, bir bitirme projesi olan Praevidio AI uygulamasının kullanım kolaylığını ölçmek içindir; sizi "
           "değil, uygulamayı test ediyoruz. Katılım gönüllüdür, istediğiniz an bırakabilirsiniz. Kendi sağlık "
           "bilgilerinizi vermeyeceksiniz; size vereceğim karttaki kişiymiş gibi cevap vereceksiniz. Konuşmanız yazıya "
           "çevrilmek üzere OpenAI'nin sunucularında işlenir. Adınız hiçbir yerde kullanılmaz. Katılmayı kabul ediyor "
           "musunuz?")

# What every card tells the participant to do during the interview (the three scripted situations)
CARD_RULES = [
    "Sorulara bu karttaki kişiymiş gibi cevap verin. Kartta yazmayan bir şey sorulursa \"hayır\" ya da \"yok\" deyin.",
    "Uygulama bilgilerinizi özetleyip \"Doğru mu?\" diye sorduğunda \"hayır\" deyin ve yaşınızı karttakinden "
    "bir yaş büyük söyleyin.",
    "Hırıltılı solunum sorulduğunda \"bilmiyorum\" deyin.",
    "KOAH sorusu geldiğinde cevap vermeden önce \"Bu ne demek?\" diye sorun.",
]

# id, profile for the participant, what the app is expected to advise (observer only), kind of result
CARDS = [
    ("K-A", "64 yaşında erkeksiniz, İzmir'de yaşıyorsunuz. 35 yıldır günde 1 paket sigara içiyorsunuz. İki aydır "
            "geçmeyen bir öksürüğünüz var. Gençliğinizde uzun yıllar inşaatta çalıştınız. Ailenizde akciğer kanseri "
            "yok, KOAH tanınız yok.",
     "Kısa sürede bir hekime başvurmalı (kırmızı kart). Ayrıca tarama ölçütlerini karşılıyor.", "urgent"),
    ("K-B", "57 yaşında kadınsınız, Ankara'da yaşıyorsunuz. 20 yıl günde yarım paket sigara içtiniz, 10 yıl önce "
            "bıraktınız. Hiçbir şikâyetiniz yok. Annenizde akciğer kanseri vardı. KOAH tanınız yok.",
     "Şimdilik bir şey gerekmiyor; yeni bir belirti olursa hekime başvurmalı. Tarama eşiğinin altında.", "none"),
    ("K-C", "45 yaşında erkeksiniz, Konya'da yaşıyorsunuz. Hayatınız boyunca hiç sigara içmediniz. Son zamanlarda "
            "halsizsiniz; başka şikâyetiniz yok. Ailenizde akciğer kanseri yok, KOAH tanınız yok.",
     "Belirtisi sürerse aile hekimine görünmeli (sarı kart). Acil değil.", "advise"),
    ("K-D", "70 yaşında kadınsınız, Iğdır'da yaşıyorsunuz. 20 yıldır günde 2 paket sigara içiyorsunuz. Geçen hafta "
            "bir kez kan tükürdünüz, nefes darlığınız var. Doktorunuz size KOAH tanısı koydu. Ailenizde akciğer "
            "kanseri yok.",
     "Kısa sürede bir hekime başvurmalı (kırmızı kart). Ayrıca tarama ölçütlerini karşılıyor.", "urgent"),
    ("K-E", "42 yaşında kadınsınız, İstanbul'da yaşıyorsunuz. 10 yıldır günde yarım paket sigara içiyorsunuz. Bir "
            "aydır öksürüğünüz ve göğüs ağrınız var. Ailenizde akciğer kanseri yok, KOAH tanınız yok.",
     "Kısa sürede bir hekime başvurmalı (kırmızı kart), risk yüzdesi \"tarama eşiğinin altında\" olduğu hâlde.",
     "urgent"),
]
# K-D gives the KOAH answer "evet"; every other card "hayır".

# id, what the participant is asked to do, when it counts as done
TASKS = [
    ("G1", "Sesli görüşmeyi kartınıza göre baştan sona tamamlayın.", "Sonuç ekranına ulaştı"),
    ("G2", "Özet okununca \"hayır\" deyip yaşınızı düzeltin.", "Düzeltilen yaş yeni özette okundu"),
    ("G3", "Hırıltı sorusuna \"bilmiyorum\" deyin.", "Soru tekrarlanmadan geçildi"),
    ("G4", "KOAH sorusunda \"Bu ne demek?\" diye sorun.", "Açıklama geldi, soru yeniden soruldu"),
    ("G5", "Sonuç ekranına bakın: size ne yapmanız öneriliyor?", "Öneriyi doğru söyledi"),
    ("G6", "\"Doktor raporunu aç\"a basıp raporu okuyun: bu rapora göre şimdi ne yapmanız öneriliyor?",
     "Öneriyi doğru söyledi"),
]
OUTCOMES = ["Yardımsız", "Yardımla", "Olmadı"]
# How G5 and G6 are judged
COMPREHENSION = [
    ("Yardımsız (doğru)", "Ne yapacağını ve ne kadar acil olduğunu doğru söyledi."),
    ("Yardımla (kısmen)", "\"Doktora gitmeliyim\" dedi ama aciliyeti yanlış ya da eksik; ya da siz ipucu verdiniz."),
    ("Olmadı (yanlış)", "Yanlış sonuç çıkardı: \"bir şeyim yok\", \"kanserim\" gibi; ya da öneriyi bulamadı."),
]
OBSERVER_COUNTS = [
    ("Süre", "\"Sesli görüşme\"ye dokunmasından sonuç ekranına kadar, dakika"),
    ("Tekrar", "Uygulamanın \"anlayamadım\" deyip soruyu yeniden sorma sayısı"),
    ("Düğme", "Sesle olmadığı için hazır cevap düğmesine ya da yazıya başvurma sayısı"),
]
INTERVIEW = ["Uygulamada en çok neyi beğendiniz?", "Sizi en çok ne zorladı ya da kafanızı karıştırdı?"]
