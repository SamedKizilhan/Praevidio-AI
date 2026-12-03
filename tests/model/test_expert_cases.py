# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
The expert validation set (tests/expert_validation/scenarios.json): the Turkish case text shown to the
expert and the evidence given to the model must describe the same person, and the set must stay balanced.
"""
import json
import sys
from collections import Counter

from profiles import ROOT

sys.path.insert(0, str(ROOT / "tests" / "expert_validation"))


def test_vignettes_match_evidence_and_set_is_balanced():
    import run_expert_validation as rv
    from model.hybrid_bayesian_network_v3 import load_engine
    from model.screening import assess_screening_eligibility

    data = json.loads((ROOT / "tests/expert_validation/scenarios.json").read_text(encoding="utf-8"))
    provinces = json.loads((ROOT / "data/knowledge_base/tr_il_pm25.json").read_text(encoding="utf-8"))["provinces"]
    cases = data["scenarios"]
    assert [c["id"] for c in cases] == [f"V{i}" for i in range(1, 21)]
    eng = load_engine("v3.1")
    screening, advice = Counter(), Counter()
    for c in cases:
        rv.check_case(c, provinces)
        r = eng.predict_risk(c["evidence"])
        if any(c["evidence"][s] == 1 for s in rv.SYMPTOM_WORDS):
            advice[rv.symptom_advice_v3(r)] += 1
        else:
            screening[rv.screening_v3(r, assess_screening_eligibility(c["evidence"]))] += 1
    # each question is scored on its own half of the set, and neither answer may dominate there:
    # with a lopsided set, agreement statistics say little
    assert sum(screening.values()) == 10 and min(screening[True], screening[False]) >= 4, screening
    assert sum(advice.values()) == 10 and advice[0] == 0 and min(advice[1], advice[2]) >= 3, advice
