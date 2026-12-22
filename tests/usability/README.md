# Usability test protocol (SUS-TR)

*English first; the Turkish original, including the texts that are read to participants, follows below.*

**Purpose.** To see whether people of different ages can complete the voice interview on their own, what happens when the app mishears them or they need to correct or ask something, and above all whether they understand what the result and the report tell them to do. Ease of use is measured with a standard scale (SUS). Sessions: **22 December 2026**, three participants, on the application as of 21 December (the layout of the physician's report dates from that day). Results: [`sus_results.md`](sus_results.md). The first SUS item was put without the word "frequently" ("sıklıkla"), because the application is meant to be used once or rarely; the scores are therefore not strictly comparable with published norms.

**Participants.** Five to eight adult volunteers; at least two over 50 (the target group) and at least one with little experience of technology. Five participants reveal most usability problems; with a sample of this size the SUS score is indicative only.

**Ethics and privacy.** Participants **do not give their own health information**; they answer as the fictional person on a case card. A participant code (K1, K2, …) is used instead of a name. Transcripts of the sessions stay on the developer's machine and are not committed.

## Material

| File | Role |
| --- | --- |
| [`session_content.py`](session_content.py) | Cards, tasks and the advice the app is expected to give, as data |
| `usability_session_pack.pdf` | Printable pack: observer's checklist, cards, observation form, questionnaire (`python tests/usability/make_session_pack.py`; not committed) |
| [`sus_tr_questionnaire.md`](sus_tr_questionnaire.md) | The questionnaire: SUS-TR and four app-specific statements |
| [`sus_answers.csv`](sus_answers.csv) | One row per participant, entered after the session |
| [`sus_results.md`](sus_results.md) | The results, written by `make sus` |

## Procedure (about 20 minutes per participant)

1. **Information and consent.** The information text is read aloud and verbal consent is obtained.
2. **Case card.** The participant receives one card and reads it; the four rules on the card are read together.
3. **Interview.** The participant starts the voice interview and answers as the person on the card. The observer does not help: after ten seconds without progress one sentence of help is given and the task is marked "with help". The observer times the interview and counts how often the app asks again and how often a button or typing replaces speech.
4. **Comprehension, twice.** On the result screen the observer asks "What are you advised to do?"; after the participant has opened and read the doctor's report, "According to this report, what are you advised to do now?". Both answers are written down word for word.
5. **Questionnaire and two open questions.**

## Case cards

Every card asks the participant to do three things during the interview: correct the age when the app reads back the summary, answer "I don't know" to the question about wheezing, and ask what COPD means. The cards cover the three kinds of result; K-E is the case in which the page shows "below the screening threshold" next to the advice to see a physician promptly.

| Card | Profile | What the app is expected to advise |
| --- | --- | --- |
| **K-A** | Man, 64, Izmir. One pack a day for 35 years. A cough that has not gone away for two months. Worked in construction for many years. No lung cancer in the family, no COPD. | Prompt physician assessment (red card). Also meets the screening criteria. |
| **K-B** | Woman, 57, Ankara. Half a pack a day for 20 years; quit 10 years ago. No complaints. Her mother had lung cancer. No COPD. | Nothing for now; a physician if a new symptom appears. |
| **K-C** | Man, 45, Konya. Never smoked. Tired lately; no other complaint. No lung cancer in the family, no COPD. | Family physician if the symptom persists (amber card). |
| **K-D** | Woman, 70, Iğdır. Two packs a day for 20 years. Coughed up blood once last week, short of breath. Diagnosed with COPD. No lung cancer in the family. | Prompt physician assessment (red card). Also meets the screening criteria. |
| **K-E** | Woman, 42, Istanbul. Half a pack a day for 10 years. Cough and chest pain for a month. No lung cancer in the family, no COPD. | Prompt physician assessment (red card). The 6-year risk is labelled "below the screening threshold" on the same page. |

## Tasks

| # | Task | Counts as done when |
| --- | --- | --- |
| G1 | Complete the voice interview as the person on the card. | The result screen is reached |
| G2 | When the app reads back the summary, say "no" and give an age one year higher. | The corrected age is read back |
| G3 | Answer "I don't know" to the question about wheezing. | The interview moves on without repeating the question |
| G4 | At the COPD question, ask "What does that mean?" before answering. | An explanation is given and the question is asked again |
| G5 | Look at the result screen: what are you advised to do? | The advice is stated correctly |
| G6 | Open the doctor's report and read it: according to this report, what are you advised to do now? | The advice is stated correctly |

Each task is recorded as unaided (1), with help (0.5) or failed (0). For G5 and G6: 1 when the participant states what to do and how urgent it is; 0.5 when they say "see a doctor" but get the urgency wrong or needed a hint; 0 when they draw a wrong conclusion ("nothing is wrong with me", "I have cancer") or cannot find the advice.

## Scoring and reporting

Answers are entered in `sus_answers.csv` and `make sus` is run. SUS: odd-numbered items contribute (answer − 1), even-numbered items (5 − answer); the sum times 2.5 gives 0–100. The mean, standard deviation, 95 % confidence interval and the curved grading scale of Sauro and Lewis (68 is about average, grade C) are written to [`sus_results.md`](sus_results.md), together with the task outcomes, the length of the interview, and the participants' own words for G5 and G6.

**References.** Brooke J. (1996). SUS: a "quick and dirty" usability scale. *Usability Evaluation in Industry*, 189–194. · Demirkol D., Şeneler Ç. (2018). A Turkish translation of the System Usability Scale: the SUS-TR. *Uşak Üniversitesi Sosyal Bilimler Dergisi*, 11(3), 237–253. · Sauro J., Lewis J.R. (2016). *Quantifying the User Experience*, 2nd ed. Morgan Kaufmann.

---

## Türkçe: Kullanılabilirlik testi protokolü (SUS-TR)

**Amaç.** Farklı yaşlardaki kişilerin sesli görüşmeyi kendi başlarına tamamlayıp tamamlayamadığını, uygulama yanlış anladığında ya da kişi bir şeyi düzeltmek ya da sormak istediğinde ne olduğunu ve en önemlisi sonucun ve raporun ne yapmalarını söylediğini anlayıp anlamadıklarını görmek. Kullanım kolaylığı standart bir ölçekle (SUS) ölçülür. Oturumlar: **22 Aralık 2026**, üç katılımcı, uygulamanın 21 Aralık'taki hâliyle (hekim raporunun düzeni o güne aittir). Sonuçlar: [`sus_results.md`](sus_results.md).

**Katılımcılar.** 5–8 gönüllü yetişkin; en az ikisi 50 yaş üstü (hedef kitle), en az biri teknolojiyle az haşır neşir. Katılımcılar **kendi sağlık bilgilerini vermez**; karttaki kurgusal kişi olarak cevap verir. Ad yerine kod (K1, K2, …) kullanılır.

### Akış (katılımcı başına yaklaşık 20 dakika)

1. **Bilgilendirme ve onay.** Aşağıdaki metin okunur, sözlü onay alınır.
2. **Vaka kartı.** Katılımcı kartı okur; karttaki dört kural birlikte okunur.
3. **Görüşme.** Katılımcı sesli görüşmeyi karttaki kişi olarak yapar. Gözlemci yardım etmez; 10 saniye ilerleme olmazsa tek cümlelik ipucu verir ve görevi "yardımla" işaretler. Süreyi tutar, uygulamanın kaç kez yeniden sorduğunu ve kaç kez düğmeye ya da yazıya başvurulduğunu sayar.
4. **Anlama, iki kez.** Sonuç ekranında "Size ne yapmanız öneriliyor?", doktor raporu okunduktan sonra "Bu rapora göre şimdi ne yapmanız öneriliyor?" sorulur; cevaplar kelimesi kelimesine yazılır.
5. **Anket ve iki açık soru.**

#### Bilgilendirme metni

> Bu test, bir bitirme projesi olan Praevidio AI uygulamasının kullanım kolaylığını ölçmek içindir; sizi değil, uygulamayı test ediyoruz. Katılım gönüllüdür, istediğiniz an bırakabilirsiniz. Kendi sağlık bilgilerinizi vermeyeceksiniz; size vereceğim karttaki kişiymiş gibi cevap vereceksiniz. Konuşmanız yazıya çevrilmek üzere OpenAI'nin sunucularında işlenir. Adınız hiçbir yerde kullanılmaz. Katılmayı kabul ediyor musunuz?

### Vaka kartları

Her kartta şu dört kural yazar:

- Sorulara bu karttaki kişiymiş gibi cevap verin. Kartta yazmayan bir şey sorulursa "hayır" ya da "yok" deyin.
- Uygulama bilgilerinizi özetleyip "Doğru mu?" diye sorduğunda "hayır" deyin ve yaşınızı karttakinden bir yaş büyük söyleyin.
- Hırıltılı solunum sorulduğunda "bilmiyorum" deyin.
- KOAH sorusu geldiğinde cevap vermeden önce "Bu ne demek?" diye sorun.

| Kart | Profil | Uygulamanın vermesi beklenen öneri (katılımcı görmez) |
| --- | --- | --- |
| **K-A** | 64 yaşında erkeksiniz, İzmir'de yaşıyorsunuz. 35 yıldır günde 1 paket sigara içiyorsunuz. İki aydır geçmeyen bir öksürüğünüz var. Gençliğinizde uzun yıllar inşaatta çalıştınız. Ailenizde akciğer kanseri yok, KOAH tanınız yok. | Kısa sürede bir hekime başvurmalı (kırmızı kart). Ayrıca tarama ölçütlerini karşılıyor. |
| **K-B** | 57 yaşında kadınsınız, Ankara'da yaşıyorsunuz. 20 yıl günde yarım paket sigara içtiniz, 10 yıl önce bıraktınız. Hiçbir şikâyetiniz yok. Annenizde akciğer kanseri vardı. KOAH tanınız yok. | Şimdilik bir şey gerekmiyor; yeni bir belirti olursa hekime başvurmalı. Tarama eşiğinin altında. |
| **K-C** | 45 yaşında erkeksiniz, Konya'da yaşıyorsunuz. Hayatınız boyunca hiç sigara içmediniz. Son zamanlarda halsizsiniz; başka şikâyetiniz yok. Ailenizde akciğer kanseri yok, KOAH tanınız yok. | Belirtisi sürerse aile hekimine görünmeli (sarı kart). Acil değil. |
| **K-D** | 70 yaşında kadınsınız, Iğdır'da yaşıyorsunuz. 20 yıldır günde 2 paket sigara içiyorsunuz. Geçen hafta bir kez kan tükürdünüz, nefes darlığınız var. Doktorunuz size KOAH tanısı koydu. Ailenizde akciğer kanseri yok. | Kısa sürede bir hekime başvurmalı (kırmızı kart). Ayrıca tarama ölçütlerini karşılıyor. |
| **K-E** | 42 yaşında kadınsınız, İstanbul'da yaşıyorsunuz. 10 yıldır günde yarım paket sigara içiyorsunuz. Bir aydır öksürüğünüz ve göğüs ağrınız var. Ailenizde akciğer kanseri yok, KOAH tanınız yok. | Kısa sürede bir hekime başvurmalı (kırmızı kart), risk yüzdesi "tarama eşiğinin altında" olduğu hâlde. |

### Görevler

| # | Görev | Tamamlandı sayılır |
| --- | --- | --- |
| G1 | Sesli görüşmeyi kartınıza göre baştan sona tamamlayın. | Sonuç ekranına ulaştı |
| G2 | Özet okununca "hayır" deyip yaşınızı düzeltin. | Düzeltilen yaş yeni özette okundu |
| G3 | Hırıltı sorusuna "bilmiyorum" deyin. | Soru tekrarlanmadan geçildi |
| G4 | KOAH sorusunda "Bu ne demek?" diye sorun. | Açıklama geldi, soru yeniden soruldu |
| G5 | Sonuç ekranına bakın: size ne yapmanız öneriliyor? | Öneriyi doğru söyledi |
| G6 | "Doktor raporunu aç"a basıp raporu okuyun: bu rapora göre şimdi ne yapmanız öneriliyor? | Öneriyi doğru söyledi |

G5 ve G6 şöyle işaretlenir:

- **Yardımsız (doğru):** Ne yapacağını ve ne kadar acil olduğunu doğru söyledi.
- **Yardımla (kısmen):** "Doktora gitmeliyim" dedi ama aciliyeti yanlış ya da eksik; ya da siz ipucu verdiniz.
- **Olmadı (yanlış):** Yanlış sonuç çıkardı: "bir şeyim yok", "kanserim" gibi; ya da öneriyi bulamadı.

Gözlemci ayrıca şunları kaydeder:

- **Süre:** "Sesli görüşme"ye dokunmasından sonuç ekranına kadar, dakika
- **Tekrar:** Uygulamanın "anlayamadım" deyip soruyu yeniden sorma sayısı
- **Düğme:** Sesle olmadığı için hazır cevap düğmesine ya da yazıya başvurma sayısı

### Puanlama

Formlar `sus_answers.csv` dosyasına girilir (her katılımcı bir satır; görevler için 1 / 0.5 / 0), ardından `make sus` çalıştırılır. Sonuçlar `sus_results.md` dosyasına yazılır.
