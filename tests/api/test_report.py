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
