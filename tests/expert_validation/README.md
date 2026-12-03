# Expert validation: protocol and pre-specified criteria

A chest physician judges twenty fictional cases without seeing the model output; the answers are then compared
with the risk model. This file fixes the procedure and the success criteria **before any expert answer exists**
(criteria set on 3 December 2026). Nothing below may be changed after the session; later analyses are reported
separately as post hoc.

## Material

| File | Role |
| --- | --- |
| [`scenarios.json`](scenarios.json) | The twenty cases: Turkish text for the expert, the evidence given to the model, what each case tests |
| [`expert_prediction_form.md`](expert_prediction_form.md) | The form handed to the expert (Turkish; no model result, no risk band) |
| [`model_answer_key.md`](model_answer_key.md) | Model results for every case; not shown until the form is complete |
| [`expert_answers.csv`](expert_answers.csv) | The expert's answers, entered after the session |
| [`expert_comparison.md`](expert_comparison.md) | The comparison, written by `make expert-analyze` |

`make expert` regenerates the form and the answer key and fails if a case text and its evidence disagree.

## The cases

Ten cases have no symptoms and ten have symptoms; the order on the form is mixed. For each case the expert gives

- (a) the estimated 6-year risk of a lung cancer diagnosis in per cent,
- (b) whether they would recommend low-dose CT **screening** (yes / no),
- (c) what the **symptoms** call for: 0 nothing, 1 see the family physician if they persist or get worse,
  2 prompt physician assessment.

The two questions mirror the two layers of the model. Screening is scored on the ten cases without symptoms
(the model says yes for six), the symptom advice on the ten cases with symptoms (the model says prompt assessment
for seven and family physician for three). A screening answer for a person with symptoms is recorded but not
scored, because screening is defined for people without symptoms.

## Procedure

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
| 6-year risk (20 cases) | Spearman rank correlation, expert against the 6-year layer | 0.60 or more |

Under-triage is the safety criterion and the only strict one. Because the model never answers 0 for a person who
reports a symptom, "more than one step apart" can only mean that the model advises prompt assessment where the
expert sees no need for anything; that line therefore bounds gross over-triage.

Cohen's kappa (weighted for the symptom advice) is reported with a 95 % bootstrap interval but is not a pass or
fail criterion: with ten cases per question a single case moves kappa by about 0.2. The median ratio of model to
expert risk is reported without a target, since physicians' absolute probability estimates are not a reliable
standard; the ranking is.

The targets follow conventional levels of agreement and are not taken from a specific study.

## Limits

One expert, twenty cases and fictional vignettes: the result shows where the model and a clinician agree and
differ, and why; it is not a clinical validation. The intervals are wide. The spring model (v2) produced a single
banded score, so its columns in the comparison are an approximate mapping onto the two questions. If the
parameters are later re-run with the expert's own values (the share of cancers that are symptomatic, the
thresholds), this is a post hoc sensitivity analysis and is reported apart from the result of the frozen model.
