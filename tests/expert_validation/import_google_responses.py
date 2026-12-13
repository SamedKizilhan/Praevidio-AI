# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Praevidio AI — read the answers of the Google Form
===================================================
Turns the file downloaded from the Google Form ("Yanıtlar" → "Yanıtları indir (.csv)") into the files the
analysis reads. Every respondent becomes one expert, numbered in the order of submission (E1, E2, …).

  expert_answers.csv            expert, case, risk range (1–6), screening (E/H), symptom advice (0/1/2), note
  expert_part2.csv              specialty, years, institution and the answers to Part 2, one row per expert
  expert_roles.csv              who each rater is: specialist (chest physician), resident (in chest diseases) or
                                other (another specialty). A new rater gets a guess from what they wrote about
                                themselves; CHECK IT, the analysis reports the roles separately. Rows already in
                                the file are never changed.
  expert_acknowledgements.txt   names of the experts who agreed to be named (not committed)

The downloaded file itself holds names and must not be committed; keep it outside the repository or under
the ignored name tests/expert_validation/responses*.csv.

Run:  python tests/expert_validation/import_google_responses.py <downloaded .csv or .zip> [--append | --replace]
      (or: make expert-import F=<downloaded file>)
  --append   add these experts after the ones already in expert_answers.csv (e.g. a form returned on paper)
  --replace  discard the answers already in expert_answers.csv
"""
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import form_content as C
from make_google_form import part2_items, symptom_options

ANSWERS = HERE / "expert_answers.csv"
PART2 = HERE / "expert_part2.csv"
NAMES = HERE / "expert_acknowledgements.txt"
ROLES = HERE / "expert_roles.csv"
RESIDENT_WORDS = ("asistan", "araştırma görevlisi", "arş. gör", "uzmanlık öğrencisi", "ihtisas", "resident")
ANSWER_COLUMNS = ["expert", "id", "expert_risk_band", "expert_screening", "expert_symptom_advice", "note"]


def _norm(s: str) -> str:
    return " ".join((s or "").replace(" ", " ").split())


def parse_band(text: str):
    t = _norm(text)
    for code, pct, _ in C.RISK_BANDS:
        if t == _norm(C.band_label(code)) or t.startswith(_norm(pct) + " ("):
            return code
    return None


def parse_screening(text: str):
    return {"evet": "E", "hayır": "H"}.get(_norm(text).lower())


def parse_symptoms(text: str):
    t = _norm(text)
    return int(t[0]) if t[:1] in ("0", "1", "2") and t in [_norm(o) for o in symptom_options()] else None


def read_responses(path: Path, case_ids: list) -> list:
    """One dict per respondent: {"answers": {case: {...}}, "about": {...}, "part2": {...}, "consent", "name"}."""
    if path.suffix.lower() == ".zip":            # Google delivers the CSV inside a zip archive
        import io
        import zipfile
        with zipfile.ZipFile(path) as z:
            inner = next((n for n in z.namelist() if n.lower().endswith(".csv")), None)
            if inner is None:
                sys.exit(f"{path}: no CSV file inside the archive")
            rows = list(csv.reader(io.StringIO(z.read(inner).decode("utf-8-sig"), newline="")))
    else:
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
    if len(rows) < 2:
        sys.exit(f"{path}: no answers in the file")
    col = {_norm(h): i for i, h in enumerate(rows[0])}

    def need(title):
        if _norm(title) not in col:
            sys.exit(f"{path}: column not found: {title!r}. Was the form built from the current google_form.gs?")
        return col[_norm(title)]
    get = lambda row, title: _norm(row[need(title)]) if need(title) < len(row) else ""
    about = [lbl for lbl, _ in C.HEADER_FIELDS if lbl != "Tarih"] + [C.INSTITUTION[0]]
    part2 = [q["title"] for q in part2_items()]
    out = []
    for n, row in enumerate(rows[1:], 1):
        answers = {}
        for cid in case_ids:
            band = parse_band(get(row, C.GF_Q_RISK.format(id=cid)))
            scr = parse_screening(get(row, C.GF_Q_SCREENING.format(id=cid)))
            adv = parse_symptoms(get(row, C.GF_Q_SYMPTOMS.format(id=cid)))
            if None in (band, scr, adv):
                sys.exit(f"{path}: respondent {n}, case {cid}: an answer is missing or not one of the form's options")
            answers[cid] = {"band": band, "scr": scr, "adv": adv, "note": get(row, C.GF_Q_NOTE.format(id=cid))}
        out.append({"answers": answers, "submitted": _norm(row[0]),
                    "about": {t: get(row, t) for t in about}, "part2": {t: get(row, t) for t in part2},
                    "consent": get(row, C.CONSENT.rstrip(":")), "name": get(row, C.NAME_FIELD)})
    return out


def guess_role(about: dict) -> str:
    """A first guess from the "about you" answers; the person who runs the import confirms it in expert_roles.csv."""
    text = " ".join(about.values()).replace("İ", "i").replace("I", "ı").lower()
    if any(w in text for w in RESIDENT_WORDS):
        return "resident"
    return "specialist" if "göğüs" in text else "other"


def update_roles(guesses: dict) -> dict:
    """Adds the new raters to expert_roles.csv and returns {expert: (role, is_new)}; known raters keep their role."""
    known = {}
    if ROLES.exists():
        with open(ROLES, encoding="utf-8", newline="") as f:
            known = {(r.get("expert") or "").strip(): (r.get("role") or "").strip() for r in csv.DictReader(f)}
    out = {e: (known[e], False) if known.get(e) else (g, True) for e, g in guesses.items()}
    merged = {**known, **{e: role for e, (role, _) in out.items()}}
    with open(ROLES, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["expert", "role"])
        w.writerows(sorted(merged.items(), key=lambda kv: (len(kv[0]), kv[0])))
    return out


def existing_answers() -> list:
    if not ANSWERS.exists():
        return []
    with open(ANSWERS, encoding="utf-8", newline="") as f:
        return [r for r in csv.DictReader(f)
                if any((r.get(k) or "").strip() for k in ANSWER_COLUMNS[2:])]


def main(argv):
    flags = {a for a in argv if a.startswith("--")}
    files = [a for a in argv if not a.startswith("--")]
    if len(files) != 1 or flags - {"--append", "--replace"}:
        sys.exit(__doc__)
    case_ids = [c["id"] for c in json.loads((HERE / "scenarios.json").read_text(encoding="utf-8"))["scenarios"]]
    responses = read_responses(Path(files[0]).expanduser(), case_ids)
    kept = existing_answers()
    if kept and not flags:
        sys.exit(f"{ANSWERS.name} already holds answers. Use --append to add these experts after them, "
                 "or --replace to discard them.")
    if "--replace" in flags:
        kept = []
    kept_part2 = []
    if kept and PART2.exists():
        with open(PART2, encoding="utf-8", newline="") as f:
            kept_part2 = list(csv.DictReader(f))
    first = 1 + max([int(r["expert"][1:]) for r in kept if (r.get("expert") or "")[1:].isdigit()] or [0])

    rows, part2_rows, names, guesses = list(kept), list(kept_part2), [], {}
    for k, r in enumerate(responses, first):
        eid = f"E{k}"
        guesses[eid] = guess_role(r["about"])
        rows += [{"expert": eid, "id": cid, "expert_risk_band": a["band"], "expert_screening": a["scr"],
                  "expert_symptom_advice": a["adv"], "note": a["note"]} for cid, a in r["answers"].items()]
        part2_rows.append({"expert": eid, "submitted": r["submitted"].split(" ")[0], **r["about"], **r["part2"],
                           "consent_to_be_named": r["consent"]})
        if r["consent"].lower() == "evet" and r["name"]:
            names.append(f"{eid}: {r['name']}")
    with open(ANSWERS, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=ANSWER_COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows({c: r.get(c, "") for c in ANSWER_COLUMNS} for r in rows)
    fields = []
    for r in part2_rows:
        fields += [c for c in r if c not in fields]
    with open(PART2, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(part2_rows)
    if names:
        with open(NAMES, "a" if "--append" in flags else "w", encoding="utf-8") as f:
            f.write("\n".join(names) + "\n")
    print(f"{len(responses)} expert(s) read: E{first}" + (f"–E{first + len(responses) - 1}" if len(responses) > 1 else ""))
    print(f"{ANSWERS.name}, {PART2.name}" + (f", {NAMES.name} (not committed)" if names else ""))
    roles = update_roles(guesses)
    print(f"Roles ({ROLES.name}): " + ", ".join(f"{e} {role}" + (" [guessed, check]" if new else "")
                                               for e, (role, new) in roles.items()))
    print("Next: make expert-analyze")


if __name__ == "__main__":
    main(sys.argv[1:])
