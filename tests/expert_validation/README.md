# Expert validation: protocol and pre-specified criteria

Chest physicians judge twenty fictional cases without seeing the model output; the answers are then compared
with the risk model. This file fixes the procedure and the success criteria **before any expert answer exists**
(criteria set on 3 December 2026, amended on 7 and 13 December 2026 as listed [below](#amendment-of-7-december-2026)).
Nothing here may be changed once the first answer has arrived; later analyses are reported separately as post hoc.

## Material

| File | Role |
| --- | --- |
| [`scenarios.json`](scenarios.json) | The twenty cases: Turkish text for the expert, the evidence given to the model, what each case tests |
| [`expert_prediction_form.md`](expert_prediction_form.md) | The form given to the expert (Turkish; no model result, no risk band) |
| [`google_form.gs`](google_form.gs) | Builds the same form as a Google Form, for experts who answer remotely |
| [`model_answer_key.md`](model_answer_key.md) | Model results for every case; not shown until the form is complete |
| [`expert_answers.csv`](expert_answers.csv) | The raters' answers: one block of twenty rows per rater (E1, E2, …) |
| [`expert_roles.csv`](expert_roles.csv) | Who each rater is: `specialist` (chest physician), `resident` (in chest diseases) or `other` (another specialty) |
| `expert_part2.csv` | Specialty, years of practice, type of institution and the answers to Part 2; written by `make expert-import` and not committed (with few experts it could identify them; it is reported in aggregate) |
| [`expert_comparison.md`](expert_comparison.md) | The comparison, written by `make expert-analyze` |
| [`posthoc_analysis.py`](posthoc_analysis.py), [`expert_posthoc.md`](expert_posthoc.md) | Post hoc analysis, written by `make expert-posthoc` after the answers were seen: why the model answered as it did where a physician asked for more, and the same cases under other rules and parameters. It does not change the result |

`make expert` regenerates the form in its three renderings (Markdown, printable PDF, Google Form script) and the
answer key, and fails if a case text and its evidence disagree. The text of all three comes from
[`form_content.py`](form_content.py).

**Google Form.** Open [script.google.com](https://script.google.com), start a new project, replace its content with
`google_form.gs` and run `createForm`; the execution log shows the link to send and the link to edit. When the
answers are in, download them from the form (Yanıtlar → Yanıtları indir) and run
`make expert-import F=<downloaded file>`, check the role the import guessed for each new rater in
`expert_roles.csv`, then run `make expert-analyze`. The downloaded file contains names and is not committed; the import numbers the experts in the order of submission and writes the names of those who agreed
to be named to `expert_acknowledgements.txt`, which is not committed either.

## The cases

Ten cases have no symptoms and ten have symptoms; the order on the form is mixed. For each case the expert gives

- (a) the range the 6-year risk of a lung cancer diagnosis falls into: below 0.5 %, 0.5–1.5 %, 1.5–3 %, 3–5 %,
  5–10 % or above 10 %, each also given as a number of people in 1,000,
- (b) whether they would recommend low-dose CT **screening** (yes / no),
- (c) what the **symptoms** call for: 0 nothing, 1 see the family physician if they persist or get worse,
  2 prompt physician assessment.

The two questions mirror the two layers of the model. Screening is scored on the ten cases without symptoms
(the model says yes for six), the symptom advice on the ten cases with symptoms (the model says prompt assessment
for seven and family physician for three). A screening answer for a person with symptoms is recorded but not
scored, because screening is defined for people without symptoms.

## Procedure

The steps below describe a session in person. When the form is sent instead, steps 1 to 3 are replaced by the
covering message and the form itself; steps 4 to 6 follow in a call or by message, after the expert has
submitted, for the cases on which that expert and the model differ.

**Before the session.** Commit the model and this folder, so that the answer key demonstrably predates the answers.
Print the form. Have a sample physician report and the app ready, and keep them out of sight.

**During the session, in this order.**

1. Introduction, two minutes: an awareness tool and not a diagnostic device. Nothing about how the model works,
   its thresholds or the NICE rule.
2. Part 1, the twenty cases, blind. The interviewer does not comment and notes what the expert says aloud.
3. Part 2, the eight questions on the model's assumptions.
4. Unblinding. Open the answer key and go through every case on which the expert and the model differ: what led
   to the expert's answer, and which piece of information would have changed it. Record the reason per case.
5. Safety questions, with the app and the report shown: does any message give false reassurance; is the
   haemoptysis rule for every age right; is it right to keep the number of the symptom layer out of the user's
   screen; are the three scores in the report clear and useful to a physician.
6. Closing: years in the specialty and type of institution; permission to be named in the acknowledgements;
   whether a second colleague could fill in the same form.

**After the session.** Enter the answers in `expert_answers.csv`, run `make expert-analyze`, and classify every
disagreement: model too cautious, model too lax, different threshold, or information the model does not have.

## Pre-specified criteria

| Question | Measure | Target |
| --- | --- | --- |
| Symptom advice (10 cases with symptoms) | Under-triage: expert says 2, model says 0 or 1 | 0; any occurrence is examined case by case |
| | At most one step apart | at least 9 of 10 |
| | Exact agreement | at least 7 of 10 |
| Screening (10 cases without symptoms) | Agreement | at least 8 of 10 |
| 6-year risk (20 cases) | Spearman rank correlation, the expert's range against the 6-year layer | 0.60 or more |

Under-triage is the safety criterion and the only strict one. Because the model never answers 0 for a person who
reports a symptom, "more than one step apart" can only mean that the model advises prompt assessment where the
expert sees no need for anything; that line therefore bounds gross over-triage.

Cohen's kappa (weighted for the symptom advice) is reported with a 95 % bootstrap interval but is not a pass or
fail criterion: with ten cases per question a single case moves kappa by about 0.2. How often the model's risk
falls into the expert's range, or into the one next to it, is reported without a target, since physicians'
absolute probability estimates are not a reliable standard; the ranking is.

**Several experts.** The targets are evaluated for each expert separately. With two or more experts they are also
evaluated for the consensus answer, which is then the headline result: the majority answer for screening and the
median for the symptom advice and the risk range, a tie going to the more cautious answer (screening yes, the
higher advice, the higher range). The agreement of the experts with each other is reported next to it, as the
yardstick for how far a model can be expected to agree with any one physician.

**Who counts as an expert.** The primary result is that of chest physicians who have completed their specialty
training: the one chest physician, or the consensus of the chest physicians when there are two or more. A
resident in chest diseases or a physician of another specialty may fill in the same form; each is reported in a
column of their own, with the same measures and targets, and is not part of the chest physicians' consensus. A
second consensus over all raters is reported next to the primary one as a secondary analysis. The role is fixed by
the person's training status, recorded in `expert_roles.csv` before their answers are imported.

The targets follow conventional levels of agreement and are not taken from a specific study.

## Amendment of 7 December 2026

Written on 7 December, before any expert had answered, because the experts could not be met in person and the
form is sent to them. It was committed on 8 December, after the first expert had submitted the form that day and
before those answers were imported or compared with the model: `expert_answers.csv` in that commit is still the
empty template. The model's own answers have been in the repository unchanged since 3 December
(`model_answer_key.json`; the amendment only adds the range each risk falls into).

- **Risk as a range.** Question (a) asked for a percentage. Physicians are reluctant to commit to a number, and
  the analysis uses the ranking only. The expert now chooses one of six ranges whose limits include the model's
  two band limits (1.5 % and 5 %). The Spearman target is unchanged and is computed from the range. The median
  ratio of model to expert risk, which had no target, is replaced by the share of cases in which the model's risk
  falls into the expert's range or the one next to it.
- **Remote administration.** The form is also offered as a Google Form with identical wording. An expert who
  answers remotely can return to Part 1 after reading Part 2, which mentions two of the model's thresholds; in a
  session in person the interviewer prevents this.
- **Several experts.** The form may be answered by more than one physician; the rule for combining their answers
  is given above.

## Amendment of 13 December 2026

The form is no longer filled in by chest physicians only: a resident in the second year of training in chest
diseases has filled it in, and a specialist in internal medicine may follow. The rule under *Who counts as an
expert* was added for this reason. It was fixed before the answers of any rater other than a chest physician were
imported or analysed, and each rater's role follows from their training status, not from their answers. The same
day a line of help text was added under the form's question on years in the specialty, asking residents to say
so; the cases and their questions were not touched.

**Basis of each role.** Every rater was asked. E1 is a chest physician of long standing and E2 a resident. E3 and
E4 answered "Göğüs hastalıkları, 1. yıl" on the form without calling themselves residents; both confirmed on
being asked that they are chest physicians in the first year after qualifying.

**15 December 2026.** The introduction of the form was reworded, because a reader took its first sentence to mean
that they were expected to take part in a voice interview. It now says what the app does, that the reader is only
asked to read the twenty cases and mark three answers for each, and that they may be named in the acknowledgements.
The cases, the questions and the answer options are unchanged.

**21 December 2026.** Four raters have answered (three chest physicians and one resident); the report is written
from these. The model was not changed after the first answer. Possible changes are examined apart from the result,
in `expert_posthoc.md`: each is applied to the same twenty cases and scored against the same answers. Because such
a change is chosen with the answers in hand, it is a hypothesis for the next version and not a result.

## Limits

A few experts at most, twenty cases and fictional vignettes: the result shows where the model and a clinician agree and
differ, and why; it is not a clinical validation. The intervals are wide. The spring model (v2) produced a single
banded score, so its columns in the comparison are an approximate mapping onto the two questions. If the
parameters are later re-run with the expert's own values (the share of cancers that are symptomatic, the
thresholds), this is a post hoc sensitivity analysis and is reported apart from the result of the frozen model.
