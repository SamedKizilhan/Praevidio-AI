# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Expert validation at a distance (7 December 2026): the form as a Google Form, the risk asked as a range,
answers of several experts read back and compared with the model. No model is loaded here; the tests use
the committed answer key.
"""
import csv
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EV = ROOT / "tests" / "expert_validation"
sys.path.insert(0, str(EV))
import analyze_expert_validation as analysis  # noqa: E402
import form_content as C  # noqa: E402
import import_google_responses as importer  # noqa: E402
import make_google_form as gform  # noqa: E402

CASES = json.loads((EV / "scenarios.json").read_text(encoding="utf-8"))["scenarios"]
KEY = json.loads((EV / "model_answer_key.json").read_text(encoding="utf-8"))


def test_risk_ranges():
    assert [C.risk_band(x) for x in (0, 0.49, 0.5, 1.49, 1.5, 2.99, 3, 4.99, 5, 9.99, 10, 60)] == [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6]
    assert C.band_label(1) == "%0,5'ten az (1.000 kişide 5'ten az)" and C.band_label(4) == "%3 – %5 (1.000 kişide 30–50)"
    assert {1.5, 5.0} <= set(C.RISK_BAND_EDGES)                     # the model's two band limits are range limits
    assert len({C.risk_band(r["v3_6y"]) for r in KEY}) >= 4         # the twenty cases spread over the ranges


def test_google_form_has_every_case_and_no_model_result():
    data = gform.form_data(CASES)
    assert [c["vignette"] for c in data["cases"]] == [c["vignette"] for c in CASES]
    assert len(data["bands"]) == 6 and data["screening"] == ["Evet", "Hayır"] and len(data["symptoms"]) == 3
    titles = [t for c in data["cases"] for t in (c["risk"], c["screening"], c["symptoms"], c["note"])]
    titles += [q["title"] for q in data["part2"]["items"]] + [data["consent"]["title"], data["name"]]
    assert len(titles) == len(set(titles))                          # titles are the column names of the answers
    text = json.dumps(data, ensure_ascii=False)
    for c in CASES:                                                 # nothing that describes what a case tests
        assert c["purpose_en"] not in text and c["summary_en"] not in text
    assert "model_answer" not in text and "v3" not in text


def test_committed_script_is_current(tmp_path):
    fresh = gform.write_script(CASES, tmp_path / "google_form.gs")
    assert fresh.read_text(encoding="utf-8") == (EV / "google_form.gs").read_text(encoding="utf-8"), "run: make expert"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_script_builds_the_form(tmp_path):
    """Runs google_form.gs against a stand-in for Google's FormApp and counts what it creates."""
    harness = r"""
const fs = require('fs'); const items = []; const log = [];
function item(kind) { const o = {kind, required: false}; const px = new Proxy({}, {get: (t, p) => (...a) => {
  if (p === 'setTitle') o.title = a[0]; if (p === 'setChoiceValues') o.choices = a[0]; if (p === 'setRequired') o.required = a[0];
  return px; }}); items.push(o); return px; }
const form = {setDescription() { return this; }, setProgressBar() { throw new Error('unavailable'); }, setConfirmationMessage() {},
  setAllowResponseEdits() {}, setCollectEmail() {}, isPublished() { return true; }, getPublishedUrl() { return 'URL-SEND'; },
  getEditUrl() { return 'URL-EDIT'; }, addSectionHeaderItem: () => item('header'), addTextItem: () => item('text'),
  addMultipleChoiceItem: () => item('choice'), addPageBreakItem: () => item('page'), addParagraphTextItem: () => item('paragraph')};
const FormApp = {create() { return form; }}; const Logger = {log(x) { log.push(String(x)); }};
eval(fs.readFileSync(process.argv[2], 'utf8') + '; createForm();');
console.log(JSON.stringify({pages: items.filter(i => i.kind === 'page').length,
  required: items.filter(i => i.required).length, six: items.filter(i => i.choices && i.choices.length === 6).length, log}));
"""
    (tmp_path / "harness.js").write_text(harness, encoding="utf-8")
    out = subprocess.run(["node", str(tmp_path / "harness.js"), str(EV / "google_form.gs")], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["pages"] == 22 and got["six"] == 20                  # how-to page, twenty cases, Part 2
    assert got["required"] == 3 + 3 * 20                            # about the expert + three answers per case
    assert any("URL-SEND" in x for x in got["log"]) and any("Atlanan ayar" in x for x in got["log"])   # a failing setting is skipped


def _responses(path: Path, experts: list) -> Path:
    """A file as Google delivers it. experts: (answer(case) -> (range, screening, advice), consent, name)."""
    head = ["Zaman damgası", "Uzmanlık alanı", "Uzmanlıkta kaçıncı yılınız", "Kurum"]
    for r in KEY:
        head += [t.format(id=r["id"]) for t in (C.GF_Q_RISK, C.GF_Q_SCREENING, C.GF_Q_SYMPTOMS, C.GF_Q_NOTE)]
    part2 = [q["title"] for q in gform.part2_items()]
    head += part2 + [C.CONSENT.rstrip(":"), C.NAME_FIELD]
    rows = [head]
    for n, (answer, consent, name) in enumerate(experts, 1):
        row = [f"2026/12/1{n} 10:00:00", "Göğüs hastalıkları", str(4 * n), C.INSTITUTION[1][0]]
        for r in KEY:
            band, scr, adv = answer(r)
            row += [C.band_label(band), "Evet" if scr else "Hayır", gform.symptom_options()[adv],
                    "akciğer grafisi isterdim" if r["id"] == "V3" else ""]
        rows.append(row + ["x"] * len(part2) + [consent, name])
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)
    return path


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    for mod, names in ((importer, ("ANSWERS", "PART2", "NAMES", "ROLES")), (analysis, ("ANSWERS", "OUT", "ROLES"))):
        for name in names:
            monkeypatch.setattr(mod, name, tmp_path / getattr(mod, name).name)
    return tmp_path


as_model = lambda r: (C.risk_band(r["v3_6y"]), r["v3_screen"], r["v3_symptom"])
cautious = lambda r: (min(6, C.risk_band(r["v3_6y"]) + 1), True, 2 if r["symptomatic"] else 0)


def test_import_and_analysis_with_two_experts(workdir, capsys):
    src = _responses(workdir / "responses.csv", [(as_model, "Evet", "Dr. Bir"), (cautious, "Hayır", "Dr. İki")])
    importer.main([str(src)])
    rows = list(csv.DictReader(open(importer.ANSWERS, encoding="utf-8")))
    assert len(rows) == 40 and {r["expert"] for r in rows} == {"E1", "E2"}
    assert rows[2] == {"expert": "E1", "id": "V3", "expert_risk_band": str(C.risk_band(KEY[2]["v3_6y"])),
                       "expert_screening": "E" if KEY[2]["v3_screen"] else "H",
                       "expert_symptom_advice": str(KEY[2]["v3_symptom"]), "note": "akciğer grafisi isterdim"}
    assert importer.NAMES.read_text(encoding="utf-8") == "E1: Dr. Bir\n"            # only with consent
    assert "Dr." not in importer.ANSWERS.read_text(encoding="utf-8") + importer.PART2.read_text(encoding="utf-8")

    analysis.main()
    report = analysis.OUT.read_text(encoding="utf-8")
    assert importer.ROLES.read_text(encoding="utf-8").split() == ["expert,role", "E1,specialist", "E2,specialist"]
    assert "| Measure | Target | E1 (specialist) | E2 (specialist) | Specialists |" in report
    assert "**Primary result: the consensus of the chest physicians.**" in report
    assert "## Agreement between the raters" in report and "| Measure | Chest physicians (1 pair) |" in report
    assert "| **Targets met** | 5 of 5 | **5 of 5** |" in report                   # E1 answered exactly as the model
    experts = analysis.read_answers(importer.ANSWERS)
    key = {r["id"]: r for r in KEY}
    e1, e2 = (analysis.evaluate(experts[e], key, "v3") for e in ("E1", "E2"))
    assert e1["met"] == 5 and e1["sp"][0] > 0.9 and e1["b_exact"] == 1
    n_low = sum(r["symptomatic"] and r["v3_symptom"] == 1 for r in KEY)
    assert len(e2["under"]) == n_low == 3 and e2["a_exact"] == 0.7 and e2["b_diff"] == -1    # model below the cautious expert
    both = analysis.evaluate(analysis.consensus(experts, list(key)), key, "v3")
    assert both["under"] == e2["under"]                                             # a tie goes to the more cautious answer
    assert "- **V3, E1 (specialist):** akciğer grafisi isterdim" in report


def test_import_protects_existing_answers_and_reads_the_zip(workdir):
    src = _responses(workdir / "responses.csv", [(as_model, "Hayır", "")])
    with zipfile.ZipFile(workdir / "responses.zip", "w") as z:
        z.write(src, "Uzman Formu.csv")
    importer.main([str(workdir / "responses.zip")])
    assert not importer.NAMES.exists()
    with pytest.raises(SystemExit, match="already holds answers"):
        importer.main([str(src)])
    importer.main([str(src), "--append"])
    assert {r["expert"] for r in csv.DictReader(open(importer.ANSWERS, encoding="utf-8"))} == {"E1", "E2"}
    importer.main([str(src), "--replace"])
    assert {r["expert"] for r in csv.DictReader(open(importer.ANSWERS, encoding="utf-8"))} == {"E1"}


def test_import_rejects_a_form_with_other_questions(workdir):
    bad = workdir / "old.csv"
    bad.write_text("Zaman damgası,Uzmanlık alanı\n2026/12/11,Göğüs\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="column not found"):
        importer.main([str(bad)])


def test_empty_template_is_not_analysed(workdir):
    analysis.ANSWERS.write_text("expert,id,expert_risk_band,expert_screening,expert_symptom_advice,note\n"
                                + "".join(f"E1,{r['id']},,,,\n" for r in KEY), encoding="utf-8")
    assert analysis.read_answers(analysis.ANSWERS) == {}
    with pytest.raises(SystemExit, match="is empty"):
        analysis.main()


def _about(path: Path, edits: dict) -> None:
    """Rewrites the "about you" answers of the respondents in a downloaded file: {row: {column title: value}}."""
    rows = list(csv.reader(open(path, encoding="utf-8-sig", newline="")))
    for n, changes in edits.items():
        for title, value in changes.items():
            rows[n][rows[0].index(title)] = value
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)


def test_a_resident_is_reported_apart_from_the_chest_physicians(workdir):
    """13 December 2026: a resident filled in the form. The primary result stays with the chest physicians."""
    src = _responses(workdir / "responses.csv", [(as_model, "Hayır", ""), (cautious, "Hayır", ""), (cautious, "Hayır", "")])
    _about(src, {2: {"Uzmanlıkta kaçıncı yılınız": "asistan, 2. yıl"}, 3: {"Uzmanlık alanı": "İç hastalıkları"}})
    importer.main([str(src)])
    assert importer.ROLES.read_text(encoding="utf-8").split() == ["expert,role", "E1,specialist", "E2,resident", "E3,other"]
    analysis.main()
    report = analysis.OUT.read_text(encoding="utf-8")
    assert "*3 raters (1 chest physician, 1 resident in chest diseases, 1 physician of another specialty), 20 cases." in report
    assert "| Measure | Target | E1 (specialist) | E2 (resident) | E3 (other specialty) | All raters |" in report
    assert "**Primary result: the one chest physician, E1.**" in report and "| Specialists |" not in report
    assert "*Against the one chest physician, E1:" in report and "| Measure | All raters (3 pairs) |" in report
    # the primary column is untouched by the two cautious raters; the pooled one is not
    experts, key = analysis.read_answers(importer.ANSWERS), {r["id"]: r for r in KEY}
    assert analysis.evaluate(experts["E1"], key, "v3")["met"] == 5
    assert len(analysis.evaluate(analysis.consensus(experts, list(key)), key, "v3")["under"]) == 3


def test_a_role_set_by_hand_survives_a_new_import_and_a_missing_role_stops_the_analysis(workdir):
    src = _responses(workdir / "responses.csv", [(as_model, "Hayır", ""), (cautious, "Hayır", "")])
    importer.ROLES.write_text("expert,role\nE1,specialist\nE2,resident\n", encoding="utf-8")   # E2 wrote only "2"
    importer.main([str(src)])
    assert importer.ROLES.read_text(encoding="utf-8").split() == ["expert,role", "E1,specialist", "E2,resident"]
    importer.main([str(src), "--replace"])
    assert "E2,resident" in importer.ROLES.read_text(encoding="utf-8")
    analysis.main()
    report = analysis.OUT.read_text(encoding="utf-8")
    assert "| E1 (specialist) | E2 (resident) | All raters |" in report and "| Measure | All raters (1 pair) |" in report
    analysis.ROLES.write_text("expert,role\nE1,specialist\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="give E2 one of the roles"):
        analysis.main()
