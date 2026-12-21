# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Physician report: the two tables that used to overlap (4 December 2026).

"ICD-10 Clinical Findings" listed the symptoms that were present a second time, under internal variable names
(COUGHING), and "Symptom Summary" showed a symptom the patient could not answer as absent. Now:

  * Symptoms: all seven, with ICD-10 code, in three states (present / absent / not answered)
  * Risk factors (ICD-10): only the factors that are present, under readable names
  * every code comes from the model's table, so a symptom cannot carry two different codes
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from model.hybrid_bayesian_network_v3 import HybridLungCancerEngineV3, load_engine  # noqa: E402
from report.report_generator import (  # noqa: E402
    SYMPTOM_NAMES, prepare_template_data, render_html, risk_factor_codes, symptom_rows)

# the phone trial of 4 December: 43-year-old woman, 30 cigarettes a day for 14 years, four symptoms;
# here the weight-loss question is left unanswered ("bilmiyorum")
EVIDENCE = {"AGE": 0, "_age_exact": 43, "GENDER": 0, "SMOKING": 1, "_cigs_per_day": 30, "_years_smoked": 14,
            "_pack_years": 21.0, "FAMILY_HISTORY": 0, "ASBESTOS": 0, "COPD": 0, "AIR_POLLUTION": 1, "_province": "Artvin",
            "COUGHING": 1, "SHORTNESS_OF_BREATH": 1, "WHEEZING": 1, "FATIGUE": 1, "CHEST_PAIN": 0, "HEMOPTYSIS": 0}


@pytest.fixture(scope="module")
def engine():
    return load_engine("v3.1")


def test_symptoms_have_three_states():
    rows = {r["var"]: r for r in symptom_rows(EVIDENCE)}
    assert list(rows) == list(SYMPTOM_NAMES) and len(rows) == 7
    assert rows["COUGHING"]["status"] == "present" and rows["CHEST_PAIN"]["status"] == "absent"
    assert rows["WEIGHT_LOSS"]["status"] == "unknown" and rows["WEIGHT_LOSS"]["status_tr"] == "Cevaplanmadı"
    assert all(r["status"] == "unknown" for r in symptom_rows({}))            # nothing asked: nothing is "absent"


def test_codes_come_from_the_model_table():
    for r in symptom_rows(EVIDENCE) + risk_factor_codes({**EVIDENCE, "FAMILY_HISTORY": 1, "ASBESTOS": 1, "COPD": 1}):
        assert r["code"] and r["code"] == HybridLungCancerEngineV3.ICD10_MAP[r["var"]]


def test_risk_factor_table_lists_only_what_is_present():
    assert [r["var"] for r in risk_factor_codes(EVIDENCE)] == ["SMOKING", "AIR_POLLUTION"]
    assert risk_factor_codes(EVIDENCE)[1]["name_tr"].endswith("— orta")
    everything = {"SMOKING": 1, "FAMILY_HISTORY": 1, "ASBESTOS": 1, "COPD": 1, "AIR_POLLUTION": 2}
    assert [r["var"] for r in risk_factor_codes(everything)] == ["SMOKING", "FAMILY_HISTORY", "ASBESTOS", "COPD", "AIR_POLLUTION"]
    assert risk_factor_codes({"SMOKING": 0, "FAMILY_HISTORY": 0, "ASBESTOS": 0, "COPD": 0, "AIR_POLLUTION": 0}) == []
    assert not any(r["var"] in SYMPTOM_NAMES for r in risk_factor_codes({**EVIDENCE, **everything}))   # no symptom twice


def test_rendered_report(engine):
    html = render_html(prepare_template_data(engine.predict_risk(EVIDENCE), EVIDENCE))
    assert "Risk Etkenleri — ICD-10" in html and "Belirtiler / Symptoms" in html
    assert "ICD-10 Klinik Bulgular" not in html and "Semptom Özeti" not in html
    for internal in ("COUGHING", "SHORTNESS_OF_BREATH", "AIR_POLLUTION", "WEIGHT_LOSS"):
        assert internal not in html                                           # no variable names in the report
    assert html.count("Öksürük / Cough") == 1                                 # each symptom appears once
    assert "Cevaplanmadı / Not answered" in html and html.count("Var / Present") == 4 and html.count("Yok / Absent") == 2
    assert "KOAH / Kronik Bronşit" in html                                    # asked in the interview, shown in the profile
    assert "No codable risk factor reported" not in html


def test_report_without_risk_factors_or_answers(engine):
    ev = {"AGE": 0, "_age_exact": 30, "GENDER": 0, "SMOKING": 0, "_pack_years": 0}
    html = render_html(prepare_template_data(engine.predict_risk(ev), ev))
    assert "No codable risk factor reported" in html and html.count("Cevaplanmadı / Not answered") == 7


# ---------------------------------------------------------------------------------------------------------
# 21 December 2026: the report opens with what is advised. Until then its largest element was the 6-year risk
# with the words "below the screening threshold", also for a person who was advised to see a physician soon,
# and the advice itself stood at the end. A third number, the "full score" of both layers together, mixed two
# time horizons and had no threshold; it was removed on the advisor's remark. Screening (low-dose CT for a
# person without symptoms) and the assessment of symptoms (chest X-ray) are now two separate cards.
# ---------------------------------------------------------------------------------------------------------
from report.report_generator import _pct  # noqa: E402

NO = {"COUGHING": 0, "SHORTNESS_OF_BREATH": 0, "CHEST_PAIN": 0, "WHEEZING": 0, "FATIGUE": 0, "HEMOPTYSIS": 0, "WEIGHT_LOSS": 0}
BASE = {"FAMILY_HISTORY": 0, "ASBESTOS": 0, "COPD": 0, "AIR_POLLUTION": 1}
# name: (evidence, symptoms card, screening card, [6-year risk above the threshold, USPSTF criteria met])
SCENARIOS = {
    "rule fires, no screening (report of 20 December)": (
        {**BASE, **NO, "AGE": 0, "_age_exact": 48, "GENDER": 1, "SMOKING": 1, "_cigs_per_day": 40, "_years_smoked": 10,
         "_pack_years": 20.0, "FAMILY_HISTORY": 1, "WHEEZING": 1, "FATIGUE": 1, "WEIGHT_LOSS": 1}, "urgent", "no", [False, False]),
    "rule fires and screening on both criteria (card K-A)": (
        {**BASE, **NO, "AGE": 2, "_age_exact": 64, "GENDER": 1, "SMOKING": 1, "_cigs_per_day": 20, "_years_smoked": 35,
         "_pack_years": 35.0, "ASBESTOS": 1, "COUGHING": 1}, "urgent", "yes", [True, True]),
    "nothing (card K-B)": (
        {**BASE, **NO, "AGE": 1, "_age_exact": 57, "GENDER": 0, "SMOKING": 0, "_pack_years": 10.0, "_years_quit": 10,
         "FAMILY_HISTORY": 1}, "none", "no", [False, False]),
    "one symptom in a never-smoker (card K-C)": (
        {**BASE, **NO, "AGE": 0, "_age_exact": 45, "GENDER": 1, "SMOKING": 0, "_pack_years": 0, "AIR_POLLUTION": 2,
         "FATIGUE": 1}, "advise", "no", [False, False]),
    "screening on the risk alone (quit 18 years ago)": (
        {**BASE, **NO, "AGE": 4, "_age_exact": 77, "GENDER": 0, "SMOKING": 0, "_pack_years": 40.0, "_years_quit": 18},
        "none", "yes", [True, False]),
    "screening on the criteria alone (risk below 1.51 %)": (
        {**BASE, **NO, "AGE": 0, "_age_exact": 52, "GENDER": 0, "SMOKING": 1, "_cigs_per_day": 15, "_years_smoked": 28,
         "_pack_years": 21.0}, "none", "yes", [False, True]),
    "haemoptysis at 29": (
        {**BASE, **NO, "AGE": 0, "_age_exact": 29, "GENDER": 1, "SMOKING": 0, "_pack_years": 0, "HEMOPTYSIS": 1},
        "urgent", "no", [False, False]),
    "symptom layer above 3 %": (
        {**BASE, **NO, "AGE": 4, "_age_exact": 72, "GENDER": 1, "SMOKING": 1, "_cigs_per_day": 20, "_years_smoked": 50,
         "_pack_years": 50.0, "FAMILY_HISTORY": 1, "ASBESTOS": 1, "AIR_POLLUTION": 2, "COUGHING": 1, "HEMOPTYSIS": 1,
         "WEIGHT_LOSS": 1}, "urgent", "yes", [True, True]),
}


def test_report_opens_with_the_advice_and_has_no_combined_score(engine):
    data = prepare_template_data(engine.predict_risk(EVIDENCE), EVIDENCE)
    html = render_html(data)
    assert "Tam skor" not in html and "Full score" not in html and "iki katman birlikte" not in html
    assert len(data["estimates"]) == 2 and "Tek bir skorda birleştirilmezler" in html
    order = [html.index(x) for x in ("Bu rapora göre öneri", "Kısa sürede bir hekime başvurulmalı", "Modelin iki tahmini",
                                     "Hasta Profili")]
    assert order == sorted(order)                                     # advice first, numbers second, tables after
    assert "Öneriler / Recommendations" not in html                   # the advice is not repeated at the end
    # what "screening" means is said where the word is used: low-dose CT without symptoms, not the chest X-ray
    assert "düşük doz bilgisayarlı tomografidir (BT)" in html and "göğüs röntgeniyle değerlendirilmesinden ayrı" in html


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_the_two_cards_in_every_scenario(engine, name):
    ev, symptoms, screening, criteria = SCENARIOS[name]
    result = engine.predict_risk(ev)
    data = prepare_template_data(result, ev)
    adv = data["advice"]
    assert (adv["symptoms"]["kind"], adv["screening"]["kind"]) == (symptoms, screening)
    assert [r["met"] for r in adv["screening"]["rows"]] == criteria   # the two criteria are shown apart
    assert (symptoms == "urgent") == bool(result["urgent_assessment"])
    if symptoms == "urgent":                                          # every reason is given in both languages
        assert adv["symptoms"]["reasons"] and all(r["tr"] and r["en"] for r in adv["symptoms"]["reasons"])
    # the card that asks for something comes first; with symptoms the screening card says to assess them first
    assert (adv["cards"][0] is adv["screening"]) == (symptoms == "none" and screening == "yes")
    assert bool(adv["screening"]["note_tr"]) == (screening == "yes" and symptoms != "none")
    html = render_html(data)
    assert adv["symptoms"]["title_tr"] in html and adv["screening"]["title_tr"] in html and "%0,00" not in html


def test_the_estimate_says_when_the_advice_rests_on_the_rule(engine):
    """Symptom estimate 1.06 %, below the 3 % threshold, next to "see a physician soon": the report of 20 December
    left the reader to work out that the advice came from the NICE rule."""
    ev = SCENARIOS["rule fires, no screening (report of 20 December)"][0]
    cells = prepare_template_data(engine.predict_risk(ev), ev)["estimates"]
    assert cells[0]["value"] == "%0,83" and cells[1]["value"] == "%1,06"          # Turkish decimals, as in the app
    assert "Sevk eşiğinin altında" in cells[1]["note_tr"] and "kurala dayanıyor" in cells[1]["note_tr"]
    ev = SCENARIOS["symptom layer above 3 %"][0]
    data = prepare_template_data(engine.predict_risk(ev), ev)
    assert "Sevk eşiğinin üzerinde" in data["estimates"][1]["note_tr"] and "kurala" not in data["estimates"][1]["note_tr"]
    assert any(r["tr"].startswith("Belirti tahmini") for r in data["advice"]["symptoms"]["reasons"])
    ev = SCENARIOS["nothing (card K-B)"][0]
    assert prepare_template_data(engine.predict_risk(ev), ev)["estimates"][1]["value"] == "—"
    assert _pct(0.004) == "%0,01'den az" and _pct(0.004, tr=False) == "below 0.01%" and _pct(12.34) == "%12,3"
