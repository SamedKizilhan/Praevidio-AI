# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Praevidio AI — post hoc analysis of the expert validation (December 2026)
==========================================================================
Written AFTER the experts' answers were seen. Nothing here changes the model or the pre-specified result
(expert_comparison.md); the frozen model v3.1 stays the one that is reported. The script answers three
questions for the report:

  1) Why did the model give the answer it gave in the cases where a physician asked for prompt assessment and
     the model advised less? Which rule, threshold or assumption decided each case?
  2) What would the same twenty cases look like under a different rule, threshold or parameter? Each variant is
     scored against the same answers, so a variant that removes one disagreement and creates another is visible.
  3) How large would the weight of occupational exposure have to be for the model to recommend screening in
     V16, as every rater did?

A variant that looks better here was chosen with the answers in hand, on the very cases it is scored on. It is a
hypothesis for the next version and would need new cases and new raters to be tested.

Run:  python tests/expert_validation/posthoc_analysis.py     (or: make expert-posthoc)
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).parent))

import analyze_expert_validation as A
import model.hybrid_bayesian_network_v3 as M
from model.hybrid_bayesian_network_v3 import load_engine, nice_ng12_alarm
from model.plcom2012 import SCREEN_THRESHOLD

HERE = Path(__file__).parent
OUT = HERE / "expert_posthoc.md"
CORE = ["COUGHING", "FATIGUE", "SHORTNESS_OF_BREATH", "CHEST_PAIN", "WEIGHT_LOSS"]      # the symptoms of the NICE rule
SYMPTOMS = M.SYMPTOMS_7


def ever_smoker(ev):
    return ev.get("SMOKING") in (0, 1) and ev.get("_pack_years", 0) > 0


def rule(ev, min_age_multi=40, min_age_single=40, single_needs_smoking=True):
    """The NICE NG12 rule with its age limits and its smoking condition as parameters."""
    age, n = ev["_age_exact"], sum(ev.get(s) == 1 for s in CORE)
    if ev.get("HEMOPTYSIS") == 1:
        return True                                   # at any age, as in the frozen model
    if n >= 2 and age >= min_age_multi:
        return True
    return n >= 1 and age >= min_age_single and (ever_smoker(ev) or not single_needs_smoking)


def advice(ev, layer, threshold=0.03, **rule_kw):
    """2 prompt assessment, 1 family physician if the symptoms persist, 0 no symptom reported."""
    if not any(ev.get(s) == 1 for s in SYMPTOMS):
        return 0
    return 2 if rule(ev, **rule_kw) or layer >= threshold else 1


def layers(cases, **overrides):
    """Symptom layer (probability, not per cent) of every case under a parameter set."""
    eng = load_engine("v3.1", **overrides)
    return {c["id"]: eng.predict_risk(c["evidence"])["symptom_assessment"]["probability"] for c in cases}


def score(adv, raters, key):
    """Advice of one variant against every rater: under-triage, over-triage, exact agreement."""
    out = {}
    for name, ans in raters.items():
        ids = [i for i in key if key[i]["symptomatic"] and ans[i]["adv"] is not None]
        out[name] = {"under": [i for i in ids if ans[i]["adv"] == 2 and adv[i] < 2],
                     "over": [i for i in ids if adv[i] == 2 and ans[i]["adv"] < 2],
                     "exact": sum(ans[i]["adv"] == adv[i] for i in ids), "n": len(ids)}
    return out


def v13_section(ev: dict) -> list:
    """Why the symptom layer of V13 is 0.83 %, and what would bring it to the threshold of 3 %."""
    def run(e, eng):
        r = eng.predict_risk(e)
        return r["risk_6y_factors"], r["risk_probability"] * 100, r["symptom_assessment"]["probability"] * 100
    eng = load_engine("v3.1")
    group = lambda a: 0 if a < 55 else 1 if a < 60 else 2 if a < 65 else 3 if a < 70 else 4
    p6, full, layer = run(ev, eng)
    f2 = lambda x: f"{x:.2f} %"
    L = ["## 1b. V13 taken apart: why 0.83 %, and what would reach 3 %", "",
         "The symptom layer is a product of three things. The table follows them for V13.", "",
         "| Step | Value | What it is |", "| --- | ---: | --- |",
         f"| 6-year risk from the risk factors | {f2(p6)} | Age 35, 15 pack-years, family history (PLCOm2012, extrapolated "
         "below the ages it was developed on) |",
         f"| The same with the symptoms | {f2(full)} | The four symptoms and three denials multiply the risk by {full / p6:.1f} |",
         f"| Share of that risk that is a cancer giving symptoms today | {layer / full * 100:.0f} % | The rest is a cancer "
         "that would surface later |",
         f"| **Symptom layer** | **{f2(layer)}** | Compared with the threshold of 3 % |", "",
         "The symptoms are not ignored because of the age: they multiply the risk about fourfold at any age. What the age "
         "changes is the starting point.", "",
         "| The same four symptoms and answers at age | 6-year risk | Symptom layer | Prompt assessment advised |",
         "| ---: | ---: | ---: | --- |"]
    for a in (35, 40, 45, 50, 55, 60):
        e = {**ev, "_age_exact": a, "AGE": group(a)}
        r = eng.predict_risk(e)
        why = ("yes, symptom layer" if r["symptom_assessment"]["level"] == "elevated"
               else "yes, by the rule only" if r["urgent_assessment"] else "no")
        L.append(f"| {a} | {f2(r['risk_6y_factors'])} | {f2(r['symptom_assessment']['probability'] * 100)} | {why} |")
    L += ["", "From 40 to the early fifties it is the rule, not the layer, that sends this person to a physician; below 40 "
          "nothing does.", "",
          "| V13 at age 35 with … | Symptom layer | Reaches 3 % |", "| --- | ---: | :---: |"]
    more = [("the answers as they are", ev, eng),
            ("the three denied symptoms left unanswered", {k: v for k, v in ev.items() if k not in ("WHEEZING", "FATIGUE", "HEMOPTYSIS")}, eng),
            ("fatigue and wheeze as well (six symptoms, no haemoptysis)", {**ev, "FATIGUE": 1, "WHEEZING": 1}, eng),
            ("haemoptysis as well", {**ev, "HEMOPTYSIS": 1}, eng),
            ("every cancer taken to give symptoms already (q = 100 %)", ev, load_engine("v3.1", q=1.0)),
            ("no common cause for the symptoms (the model before the November correction of the symptom side)", ev,
             load_engine("v3.1a"))]
    for label, e, g in more:
        x = run(e, g)[2]
        L.append(f"| {label} | {f2(x)} | {'yes' if x >= 3 else 'no'} |")
    # the same four symptoms in a person under 40 with a much heavier history: the layer is not tied to age
    heavy = {**ev, "_age_exact": 39, "_cigs_per_day": 40, "_years_smoked": 20, "_pack_years": 40.0,
             "ASBESTOS": 1, "AIR_POLLUTION": 2}
    hp6, _, hlayer = run(heavy, eng)
    L += ["", "Without haemoptysis, no combination of symptoms brings this 35-year-old to the threshold. The only setting that "
          "does is the one without the common cause, in which the symptoms count as independent evidence; that setting "
          "was removed in November because it gave implausibly high scores to people with several everyday symptoms. "
          "This is a statement about the person of V13 and the variants in the table, not about everyone under 40: "
          "the symptom layer applies at any age. A woman of 39 with 40 pack-years, a family history, occupational "
          f"exposure and high air pollution who reports the same four symptoms has a 6-year risk of {f2(hp6)} and a "
          f"symptom layer of {f2(hlayer)}, and is advised prompt assessment"
          f"{'' if hlayer >= 3 else ' (NOT above the threshold: check this sentence)'}. For a young person with a "
          "moderate smoking history, however, the age limit of the rule leaves haemoptysis as the only trigger. The layer "
          "measures how likely a lung cancer is; the raters were asked what the symptoms call for, and two months of "
          "cough, breathlessness, chest pain and weight loss call for assessment whatever the cause. The model already "
          "reasons this way about haemoptysis. Variant A below extends the same reasoning to two or more symptoms.", ""]
    return L


def main():
    key = {r["id"]: r for r in json.loads(A.KEY.read_text(encoding="utf-8"))}
    cases = json.loads((HERE / "scenarios.json").read_text(encoding="utf-8"))["scenarios"]
    by_id = {c["id"]: c for c in cases}
    experts = A.read_answers(A.ANSWERS)
    roles = A.read_roles(A.ROLES, experts)
    ids = list(key)
    specialists = {e: a for e, a in experts.items() if roles[e] == "specialist"}
    raters = {**experts, "Specialists": A.consensus(specialists, ids), "All raters": A.consensus(experts, ids)}
    names = list(raters)
    lst = lambda v: f"{len(v)} ({', '.join(v)})" if v else "0"
    pct = lambda p: "below 0.01 %" if p < 0.00005 else f"{p * 100:.2f} %"
    edges = [f"{e:g}" for e in A.C.RISK_BAND_EDGES]
    ranges = [f"below {edges[0]} %"] + [f"{a}–{b} %" for a, b in zip(edges, edges[1:])] + [f"above {edges[-1]} %"]

    base = layers(cases)
    frozen = {i: advice(by_id[i]["evidence"], base[i]) for i in ids}
    wrong = [i for i in ids if key[i]["symptomatic"] and frozen[i] != key[i]["v3_symptom"]]
    assert not wrong, f"the rule written here does not reproduce the frozen model: {wrong}"

    L = ["# Expert validation: post hoc analysis", "",
         f"*Generated by `make expert-posthoc` from the answers of {len(experts)} raters "
         f"({len(specialists)} chest physicians). Written after the answers were seen.*", "",
         "**This file does not change the result.** The model was frozen before the first answer and is reported as "
         "it is in `expert_comparison.md`. What follows explains the disagreements and shows what the same twenty "
         "cases would look like under other rules. A variant that does better here was picked with the answers in "
         "hand and scored on the cases it was picked for; it is a hypothesis for the next version, not a result.", ""]

    # ---- 1. the cases of under-triage -------------------------------------------------------------------
    L += ["## 1. Where a physician asked for prompt assessment and the model advised less", "",
          "The model advises prompt assessment when one of three things holds: the NICE NG12 rule (age 40 or more "
          "with two of its symptoms, or with one of them in a person who has ever smoked), a symptom layer of 3 % or "
          "more, or haemoptysis at any age. The table shows which of them was missing.", "",
          "| Case | Asked for prompt assessment | Age | Ever smoked | NICE symptoms | Rule | 6-year risk | "
          "Symptom layer | What decided the model's answer |", "| --- | --- | ---: | :---: | ---: | --- | ---: | ---: | --- |"]
    under = sorted({i for n in experts for i in score(frozen, raters, key)[n]["under"]}, key=lambda x: int(x[1:]))
    for i in under:
        ev = by_id[i]["evidence"]
        n = sum(ev.get(s) == 1 for s in CORE)
        who = [e for e in experts if experts[e][i]["adv"] == 2]
        if ev["_age_exact"] < 40:
            reason = (f"Age limit of the rule: at 40 the same person would meet it "
                      f"({'two or more symptoms' if n >= 2 else 'one symptom in a smoker'})")
        elif not ever_smoker(ev) and n == 1:
            reason = "Smoking condition of the rule: one symptom counts only in a person who has ever smoked"
        else:
            reason = "Symptom layer below 3 %"
        L.append(f"| {i} | {', '.join(who)} ({len(who)} of {len(experts)}) | {ev['_age_exact']} | "
                 f"{'yes' if ever_smoker(ev) else 'no'} | {n} | not met | {key[i]['v3_6y']:.2f} % | {pct(base[i])} | {reason} |")
    L += ["", "*In every one of these cases the model did advise something: to see the family physician if the "
          "symptoms last or get worse. None was told that nothing is needed.*", ""]
    for i in under:
        L.append(f"- **{i}.** {by_id[i]['summary_en']}. Risk range chosen by the raters: "
                 + ", ".join(f"{e} {ranges[experts[e][i]['band'] - 1]}" for e in experts)
                 + f"; the model's symptom layer is {pct(base[i])}.")
    L += ["", "The symptom layer is the model's probability that today's symptoms are caused by a lung cancer. It is "
          "low in these cases because the starting point is low (a 6-year risk well below 1 % at this age and "
          "smoking history), because the share of future cancers that already give symptoms is set to 35 %, and "
          "because a common cause (infection, asthma, reflux) is allowed to explain several symptoms at once, so "
          "that four symptoms do not count four times.", ""]

    # ---- 1b. V13 taken apart ---------------------------------------------------------------------------
    if "V13" in by_id:
        L += v13_section(by_id["V13"]["evidence"])

    # ---- 2. variants -----------------------------------------------------------------------------------
    variants = [("Frozen model v3.1", frozen)]
    add = lambda label, lay=base, **kw: variants.append((label, {i: advice(by_id[i]["evidence"], lay[i], **kw) for i in ids}))
    add("Rule A: two or more symptoms count at any age", min_age_multi=0)
    add("Rule B: no age limit at all", min_age_multi=0, min_age_single=0)
    add("Rule C: one symptom counts without a smoking history (age 40 or more)", single_needs_smoking=False)
    for t in (0.02, 0.01, 0.005):
        add(f"Threshold of the symptom layer {t * 100:g} % instead of 3 %", threshold=t)
    for q in (0.05, 0.10, 0.40, 0.75):
        add(f"Share of cancers that give symptoms {q * 100:g} % instead of 35 %", lay=layers(cases, q=q))
    head = ["Variant"] + [f"Under-triage, {n}" for n in ("Specialists", "All raters")] + \
           [f"Under-triage, {e}" for e in experts] + ["Over-triage, Specialists", "Exact, Specialists"]
    L += ["## 2. The same cases under other rules and parameters", "",
          "Each row applies one change to the frozen model and scores the ten cases with symptoms again. "
          "*Under-triage*: the rater asks for prompt assessment, the model advises less. *Over-triage*: the reverse. "
          "The share of cancers that give symptoms was asked in the second part of the form; the raters answered "
          "5, 10, 40 and 75 %.", "",
          "| " + " | ".join(head) + " |", "| --- |" + " ---: |" * (len(head) - 1)]
    for label, adv in variants:
        s = score(adv, raters, key)
        L.append(f"| {label} | " + " | ".join(lst(s[n]["under"]) for n in ["Specialists", "All raters"] + list(experts))
                 + f" | {lst(s['Specialists']['over'])} | {s['Specialists']['exact']} of {s['Specialists']['n']} |")
    L += ["", "Symptom layer of the cases that are not covered by the rule, under each share of symptomatic cancers:", "",
          "| Case | " + " | ".join(f"q = {q * 100:g} %" for q in (0.05, 0.10, 0.35, 0.40, 0.75)) + " |",
          "| --- |" + " ---: |" * 5]
    qs = {q: (base if q == 0.35 else layers(cases, q=q)) for q in (0.05, 0.10, 0.35, 0.40, 0.75)}
    for i in under:
        L.append(f"| {i} | " + " | ".join(pct(qs[q][i]) for q in qs) + " |")
    L.append("")

    # ---- 3. V16 ------------------------------------------------------------------------------------------
    ev16, eng = by_id["V16"]["evidence"], load_engine("v3.1")
    old = dict(M.RISK_FACTOR_ORS["ASBESTOS"])
    rows = []
    try:
        for orv in (1.5, 2.04, 3.0, 5.0, 8.0):
            M.RISK_FACTOR_ORS["ASBESTOS"][1] = orv
            rows.append((orv, load_engine("v3.1").predict_risk(ev16)["risk_6y_factors"]))
    finally:
        M.RISK_FACTOR_ORS["ASBESTOS"].update(old)
    L += ["## 3. Screening in V16: how much weight would occupational exposure need?", "",
          f"{by_id['V16']['summary_en']}. Every rater recommended screening; the model does not "
          f"(6-year risk {key['V16']['v3_6y']:.2f} %, threshold {SCREEN_THRESHOLD * 100:.2f} %), and the USPSTF criteria "
          "do not either, because they require a smoking history.", "",
          "| Odds ratio for occupational exposure | 6-year risk | Screening |", "| ---: | ---: | :---: |"]
    L += [f"| {o:g}{' (model)' if o == 1.5 else ' (marked exposure, literature)' if o == 2.04 else ''} | {r:.2f} % | "
          f"{'yes' if r / 100 >= SCREEN_THRESHOLD else 'no'} |" for o, r in rows]
    L += ["", "No odds ratio in the published range brings a never-smoker to the screening threshold. The raters' "
          "answer is therefore not a different weight inside the model; it is a different view of who should be "
          "screened, one that also departs from the smoking-based criteria.", ""]

    # ---- 4. how often each rater asks for prompt assessment ---------------------------------------------
    sym = [i for i in ids if key[i]["symptomatic"]]
    asy = [i for i in ids if not key[i]["symptomatic"]]
    L += ["## 4. Where the model stands among the raters", "",
          "| | " + " | ".join(experts) + " | Model v3.1 |", "| --- |" + " ---: |" * (len(experts) + 1),
          "| Prompt assessment advised (10 cases with symptoms) | "
          + " | ".join(str(sum(experts[e][i]["adv"] == 2 for i in sym)) for e in experts)
          + f" | {sum(frozen[i] == 2 for i in sym)} |",
          "| Screening recommended (10 cases without symptoms) | "
          + " | ".join(str(sum(bool(experts[e][i]["scr"]) for i in asy)) for e in experts)
          + f" | {sum(bool(key[i]['v3_screen']) for i in asy)} |", ""]
    OUT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"Written: {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
