# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Praevidio AI — expert validation analysis
==========================================
Compares expert_answers.csv with model_answer_key.json (v2 and v3). For every case the expert gives a
6-year risk in per cent, a screening answer (yes / no) and a symptom advice (0 nothing, 1 family physician
if the symptoms persist, 2 prompt assessment).

  * Screening, on the cases without symptoms: agreement, Cohen's kappa with a bootstrap interval,
    and the two kinds of disagreement (model yes / expert no, model no / expert yes)
  * Symptom advice, on the cases with symptoms: exact agreement, at most one step apart, linearly
    weighted kappa with a bootstrap interval, under-triage (expert 2, model 0 or 1) and over-triage
    (model 2, expert 0 or 1)
  * Risk, on all cases: Spearman rank correlation and the median ratio model / expert
  * Case table with every disagreement marked

The two analysis sets are fixed by the design of the cases (run_expert_validation.py), not by the answers.

Output: tests/expert_validation/expert_comparison.md
Run:    python tests/expert_validation/analyze_expert_validation.py   (or: make expert-analyze)
"""
import csv
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).parent
ANSWERS = HERE / "expert_answers.csv"
KEY = HERE / "model_answer_key.json"
OUT = HERE / "expert_comparison.md"
YES = {"E", "EVET", "Y", "YES", "1"}
NO = {"H", "HAYIR", "HAYIR.", "N", "NO", "0"}


def weighted_kappa(a, b, k=3):
    """Linearly weighted Cohen's kappa (ordered categories 0..k-1)."""
    n = len(a)
    if n == 0:
        return float("nan")
    obs = [[0] * k for _ in range(k)]
    for x, y in zip(a, b):
        obs[x][y] += 1
    ra = [sum(obs[i]) / n for i in range(k)]
    rb = [sum(obs[i][j] for i in range(k)) / n for j in range(k)]
    w = [[abs(i - j) / (k - 1) for j in range(k)] for i in range(k)]
    po = sum(w[i][j] * obs[i][j] / n for i in range(k) for j in range(k))
    pe = sum(w[i][j] * ra[i] * rb[j] for i in range(k) for j in range(k))
    return float("nan") if pe == 0 else 1 - po / pe


def kappa_interval(a, b, k=3, n_boot=5000, seed=20261129):
    """95 % percentile bootstrap interval for the weighted kappa (cases resampled with replacement)."""
    import random
    rng, n, ks = random.Random(seed), len(a), []
    if n < 3:
        return float("nan"), float("nan")
    for _ in range(n_boot):
        idx = [rng.randrange(n) for _ in range(n)]
        v = weighted_kappa([a[i] for i in idx], [b[i] for i in idx], k)
        if v == v:
            ks.append(v)
    ks.sort()
    return (ks[int(0.025 * len(ks))], ks[int(0.975 * len(ks)) - 1]) if ks else (float("nan"), float("nan"))


def _ranks(v):
    order = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(v):
        j = i
        while j + 1 < len(v) and v[order[j + 1]] == v[order[i]]:
            j += 1
        for t in range(i, j + 1):
            r[order[t]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(x, y):
    if len(x) < 3:
        return float("nan")
    rx, ry = _ranks(x), _ranks(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return float("nan") if den == 0 else num / den


def median(v):
    v = sorted(v)
    n = len(v)
    return float("nan") if n == 0 else (v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2)


def main():
    if not KEY.exists():
        sys.exit("Generate the answer key first: make expert")
    key = {r["id"]: r for r in json.loads(KEY.read_text(encoding="utf-8"))}
    exp = {}
    with open(ANSWERS, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            scr = (row.get("expert_screening") or "").strip().upper()
            adv = (row.get("expert_symptom_advice") or "").strip()
            pct = (row.get("expert_risk_6y_pct") or "").strip().replace(",", ".").replace("%", "")
            if scr and scr not in YES | NO:
                sys.exit(f"{row['id']}: expert_screening must be E or H, not {scr!r}")
            if adv and adv not in ("0", "1", "2"):
                sys.exit(f"{row['id']}: expert_symptom_advice must be 0, 1 or 2, not {adv!r}")
            if scr or adv or pct:
                exp[row["id"].strip()] = {"scr": (scr in YES) if scr else None, "adv": int(adv) if adv else None,
                                          "pct": float(pct) if pct else None, "note": (row.get("note") or "").strip()}
    if not exp:
        sys.exit(f"{ANSWERS.name} is empty; enter the expert's answers "
                 "(id, expert_risk_6y_pct, expert_screening E/H, expert_symptom_advice 0/1/2, note).")

    ids = [i for i in key if i in exp]
    f2 = lambda x: "–" if x != x else f"{x:.2f}"
    pc = lambda x: "–" if x != x else f"{x*100:.0f} %"
    ci = lambda lo_hi: f"({f2(lo_hi[0])} to {f2(lo_hi[1])})"
    lst = lambda v: f"{len(v)} ({', '.join(v)})" if v else "0"
    res = {}
    for m in ("v2", "v3"):
        s_ids = [i for i in ids if not key[i]["symptomatic"] and exp[i]["scr"] is not None]
        es, ms = [int(exp[i]["scr"]) for i in s_ids], [int(key[i][f"{m}_screen"]) for i in s_ids]
        a_ids = [i for i in ids if key[i]["symptomatic"] and exp[i]["adv"] is not None]
        ea, ma = [exp[i]["adv"] for i in a_ids], [key[i][f"{m}_symptom"] for i in a_ids]
        p_ids = [i for i in ids if exp[i]["pct"] is not None]
        ep = [exp[i]["pct"] for i in p_ids]
        cols = [f"{m}_score"] if m == "v2" else ["v3_6y", "v3_score"]
        frac = lambda xs, ys, ok: sum(ok(x, y) for x, y in zip(xs, ys)) / len(xs) if xs else float("nan")
        res[m] = {
            "n_s": len(s_ids), "s_agree": frac(es, ms, lambda x, y: x == y),
            "s_kappa": weighted_kappa(es, ms, 2), "s_ci": kappa_interval(es, ms, 2),
            "s_model_only": [i for i, x, y in zip(s_ids, es, ms) if y and not x],
            "s_expert_only": [i for i, x, y in zip(s_ids, es, ms) if x and not y],
            "n_a": len(a_ids), "a_exact": frac(ea, ma, lambda x, y: x == y),
            "a_within1": frac(ea, ma, lambda x, y: abs(x - y) <= 1),
            "a_kappa": weighted_kappa(ea, ma, 3), "a_ci": kappa_interval(ea, ma, 3),
            "under": [i for i, x, y in zip(a_ids, ea, ma) if x == 2 and y < 2],
            "over": [i for i, x, y in zip(a_ids, ea, ma) if y == 2 and x < 2],
            "sp": [spearman(ep, [key[i][c] for i in p_ids]) for c in cols],
            "ratio": [median([max(key[i][c], 0.01) / max(exp[i]["pct"], 0.01) for i in p_ids]) for c in cols],
            "n_p": len(p_ids),
        }
    v2, v3 = res["v2"], res["v3"]
    L = ["# Expert validation: expert against model", "",
         f"*{len(ids)} cases. Generated by `make expert-analyze`; do not edit by hand.*", "",
         "## Summary", "",
         "| Measure | v2 | v3.1 |", "| --- | ---: | ---: |",
         f"| **Screening** (cases without symptoms, n = {v3['n_s']}) | | |",
         f"| Agreement | {pc(v2['s_agree'])} | {pc(v3['s_agree'])} |",
         f"| Cohen's kappa, 95 % bootstrap interval | {f2(v2['s_kappa'])} {ci(v2['s_ci'])} | {f2(v3['s_kappa'])} {ci(v3['s_ci'])} |",
         f"| Model recommends screening, expert does not | {lst(v2['s_model_only'])} | {lst(v3['s_model_only'])} |",
         f"| Expert recommends screening, model does not | {lst(v2['s_expert_only'])} | {lst(v3['s_expert_only'])} |",
         f"| **Symptom advice** (cases with symptoms, n = {v3['n_a']}) | | |",
         f"| Exact agreement | {pc(v2['a_exact'])} | {pc(v3['a_exact'])} |",
         f"| At most one step apart | {pc(v2['a_within1'])} | {pc(v3['a_within1'])} |",
         f"| Weighted kappa, 95 % bootstrap interval | {f2(v2['a_kappa'])} {ci(v2['a_ci'])} | {f2(v3['a_kappa'])} {ci(v3['a_ci'])} |",
         f"| Under-triage: expert prompt assessment, model less | {lst(v2['under'])} | {lst(v3['under'])} |",
         f"| Over-triage: model prompt assessment, expert less | {lst(v2['over'])} | {lst(v3['over'])} |",
         f"| **6-year risk** (all cases, n = {v3['n_p']}) | | |",
         f"| Spearman ρ | {f2(v2['sp'][0])} | {f2(v3['sp'][0])} (6-year layer), {f2(v3['sp'][1])} (full score) |",
         f"| Median ratio model / expert | {f2(v2['ratio'][0])} | {f2(v3['ratio'][0])} (6-year layer), {f2(v3['ratio'][1])} (full score) |",
         "",
         "*Reading kappa (Landis and Koch): below 0.20 slight, 0.21–0.40 fair, 0.41–0.60 moderate, 0.61–0.80 "
         "substantial, above 0.80 almost perfect. With this number of cases and one expert the intervals are wide and "
         "the results are indicative only. Under-triage is the safety-relevant disagreement. The v2 columns map a "
         "single banded score onto the two questions and are an approximation.*",
         "", "## By case", "",
         "Screening: E yes, H no. Symptom advice: 0 nothing, 1 family physician if persistent, 2 prompt assessment. "
         "A cross marks a scored answer on which v3.1 and the expert differ; answers in parentheses are not scored "
         "(screening for a person with symptoms, symptom advice for a person without).", "",
         "| # | What the case tests | Expert % | v3 6y % / full % | Screening: expert / v3 | Symptoms: expert / v3 | v2 %, screening, symptoms | Note |",
         "| --- | --- | ---: | ---: | :---: | :---: | --- | --- |"]
    eh = lambda b: "–" if b is None else ("E" if b else "H")
    for i in ids:
        e, k = exp[i], key[i]
        ep = "–" if e["pct"] is None else f"{e['pct']:g}"
        adv = "–" if e["adv"] is None else str(e["adv"])
        if k["symptomatic"]:
            scr = f"({eh(e['scr'])} / {eh(k['v3_screen'])})"
            sym = f"{adv} / {k['v3_symptom']}" + (" ✗" if e["adv"] is not None and e["adv"] != k["v3_symptom"] else "")
        else:
            scr = f"{eh(e['scr'])} / {eh(k['v3_screen'])}" + (" ✗" if e["scr"] is not None and e["scr"] != k["v3_screen"] else "")
            sym = f"({adv} / {k['v3_symptom']})"
        L.append(f"| {i} | {k.get('purpose_en', '')} | {ep} | {k['v3_6y']:.2f} / {k['v3_score']:.2f} | {scr} | {sym} | "
                 f"{k['v2_score']:.1f}, {eh(k['v2_screen'])}, {k['v2_symptom']} | {e['note']} |")
    OUT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L[:24]))
    print(f"\nReport: {OUT}")


if __name__ == "__main__":
    main()
