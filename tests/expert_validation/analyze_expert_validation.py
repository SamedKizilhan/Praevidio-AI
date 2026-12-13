# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Praevidio AI — expert validation analysis
==========================================
Compares expert_answers.csv with model_answer_key.json (v2 and v3). For every case an expert gives the range
the 6-year risk falls into (1–6, form_content.RISK_BANDS), a screening answer (yes / no) and a symptom advice
(0 nothing, 1 family physician if the symptoms persist, 2 prompt assessment). One or several experts.

Who answered is recorded in expert_roles.csv: a chest physician ("specialist"), a resident in chest diseases
("resident") or a physician of another specialty ("other"). The primary result is that of the chest physicians;
the other raters are reported next to them and never counted as chest physicians (README.md, 13 December 2026).

For each rater, for the consensus of the chest physicians when there are two or more, and for the consensus of
all raters when they are not all chest physicians:

  * Screening, on the cases without symptoms: agreement, Cohen's kappa with a bootstrap interval,
    and the two kinds of disagreement (model yes / expert no, model no / expert yes)
  * Symptom advice, on the cases with symptoms: under-triage (expert 2, model 0 or 1), at most one step
    apart, exact agreement, linearly weighted kappa with a bootstrap interval, over-triage (model 2, expert less)
  * Risk, on all cases: Spearman rank correlation between the expert's range and the model's risk; how
    often the model's risk falls into the expert's range or the one next to it
  * The pre-specified targets (README.md) next to each measure

Consensus: the majority answer for screening and the median for the symptom advice and the risk range; a
tie goes to the more cautious answer (screening yes, the higher advice, the higher range). With two or more
raters the report also shows how far they agree with each other, which is the yardstick for how far a model
can be expected to agree with any one of them.

The two analysis sets are fixed by the design of the cases (run_expert_validation.py), not by the answers.

Output: tests/expert_validation/expert_comparison.md
Run:    python tests/expert_validation/analyze_expert_validation.py   (or: make expert-analyze)
"""
import csv
import json
import math
import sys
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import form_content as C

ANSWERS = HERE / "expert_answers.csv"
ROLES = HERE / "expert_roles.csv"
# role -> (label in the tables, plural used in the text)
ROLE_NAMES = {"specialist": ("specialist", "chest physicians"), "resident": ("resident", "residents in chest diseases"),
              "other": ("other specialty", "physicians of another specialty")}
SPECIALISTS, ALL_RATERS = "Specialists", "All raters"
KEY = HERE / "model_answer_key.json"
OUT = HERE / "expert_comparison.md"
YES = {"E", "EVET", "Y", "YES", "1"}
NO = {"H", "HAYIR", "HAYIR.", "N", "NO", "0"}
N_BANDS = len(C.RISK_BANDS)
_E = [f"{e:g}" for e in C.RISK_BAND_EDGES]
RANGES_EN = ", ".join([f"1 below {_E[0]} %"] + [f"{i + 2} {a}–{b} %" for i, (a, b) in enumerate(zip(_E, _E[1:]))]
                      + [f"{N_BANDS} above {_E[-1]} %"])
# pre-specified targets (README.md, 3 December 2026): (key in the result, what must hold)
TARGETS = {"under": lambda r: len(r["under"]) == 0, "a_within1": lambda r: r["a_within1"] >= 0.9,
           "a_exact": lambda r: r["a_exact"] >= 0.7, "s_agree": lambda r: r["s_agree"] >= 0.8,
           "sp": lambda r: r["sp"][0] >= 0.60}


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


def upper_median(v):
    """Median of ordered categories; with an even number of answers the higher of the two middle ones."""
    v = sorted(v)
    return v[len(v) // 2]


def read_answers(path: Path) -> dict:
    """{expert: {case: {"scr": bool | None, "adv": 0..2 | None, "band": 1..6 | None, "note": str}}}"""
    experts = {}
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            cid = (row.get("id") or "").strip()
            eid = (row.get("expert") or "E1").strip() or "E1"
            scr = (row.get("expert_screening") or "").strip().upper()
            adv = (row.get("expert_symptom_advice") or "").strip()
            band = (row.get("expert_risk_band") or "").strip()
            if scr and scr not in YES | NO:
                sys.exit(f"{eid} {cid}: expert_screening must be E or H, not {scr!r}")
            if adv and adv not in ("0", "1", "2"):
                sys.exit(f"{eid} {cid}: expert_symptom_advice must be 0, 1 or 2, not {adv!r}")
            if band and band not in [str(c) for c, _, _ in C.RISK_BANDS]:
                sys.exit(f"{eid} {cid}: expert_risk_band must be a number from 1 to {N_BANDS}, not {band!r}")
            if scr or adv or band:
                experts.setdefault(eid, {})[cid] = {
                    "scr": (scr in YES) if scr else None, "adv": int(adv) if adv else None,
                    "band": int(band) if band else None, "note": (row.get("note") or "").strip()}
    return experts


def read_roles(path: Path, experts) -> dict:
    """{expert: role}. Without the file every rater is taken to be a chest physician (the original protocol);
    with it, every rater must have a row, so that nobody is counted as a specialist by omission."""
    if not path.exists():
        return {e: "specialist" for e in experts}
    with open(path, encoding="utf-8", newline="") as f:
        roles = {(r.get("expert") or "").strip(): (r.get("role") or "").strip().lower() for r in csv.DictReader(f)}
    for e in experts:
        if roles.get(e) not in ROLE_NAMES:
            sys.exit(f"{path.name}: give {e} one of the roles {', '.join(ROLE_NAMES)} (found {roles.get(e)!r})")
    return {e: roles[e] for e in experts}


def consensus(experts: dict, ids: list) -> dict:
    out = {}
    for i in ids:
        got = [e[i] for e in experts.values() if i in e]
        scr = [a["scr"] for a in got if a["scr"] is not None]
        adv = [a["adv"] for a in got if a["adv"] is not None]
        band = [a["band"] for a in got if a["band"] is not None]
        out[i] = {"scr": (2 * sum(scr) >= len(scr)) if scr else None,          # a tie counts as yes
                  "adv": upper_median(adv) if adv else None, "band": upper_median(band) if band else None, "note": ""}
    return out


def evaluate(exp: dict, key: dict, m: str) -> dict:
    """One expert (or the consensus) against one model ("v2" or "v3")."""
    ids = [i for i in key if i in exp]
    s_ids = [i for i in ids if not key[i]["symptomatic"] and exp[i]["scr"] is not None]
    es, ms = [int(exp[i]["scr"]) for i in s_ids], [int(key[i][f"{m}_screen"]) for i in s_ids]
    a_ids = [i for i in ids if key[i]["symptomatic"] and exp[i]["adv"] is not None]
    ea, ma = [exp[i]["adv"] for i in a_ids], [key[i][f"{m}_symptom"] for i in a_ids]
    p_ids = [i for i in ids if exp[i]["band"] is not None]
    eb = [exp[i]["band"] for i in p_ids]
    cols = ["v2_score"] if m == "v2" else ["v3_6y", "v3_score"]
    mb = [C.risk_band(key[i][cols[0]]) for i in p_ids]
    frac = lambda xs, ys, ok: sum(ok(x, y) for x, y in zip(xs, ys)) / len(xs) if xs else float("nan")
    r = {
        "n_s": len(s_ids), "s_agree": frac(es, ms, lambda x, y: x == y),
        "s_kappa": weighted_kappa(es, ms, 2), "s_ci": kappa_interval(es, ms, 2),
        "s_model_only": [i for i, x, y in zip(s_ids, es, ms) if y and not x],
        "s_expert_only": [i for i, x, y in zip(s_ids, es, ms) if x and not y],
        "n_a": len(a_ids), "a_exact": frac(ea, ma, lambda x, y: x == y),
        "a_within1": frac(ea, ma, lambda x, y: abs(x - y) <= 1),
        "a_kappa": weighted_kappa(ea, ma, 3), "a_ci": kappa_interval(ea, ma, 3),
        "under": [i for i, x, y in zip(a_ids, ea, ma) if x == 2 and y < 2],
        "over": [i for i, x, y in zip(a_ids, ea, ma) if y == 2 and x < 2],
        "n_p": len(p_ids), "sp": [spearman(eb, [key[i][c] for i in p_ids]) for c in cols],
        "b_exact": frac(eb, mb, lambda x, y: x == y), "b_within1": frac(eb, mb, lambda x, y: abs(x - y) <= 1),
        "b_diff": median([y - x for x, y in zip(eb, mb)]),
    }
    r["met"] = sum(bool(ok(r)) for ok in TARGETS.values())
    return r


def between_experts(experts: dict, key: dict) -> dict:
    """Mean and range, over all pairs of experts, of their agreement with each other."""
    out = {"s_agree": [], "a_exact": [], "a_kappa": [], "sp": []}
    for a, b in combinations(experts.values(), 2):
        ids = [i for i in key if i in a and i in b]
        s = [(int(a[i]["scr"]), int(b[i]["scr"])) for i in ids
             if not key[i]["symptomatic"] and None not in (a[i]["scr"], b[i]["scr"])]
        v = [(a[i]["adv"], b[i]["adv"]) for i in ids if key[i]["symptomatic"] and None not in (a[i]["adv"], b[i]["adv"])]
        r = [(a[i]["band"], b[i]["band"]) for i in ids if None not in (a[i]["band"], b[i]["band"])]
        if s:
            out["s_agree"].append(sum(x == y for x, y in s) / len(s))
        if v:
            out["a_exact"].append(sum(x == y for x, y in v) / len(v))
            out["a_kappa"].append(weighted_kappa([x for x, _ in v], [y for _, y in v], 3))
        if r:
            out["sp"].append(spearman([x for x, _ in r], [y for _, y in r]))
    return {k: [x for x in v if x == x] for k, v in out.items()}


def main():
    if not KEY.exists():
        sys.exit("Generate the answer key first: make expert")
    key = {r["id"]: r for r in json.loads(KEY.read_text(encoding="utf-8"))}
    experts = read_answers(ANSWERS)
    if not experts:
        sys.exit(f"{ANSWERS.name} is empty; enter the answers (expert, id, expert_risk_band 1–{N_BANDS}, "
                 "expert_screening E/H, expert_symptom_advice 0/1/2, note) or run make expert-import.")
    ids = [i for i in key if any(i in e for e in experts.values())]
    roles = read_roles(ROLES, experts)
    specialists = {e: a for e, a in experts.items() if roles[e] == "specialist"}
    label = {e: f"{e} ({ROLE_NAMES[roles[e]][0]})" for e in experts}
    raters = {label[e]: a for e, a in experts.items()}
    if len(specialists) >= 2:
        raters[SPECIALISTS] = consensus(specialists, ids)
    if len(experts) >= 2 and len(specialists) != len(experts):
        raters[ALL_RATERS] = consensus(experts, ids)
    names = list(raters)
    # the column the primary result is read from: the chest physicians' consensus, or the one chest physician
    if SPECIALISTS in raters:
        head, who = SPECIALISTS, "the consensus of the chest physicians"
    elif len(specialists) == 1:
        head = label[next(iter(specialists))]
        who = f"the one chest physician, {next(iter(specialists))}"
    else:
        head = names[-1]
        who = "the consensus of all raters" if head == ALL_RATERS else f"the one rater, {next(iter(experts))}"

    f2 = lambda x: "–" if x != x else f"{x:.2f}"
    of = lambda share, n: "–" if share != share or not n else f"{round(share * n)} of {n}"
    ci = lambda lo_hi: f"({f2(lo_hi[0])} to {f2(lo_hi[1])})"
    lst = lambda v: f"{len(v)} ({', '.join(v)})" if v else "0"
    eh = lambda b: "–" if b is None else ("E" if b else "H")
    dash = lambda v: "–" if v is None else str(v)

    def table(m: str, targets: bool) -> list:
        res = {n: evaluate(raters[n], key, m) for n in names}
        first = res[names[0]]
        t = (lambda text: f" {text} |") if targets else (lambda text: "")
        row = lambda label, target, cell: f"| {label} |{t(target)} " + " | ".join(cell(res[n]) for n in names) + " |"
        L = ["| Measure |" + t("Target") + " " + " | ".join(names) + " |",
             "| --- |" + t("---") + " " + " | ".join("---:" for _ in names) + " |",
             row(f"**Screening** (cases without symptoms, n = {first['n_s']})", "", lambda r: ""),
             row("Agreement", "at least 8 of 10", lambda r: of(r["s_agree"], r["n_s"])),
             row("Cohen's kappa, 95 % bootstrap interval", "reported", lambda r: f"{f2(r['s_kappa'])} {ci(r['s_ci'])}"),
             row("Model recommends screening, expert does not", "reported", lambda r: lst(r["s_model_only"])),
             row("Expert recommends screening, model does not", "reported", lambda r: lst(r["s_expert_only"])),
             row(f"**Symptom advice** (cases with symptoms, n = {first['n_a']})", "", lambda r: ""),
             row("Under-triage: expert prompt assessment, model less", "0", lambda r: lst(r["under"])),
             row("At most one step apart", "at least 9 of 10", lambda r: of(r["a_within1"], r["n_a"])),
             row("Exact agreement", "at least 7 of 10", lambda r: of(r["a_exact"], r["n_a"])),
             row("Weighted kappa, 95 % bootstrap interval", "reported", lambda r: f"{f2(r['a_kappa'])} {ci(r['a_ci'])}"),
             row("Over-triage: model prompt assessment, expert less", "reported", lambda r: lst(r["over"])),
             row(f"**6-year risk** (all cases, n = {first['n_p']})", "", lambda r: "")]
        if m == "v3":
            L += [row("Spearman ρ, expert's range against the 6-year layer", "0.60 or more", lambda r: f2(r["sp"][0])),
                  row("Spearman ρ, expert's range against the full score", "reported", lambda r: f2(r["sp"][1]))]
        else:
            L += [row("Spearman ρ, expert's range against the score", "", lambda r: f2(r["sp"][0]))]
        L += [row("Model risk falls into the expert's range", "reported", lambda r: of(r["b_exact"], r["n_p"])),
              row("… or into the range next to it", "reported", lambda r: of(r["b_within1"], r["n_p"])),
              row("Median difference in ranges, model minus expert", "reported", lambda r: "–" if r["b_diff"] != r["b_diff"] else ("0" if r["b_diff"] == 0 else f"{r['b_diff']:+g}"))]
        if targets:
            L.append(row("**Targets met**", "5 of 5", lambda r: f"**{r['met']} of {len(TARGETS)}**"))
        return L

    n_exp = len(experts)
    counts = [(sum(r == role for r in roles.values()), ROLE_NAMES[role][1]) for role in ROLE_NAMES]
    mix = ", ".join(f"{n} {plural if n != 1 else plural.replace('physicians', 'physician').replace('residents', 'resident')}"
                    for n, plural in counts if n)
    L = ["# Expert validation: experts against the model", "",
         f"*{n_exp} rater{'s' if n_exp != 1 else ''} ({mix}), {len(ids)} cases. Generated by `make expert-analyze`; "
         "do not edit by hand.*", "",
         f"**Primary result: {who}.** The protocol asks for chest physicians; a rater with another role is reported in "
         "a column of their own and is not counted among them.",
         "", "## Current model (v3.1)", ""] + table("v3", True)
    L += ["",
          "*Targets were fixed before any answer existed (README.md). Under-triage is the safety criterion. Kappa "
          "(Landis and Koch): below 0.20 slight, 0.21–0.40 fair, 0.41–0.60 moderate, 0.61–0.80 substantial, above 0.80 "
          "almost perfect; with ten cases per question the intervals are wide. A negative median difference in ranges "
          "means the model places the risk lower than the expert.*"]
    if SPECIALISTS in raters or ALL_RATERS in raters:
        cols = [c for c in (SPECIALISTS, ALL_RATERS) if c in raters]
        L += ["",
              " and ".join(f"**{c}**" for c in cols) + (" are" if len(cols) > 1 else " is") + " the consensus of "
              + ("those groups" if len(cols) > 1 else "that group") + ": the majority answer for screening and the "
              "median for the symptom advice and the risk range, a tie going to the more cautious answer. With two "
              "raters every disagreement is a tie, so their consensus is the more cautious of the two answers."]
    L += ["", "## Spring model (v2)", "",
          "The spring model gave one score in three bands and no separate advice, so it could not answer the two "
          "questions of the form. To compare it at all, its output is mapped onto them (run_expert_validation.py):", "",
          "- **Screening:** yes when the score is in the moderate or high band or the person meets the USPSTF 2021 "
          "criteria, otherwise no.",
          "- **Symptom advice:** 2 (prompt assessment) when the person has symptoms and the score is in the high band, "
          "otherwise 0 (nothing). The mapping can never produce 1 (family physician if the symptoms persist).", "",
          "This is an approximation, and it shapes two rows of the table. *At most one step apart* means that the "
          "expert's and the model's advice differ by no more than one step; because v2 answers only 0 or 2, every case "
          "in which the expert asks for prompt assessment and v2 says nothing counts as two steps apart. v3.1, in turn, "
          "never answers 0 for a person with symptoms, so it is rarely more than one step from an expert; that row is "
          "the weakest of the targets, and the under-triage row is the one that compares the two models fairly.", ""]
    L += table("v2", False)
    r2, r3 = evaluate(raters[head], key, "v2"), evaluate(raters[head], key, "v3")
    L += ["",
          f"*Against {who}: where prompt assessment was asked for, v2 advised nothing in {lst(r2['under'])} of the "
          f"{r2['n_a']} cases with symptoms, and v3.1 advised the family physician if the symptoms persist in "
          f"{lst(r3['under'])}. Rank correlation of the risk: {f2(r2['sp'][0])} for v2, {f2(r3['sp'][0])} for v3.1. "
          f"Screening agreement: {of(r2['s_agree'], r2['n_s'])} for v2, {of(r3['s_agree'], r3['n_s'])} for v3.1.*"]
    if n_exp >= 2:
        groups = ([("Chest physicians", specialists)] if len(specialists) >= 2 else []) + \
                 ([(ALL_RATERS, experts)] if len(specialists) != n_exp or len(specialists) < 2 else [])
        got = [(name, len(g), between_experts(g, key)) for name, g in groups]
        pairs = lambda n: f"{n * (n - 1) // 2} pair{'s' if n > 2 else ''}"
        rng = lambda v, fmt: "–" if not v else (fmt(v[0]) if len(v) == 1 else f"{fmt(sum(v) / len(v))} ({fmt(min(v))} to {fmt(max(v))})")
        pc = lambda x: f"{x * 100:.0f} %"
        brow = lambda text, k, fmt: f"| {text} | " + " | ".join(rng(b[k], fmt) for _, _, b in got) + " |"
        L += ["", "## Agreement between the raters", "",
              "How far one physician agrees with another on the same cases, without the model: the mean over the pairs "
              "of raters, with the lowest and the highest pair in parentheses when there is more than one pair.", "",
              "| Measure | " + " | ".join(f"{name} ({pairs(n)})" for name, n, _ in got) + " |",
              "| --- | " + " | ".join("---:" for _ in got) + " |",
              brow("Screening: agreement (cases without symptoms)", "s_agree", pc),
              brow("Symptom advice: exact agreement (cases with symptoms)", "a_exact", pc),
              brow("Symptom advice: weighted kappa", "a_kappa", f2),
              brow("Risk range: Spearman ρ (all cases)", "sp", f2)]
    L += ["", "## By case", "",
          "Each cell gives risk range · screening · symptom advice. Ranges: " + RANGES_EN +
          ". Screening: E yes, H no. Symptom advice: 0 nothing, 1 family physician if persistent, 2 prompt assessment. "
          "A cross marks a scored answer that differs from v3.1; screening is scored on the cases without symptoms, "
          "the symptom advice on the cases with symptoms.", "",
          "| # | What the case tests | Symptoms | v3.1 6y % | v3.1 | " + " | ".join(names) + " | v2 |",
          "| --- | --- | :---: | ---: | :---: | " + " | ".join(":---:" for _ in names) + " | :---: |"]
    for i in ids:
        k = key[i]
        cells = []
        for n in names:
            e = raters[n].get(i)
            if e is None:
                cells.append("–")
                continue
            scored = e["adv"] != k["v3_symptom"] if k["symptomatic"] else e["scr"] != k["v3_screen"]
            answered = e["adv"] is not None if k["symptomatic"] else e["scr"] is not None
            cells.append(f"{dash(e['band'])} · {eh(e['scr'])} · {dash(e['adv'])}" + (" ✗" if scored and answered else ""))
        L.append(f"| {i} | {k.get('purpose_en', '')} | {'yes' if k['symptomatic'] else 'no'} | {k['v3_6y']:.2f} | "
                 f"{C.risk_band(k['v3_6y'])} · {eh(k['v3_screen'])} · {k['v3_symptom']} | " + " | ".join(cells) +
                 f" | {C.risk_band(k['v2_score'])} · {eh(k['v2_screen'])} · {k['v2_symptom']} |")
    notes = [(i, n, experts[n][i]["note"]) for i in ids for n in experts if i in experts[n] and experts[n][i]["note"]]
    if notes:
        L += ["", "## Raters' notes", ""] + [f"- **{i}, {label[n]}:** {text}" for i, n, text in notes]
    OUT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L[:27]))
    print(f"\nReport: {OUT}")


if __name__ == "__main__":
    main()
