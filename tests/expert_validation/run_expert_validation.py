# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Praevidio AI — expert validation runner (Fall 2026)
====================================================
Runs twenty clinical cases through the v2 and v3 models and writes three files:

  1) expert_prediction_form.md  the form given to the expert: case texts and empty fields, in Turkish
                                (model results and risk bands are NOT shown)
  2) model_answer_key.md/.json  the answer key: v2 and v3 scores, layers and what each model advises
  3) expert_answers.csv         template for the expert's answers (never overwritten once it holds answers)

For each case the expert gives three things. They mirror the two layers of the model, and physicians
reason with these rather than with risk bands:
  (a) estimated 6-year risk of a lung cancer diagnosis (%)
  (b) screening:  would you recommend low-dose CT screening?  yes / no
  (c) symptoms:   0 = nothing needed (or no symptoms)
                  1 = see the family physician if the symptoms persist or get worse (not urgent)
                  2 = prompt physician assessment (chest X-ray / referral)

What the models advise:
  v3  (b) yes when the 6-year risk from risk factors is at or above 1.51 % (PLCOm2012 threshold) or the
          person is a USPSTF 2021 screening candidate
      (c) 2 when prompt assessment is advised (NICE NG12 rule, symptom layer of 3 % or more, or haemoptysis);
          1 when symptoms were reported without that (the app says "see your family physician if they have
          lasted several weeks or are getting worse"); 0 when no symptom was reported
  v2  one score with three bands and no separate advice, so the mapping is an approximation:
      (b) yes for the moderate or high band or a USPSTF candidate; (c) 2 for the high band with symptoms, else 0

The comparison (analyze_expert_validation.py) evaluates (b) on the cases without symptoms and (c) on the
cases with symptoms; this split is fixed here, before any expert answer exists.

Run:
  python tests/expert_validation/run_expert_validation.py   (or: make expert)
After the expert's answers have been entered:
  python tests/expert_validation/analyze_expert_validation.py   (or: make expert-analyze)
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from model.hybrid_bayesian_network_v3 import load_engine
from model.plcom2012 import SCREEN_THRESHOLD
from model.screening import assess_screening_eligibility

HERE = Path(__file__).parent
FORM_PATH = HERE / "expert_prediction_form.md"
RESULTS_PATH = HERE / "model_answer_key.md"
ANSWERS_PATH = HERE / "expert_answers.csv"
KEY_PATH = HERE / "model_answer_key.json"

# Printed on the Turkish form
SYMPTOM_ADVICE_TR = {0: "Bir şey gerekmez (ya da şikâyet yok)",
                     1: "Belirtiler sürerse ya da artarsa aile hekimine başvuru (acil değil)",
                     2: "Kısa sürede hekim değerlendirmesi (göğüs röntgeni / sevk)"}
SYMPTOM_ADVICE_EN = {0: "0 nothing", 1: "1 family physician if persistent", 2: "2 prompt assessment"}


BAND_EN = {"low": "below threshold", "moderate": "moderate", "high": "high"}


SYMPTOM_WORDS = {"COUGHING": ("öksürü",), "SHORTNESS_OF_BREATH": ("nefes darlığı",), "CHEST_PAIN": ("göğüs ağrısı",),
                 "WHEEZING": ("hırıltı",), "FATIGUE": ("halsizlik", "yorgunluk"), "HEMOPTYSIS": ("kan tükür",),
                 "WEIGHT_LOSS": ("kilo",)}


def check_case(s: dict, provinces: dict) -> None:
    """The Turkish vignette and the evidence given to the model must say the same thing; fail loudly if not."""
    ev, v, cid = s["evidence"], s["vignette"].replace("İ", "i").replace("I", "ı").lower(), s["id"]
    num = lambda x: f"{x:g}".replace(".", ",")
    age = ev["_age_exact"]
    assert f"{age} yaşında {'erkek' if ev['GENDER'] == 1 else 'kadın'}" in v, (cid, "age/sex")
    assert ev["AGE"] == (0 if age < 55 else 1 if age < 60 else 2 if age < 65 else 3 if age < 70 else 4), (cid, "age group")
    py = ev.get("_pack_years")
    if py == 0:
        assert "hiç sigara içmemiş" in v and ev["SMOKING"] == 0, (cid, "never-smoker")
    else:
        assert f"{num(py)} paket-yıl" in v, (cid, "pack-years")
        if "_cigs_per_day" in ev:
            assert abs(py - ev["_cigs_per_day"] / 20 * ev["_years_smoked"]) < 0.06, (cid, "dose")
            assert f"{num(ev['_years_smoked'])} yıl" in v, (cid, "years smoked")
        assert ("içiyor" in v or "aktif" in v) == (ev["SMOKING"] == 1), (cid, "current/former")
    if "_years_quit" in ev:
        assert f"{num(ev['_years_quit'])} yıl önce" in v, (cid, "years since quitting")
    assert all(k in ev for k in SYMPTOM_WORDS), (cid, "all seven symptoms must be answered")
    for k, words in SYMPTOM_WORDS.items():
        if ev[k] == 1:
            assert any(w in v for w in words), (cid, k)
    assert (ev["FAMILY_HISTORY"] == 1) == ("akciğer kanseri öyküsü var" in v), (cid, "family history")
    assert (ev["ASBESTOS"] == 1) == ("asbest" in v or "tersane" in v), (cid, "occupational exposure")
    assert (ev.get("COPD") == 1) == ("koah" in v), (cid, "COPD")
    named = [n for n, info in provinces.items() if n.replace("İ", "i").replace("I", "ı").lower() in v]
    if ev["AIR_POLLUTION"] != 1 or named:
        assert named and provinces[named[0]]["tier"] == ev["AIR_POLLUTION"], (cid, "province / air-pollution tier")


def screening_v3(r3: dict, elig: dict) -> bool:
    return r3["risk_6y_factors"] / 100.0 >= SCREEN_THRESHOLD or elig["eligible"] is True


def symptom_advice_v3(r3: dict) -> int:
    if r3.get("urgent_assessment"):
        return 2
    return 1 if (r3.get("symptom_assessment") or {}).get("level") == "low" else 0


def screening_v2(r2: dict, elig: dict) -> bool:
    return r2["risk_level"] in ("moderate", "high") or elig["eligible"] is True


def symptom_advice_v2(r2: dict, symptomatic: bool) -> int:
    return 2 if symptomatic and r2["risk_level"] == "high" else 0


def run():
    eng2, eng3 = load_engine("v2"), load_engine("v3")
    data = json.loads((HERE / "scenarios.json").read_text(encoding="utf-8"))
    provinces = json.loads((ROOT / "data/knowledge_base/tr_il_pm25.json").read_text(encoding="utf-8"))["provinces"]
    rows = []
    for s in data["scenarios"]:
        check_case(s, provinces)
        ev = s["evidence"]
        r2, r3 = eng2.predict_risk(ev), eng3.predict_risk(ev)
        elig = assess_screening_eligibility(ev)
        bm = r3["benchmark_plcom2012"]
        sa = r3.get("symptom_assessment") or {}
        symptomatic = any(ev.get(k) == 1 for k in SYMPTOM_WORDS)
        rows.append({
            "id": s["id"], "vignette": s["vignette"], "summary_en": s["summary_en"],
            "group": s["group"], "purpose_en": s["purpose_en"],
            "symptomatic": symptomatic,
            "v2_score": r2["risk_score"], "v2_band": r2["risk_level"],
            "v2_screen": screening_v2(r2, elig), "v2_symptom": symptom_advice_v2(r2, symptomatic),
            "v3_score": r3["risk_score"], "v3_6y": r3["risk_6y_factors"], "v3_6y_band": BAND_EN[r3["risk_level_factors"]],
            "v3_symptom_layer": sa.get("percent") if sa.get("level") not in (None, "none") else None,
            "v3_screen": screening_v3(r3, elig), "v3_symptom": symptom_advice_v3(r3),
            "plco": bm["risk_6y"] if bm["applicable"] else None,
            "screen": elig["label_en"],
        })

    # ── 1) Expert form, in Turkish (no model result, no band) ──
    F = ["# Praevidio AI — Uzman Değerlendirme Formu",
         "",
         "> *English note: this form is given to a Turkish-speaking chest physician and is therefore in Turkish. "
         "It presents twenty fictional cases; for each the expert estimates the 6-year lung cancer risk, says whether "
         "they would recommend low-dose CT screening, and rates what the symptoms call for (0 nothing, 1 family physician if "
         "they persist, 2 prompt assessment), all without seeing the model output. The expert then answers "
         "eight questions about the model's assumptions. Generated by `make expert`; the model's answers are in "
         "`model_answer_key.md`.*",
         "",
         "Değerli Hocam,",
         "",
         "Praevidio AI, sesli bir anketle toplanan yaş, sigara öyküsü, risk faktörleri ve belirtilerden "
         "akciğer kanseri **risk farkındalığı** sağlamayı amaçlayan bir bitirme projesidir (tanı aracı değildir). "
         "Modelin klinik yargıyla ne kadar uyumlu olduğunu ölçmek için sizden aşağıdaki 20 kurgusal vakayı "
         "değerlendirmenizi rica ediyoruz. Formu doldururken modelin sonuçlarını görmeyeceksiniz; "
         "karşılaştırmayı sonradan biz yapacağız. Yaklaşık süre: 30–35 dakika.",
         "",
         "## Bölüm 1 — Vakalar",
         "",
         "Her vaka için lütfen üç şey belirtin:",
         "",
         "- **(a) Tahmini 6 yıllık risk (%):** Bu kişinin önümüzdeki **6 yıl içinde akciğer kanseri tanısı alma** "
         "olasılığı sizce yüzde kaç? Kesin bir sayı beklenmiyor; klinik sezginize göre bir tahmin yeterli. "
         "*(Fikir vermesi için: NLST çalışmasında 55–74 yaş, ≥30 paket-yıl içicilerde yaklaşık 6 yıllık tanı oranı ~%4'tü.)*",
         "- **(b) Tarama:** Bu kişiye **tarama amacıyla** düşük doz BT önerir misiniz? **E** (evet) / **H** (hayır). "
         "Bu soru yalnız taramayı sorar; belirtiler nedeniyle isteyeceğiniz tetkikler (c)'ye girer.",
         "- **(c) Belirtiler için öneriniz:**",
         f"    - **0** — {SYMPTOM_ADVICE_TR[0]}",
         f"    - **1** — {SYMPTOM_ADVICE_TR[1]}",
         f"    - **2** — {SYMPTOM_ADVICE_TR[2]}",
         "",
         "Vaka metninde belirtilmeyen bilgileri (ör. KOAH tanısı, meslek) **yok/bilinmiyor** kabul edebilirsiniz.",
         "",
         "| # | Vaka | (a) 6 yıllık risk % | (b) Tarama (E/H) | (c) Belirtiler (0/1/2) | Not (opsiyonel) |",
         "|---|---|---|---|---|---|"]
    for r in rows:
        F.append(f"| {r['id']} | {r['vignette']} |  |  |  |  |")
    F += ["",
          "## Bölüm 2 — Model varsayımları hakkında görüşünüz",
          "",
          "*Lütfen bu bölümü Bölüm 1'i tamamladıktan sonra doldurun.*",
          "",
          "1. **Belirti verme oranı.** Önümüzdeki 6 yıl içinde akciğer kanseri tanısı alacak 100 kişiden kaçının "
          "*bugün* (tanıdan aylar–yıllar önce) en az bir belirti (öksürük, nefes darlığı, kilo kaybı vb.) "
          "göstermesini beklersiniz?  ______ / 100",
          "2. **KOAH sıklığı.** Sizin hasta profilinizde aktif içicilerin yaklaşık yüzde kaçında KOAH / kronik "
          "bronşit tanısı vardır?  Aktif içici: ____ %   Bırakmış içici: ____ %",
          "3. **Taban risk.** *62 yaşında, günde 1 paket ve 30 yıldır içen, belirtisiz bir erkek* için 6 yıllık "
          "risk tahmininiz hangisine yakın?  ☐ ~%1,5–2   ☐ ~%3   ☐ ~%5   ☐ Diğer: ____",
          "4. **Acil değerlendirme kuralı.** İngiltere NICE NG12 kılavuzu; 40 yaş üstü, sigara öyküsü olan ve "
          "açıklanamayan **tek bir** belirtisi (ör. hafif öksürük) bulunan kişiye kısa sürede göğüs röntgeni "
          "önermektedir. Türkiye pratiği için bu kural sizce:  ☐ Uygun   ☐ Aşırı temkinli   ☐ Yetersiz",
          "5. **Belirtiler için sevk eşiği.** Bir hastanın bugünkü belirtilerinin akciğer kanserine bağlı olma "
          "olasılığı en az yüzde kaç olduğunda onu beklemeden değerlendirirsiniz (göğüs röntgeni / sevk)? "
          "NICE bu eşiği %3 alır; uygulama da şu an %3 kullanıyor.  ☐ %1   ☐ %2   ☐ %3   ☐ %5   ☐ Diğer: ____",
          "6. **Tarama eşiği.** Belirtisi olmayan bir kişide 6 yıllık akciğer kanseri riski en az yüzde kaç olduğunda "
          "düşük doz BT taraması önerirsiniz? Uygulama şu an %1,5 (PLCOm2012 eşiği) kullanıyor.  "
          "☐ %1   ☐ %1,5   ☐ %2   ☐ %3   ☐ Yüzdeye değil ölçütlere (yaş, paket-yıl) bakarım   ☐ Diğer: ____",
          "7. **Eksik sorular.** Uygulamanın sorduğu belirti ve risk faktörlerine (öksürük, nefes darlığı, "
          "göğüs ağrısı, hırıltı, halsizlik, kan tükürme, kilo kaybı; sigara, aile öyküsü, mesleki maruziyet, "
          "KOAH, yaşanan il) eklenmesini önerdiğiniz bir şey var mı? (ör. ses kısıklığı, iştahsızlık, "
          "geçirilmiş tüberküloz, biyomas/tandır dumanı)",
          "",
          "   ______________________________________________________________",
          "",
          "8. **Genel yorumunuz** (opsiyonel):",
          "",
          "   ______________________________________________________________",
          "",
          "*Değerli katkınız için teşekkür ederiz. Adınız raporda yalnızca izniniz olursa teşekkür bölümünde yer alır.*",
          ""]
    FORM_PATH.write_text("\n".join(F), encoding="utf-8")

    # ── 2) Answer key, in English ──
    def pct(x):
        return "n/a" if x is None else f"{x:.2f}"
    asym = [r for r in rows if not r["symptomatic"]]
    sym = [r for r in rows if r["symptomatic"]]
    yn = lambda b: "yes" if b else "no"
    R = ["# Expert validation: model answer key",
         "",
         "*Not shown to the expert. Generated by `make expert`; do not edit by hand.*",
         "",
         f"{len(rows)} fictional cases are scored by the spring model (v2) and the current model (v3.1). The expert sees "
         "only the case texts ([`expert_prediction_form.md`](expert_prediction_form.md), in Turkish) and gives three "
         "answers per case: a 6-year risk, whether to recommend low-dose CT screening, and what the symptoms call for. "
         "`make expert-analyze` then compares them with the models.",
         "",
         "**Screening (v3):** yes when the 6-year layer is 1.51 % or more or the person is a USPSTF 2021 candidate.",
         "",
         "**Symptoms (v3):** 2, prompt assessment, when the NICE NG12 rule applies, the symptom layer is 3 % or more or "
         "haemoptysis is reported; 1 when symptoms were reported without that (the app says \"see your family physician "
         "if they have lasted several weeks or are getting worse\"); 0 when no symptom was reported.",
         "",
         "**v2** produced one score with bands and no separate advice; its columns are an approximation (screening: "
         "moderate or high band or USPSTF candidate; symptoms: 2 for the high band with symptoms, else 0).",
         "",
         f"**Analysis sets, fixed in advance.** Screening is evaluated on the {len(asym)} cases without symptoms "
         f"(v3 says yes for {sum(r['v3_screen'] for r in asym)}, no for {sum(not r['v3_screen'] for r in asym)}). "
         f"The symptom advice is evaluated on the {len(sym)} cases with symptoms (v3 says prompt assessment for "
         f"{sum(r['v3_symptom'] == 2 for r in sym)}, family physician if persistent for "
         f"{sum(r['v3_symptom'] == 1 for r in sym)}). The screening answer for a person with symptoms is recorded but "
         "not scored, because screening is defined for people without symptoms.",
         "",
         "All values are per cent. \"6y\" is the 6-year layer (risk factors only) with its band; the symptom layer is "
         "the probability that the present symptoms are due to lung cancer (a dash means no symptom was reported).",
         "",
         "| # | Case | What it tests | v3 screening | v3 symptoms | v3 6y (band) | v3 symptom layer | v3 full | PLCOm2012 6y | USPSTF 2021 | v2 (band) | v2 screening | v2 symptoms |",
         "| --- | --- | --- | :---: | --- | ---: | ---: | ---: | ---: | --- | ---: | :---: | :---: |"]
    for r in rows:
        sl = "–" if r["v3_symptom_layer"] is None else f"{r['v3_symptom_layer']:.2f}"
        scr = f"**{yn(r['v3_screen'])}**" if not r["symptomatic"] else f"({yn(r['v3_screen'])})"
        sy = f"**{SYMPTOM_ADVICE_EN[r['v3_symptom']]}**" if r["symptomatic"] else "0 (no symptoms)"
        R.append(f"| {r['id']} | {r['summary_en']} | {r['purpose_en']} | {scr} | {sy} | {r['v3_6y']:.2f} ({r['v3_6y_band']}) | "
                 f"{sl} | {r['v3_score']:.2f} | {pct(r['plco'])} | {r['screen']} | {r['v2_score']:.1f} ({r['v2_band']}) | "
                 f"{yn(r['v2_screen'])} | {r['v2_symptom']} |")
    R += ["", "Bold marks the answer that is scored for that case; a screening answer in parentheses is not scored.",
          "", "Once the expert's answers are entered in `expert_answers.csv`, run `make expert-analyze` for the comparison.", ""]
    RESULTS_PATH.write_text("\n".join(R), encoding="utf-8")
    KEY_PATH.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    # ── 3) Answer template (never overwritten) ──
    import csv
    filled = False
    if ANSWERS_PATH.exists():
        with open(ANSWERS_PATH, encoding="utf-8") as f:
            filled = any("".join(v or "" for k, v in x.items() if k != "id").strip() for x in csv.DictReader(f))
    if not filled:
        lines = ["id,expert_risk_6y_pct,expert_screening,expert_symptom_advice,note"] + [f"{r['id']},,,," for r in rows]
        ANSWERS_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("Expert validation: answer key")
    print("=" * 78)
    for r in rows:
        print(f"  {r['id']:4} {'symptoms' if r['symptomatic'] else 'no sympt.':9} | v3 6y {r['v3_6y']:5.2f}% full {r['v3_score']:5.2f}% "
              f"screening {yn(r['v3_screen']):3} symptoms {r['v3_symptom']} | v2 {r['v2_score']:5.1f}% "
              f"{yn(r['v2_screen']):3} {r['v2_symptom']} | PLCO {pct(r['plco']):>5} | {r['screen']}")
    print(f"\n{FORM_PATH.name} (for the expert)  ·  {RESULTS_PATH.name} (answer key)  ·  {ANSWERS_PATH.name} (template)")

if __name__ == "__main__":
    run()
