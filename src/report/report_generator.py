"""
Praevidio AI - PDF Report Generator
=====================================
Generates bilingual (TR/EN) "Doctor-Ready" PDF reports from
HybridLungCancerEngine risk assessment results.

Pipeline: Risk Result dict → Jinja2 HTML → WeasyPrint PDF
"""

import json
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path

# Ensure Homebrew system libraries (Pango, GLib) are discoverable by WeasyPrint
# on macOS. Without this, cffi cannot dlopen libgobject / libpango from the venv.
_homebrew_lib = Path("/opt/homebrew/lib")
if _homebrew_lib.exists():
    _current = os.environ.get("DYLD_FALLBACK_LIBRARY_PATH", "")
    if str(_homebrew_lib) not in _current:
        os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = (
            f"{_homebrew_lib}:{_current}" if _current else str(_homebrew_lib)
        )

from jinja2 import Environment, FileSystemLoader

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from config import (
    REPORT_TEMPLATE_DIR, REPORTS_OUTPUT_DIR
)


# ──────────────────────────────────────────────
# ICD-10 Code Mapping for Report
# ──────────────────────────────────────────────

# Kodlar tek kaynaktan gelir: modelin ICD10_MAP tablosu (icd10_code). Burada yalnız adlar durur; kod iki yerde
# ayrı yazılınca aynı belirti raporun iki tablosunda farklı kodla çıkıyordu (halsizlik: R53 ve R53.83).
SYMPTOM_NAMES = {
    "COUGHING": {"name_tr": "Öksürük", "name_en": "Cough"},
    "SHORTNESS_OF_BREATH": {"name_tr": "Nefes darlığı", "name_en": "Dyspnea"},
    "CHEST_PAIN": {"name_tr": "Göğüs ağrısı", "name_en": "Chest pain"},
    "WHEEZING": {"name_tr": "Hırıltılı solunum", "name_en": "Wheezing"},
    "FATIGUE": {"name_tr": "Yorgunluk / halsizlik", "name_en": "Fatigue"},
    "HEMOPTYSIS": {"name_tr": "Kan tükürme (hemoptizi)", "name_en": "Hemoptysis"},
    "WEIGHT_LOSS": {"name_tr": "İstemsiz kilo kaybı", "name_en": "Unintended weight loss"},
}
# Belirtinin üç durumu: hekim "soruldu, hasta yok dedi" ile "cevap alınamadı"yı ayırabilmeli.
SYMPTOM_STATUS = {
    "present": {"tr": "Var", "en": "Present"},
    "absent": {"tr": "Yok", "en": "Absent"},
    "unknown": {"tr": "Cevaplanmadı", "en": "Not answered"},
}
# Kodlanabilir risk etkenleri: yalnız VAR olanlar listelenir (tümünün değeri Hasta Profili tablosundadır).
# (değişken, hangi değerlerde listelenir, Türkçe ad, İngilizce ad)
RISK_FACTOR_NAMES = [
    ("SMOKING", (1,), "Tütün kullanımı (halen içiyor)", "Tobacco use (current smoker)"),
    ("FAMILY_HISTORY", (1,), "Ailede akciğer kanseri öyküsü (1. derece akraba)", "Family history of lung cancer (first-degree relative)"),
    ("ASBESTOS", (1,), "Mesleki toz / asbest maruziyeti (öz-bildirim)", "Occupational dust / asbestos exposure (self-reported)"),
    ("COPD", (1,), "KOAH, amfizem ya da kronik bronşit (hekim tanısı, öz-bildirim)", "COPD, emphysema or chronic bronchitis (physician-diagnosed, self-reported)"),
    ("AIR_POLLUTION", (1, 2), "Hava kirliliği maruziyeti (il PM2.5)", "Exposure to air pollution (provincial PM2.5)"),
]


def icd10_code(var: str) -> str:
    """Değişkenin ICD-10 kodu — modelin tablosundan (tek kaynak)."""
    from model.hybrid_bayesian_network_v3 import HybridLungCancerEngineV3
    return HybridLungCancerEngineV3.ICD10_MAP.get(var, "")


def symptom_rows(evidence: dict) -> list:
    """Yedi belirtinin tamamı, üç durumlu: 1 → var, 0 → yok, kanıtta yoksa → cevaplanmadı ("bilmiyorum" ya da
    anlaşılamayan cevap; model de bu belirtiyi gözlenmemiş sayar)."""
    rows = []
    for var, names in SYMPTOM_NAMES.items():
        v = (evidence or {}).get(var)
        status = "present" if v == 1 else ("absent" if v == 0 else "unknown")
        rows.append({"var": var, "code": icd10_code(var), "name_tr": names["name_tr"], "name_en": names["name_en"],
                     "status": status, "status_tr": SYMPTOM_STATUS[status]["tr"], "status_en": SYMPTOM_STATUS[status]["en"]})
    return rows


def risk_factor_codes(evidence: dict) -> list:
    """Var olan risk etkenleri, ICD-10 koduyla."""
    rows = []
    for var, values, name_tr, name_en in RISK_FACTOR_NAMES:
        v = (evidence or {}).get(var)
        if v in values:
            level = {1: (" — orta", " — moderate"), 2: (" — yüksek", " — high")}[v] if var == "AIR_POLLUTION" else ("", "")
            rows.append({"var": var, "code": icd10_code(var), "name_tr": name_tr + level[0], "name_en": name_en + level[1]})
    return rows

AGE_GROUP_LABELS = {
    0: {"tr": "55 yaş altı", "en": "Under 55"},
    1: {"tr": "55-59 yaş", "en": "55-59 years"},
    2: {"tr": "60-64 yaş", "en": "60-64 years"},
    3: {"tr": "65-69 yaş", "en": "65-69 years"},
    4: {"tr": "70 yaş ve üzeri", "en": "70+ years"},
}

GENDER_LABELS = {
    0: {"tr": "Kadın", "en": "Female"},
    1: {"tr": "Erkek", "en": "Male"},
}

SMOKING_LABELS = {
    0: {"tr": "İçmiyor / Bırakmış", "en": "Non-smoker / Former"},
    1: {"tr": "Aktif Sigara Kullanıcısı", "en": "Current Smoker"},
}

# Yeni risk faktörü etiketleri (v2). Dil bilinçli olarak yumuşak tutulmuştur:
# "doğrulanmış asbest maruziyeti" değil "mesleki risk"; korkutmadan yönlendirme.
FAMILY_HISTORY_LABELS = {
    0: {"tr": "Yok / Bilinmiyor", "en": "None / Unknown"},
    1: {"tr": "Var (1. derece akraba)", "en": "Yes (first-degree relative)"},
}
ASBESTOS_LABELS = {
    0: {"tr": "Bildirilmedi", "en": "Not reported"},
    1: {"tr": "Mesleki risk (öz-bildirim)", "en": "Occupational risk (self-reported)"},
}
COPD_LABELS = {
    0: {"tr": "Tanı bildirilmedi", "en": "No diagnosis reported"},
    1: {"tr": "Var (hekim tanısı, öz-bildirim)", "en": "Yes (physician-diagnosed, self-reported)"},
}
AIR_POLLUTION_LABELS = {
    0: {"tr": "Düşük (il PM2.5)", "en": "Low (provincial PM2.5)"},
    1: {"tr": "Orta (il PM2.5)", "en": "Moderate (provincial PM2.5)"},
    2: {"tr": "Yüksek (il PM2.5)", "en": "High (provincial PM2.5)"},
}

RISK_LEVEL_LABELS = {
    "low": {"tr": "DÜŞÜK RİSK", "en": "LOW RISK"},
    "moderate": {"tr": "ORTA RİSK", "en": "MODERATE RISK"},
    "high": {"tr": "YÜKSEK RİSK", "en": "HIGH RISK"},
}

RECOMMENDATIONS = {
    "low": {
        "tr": (
            "Semptomlarınıza dayalı anlık risk düzeyiniz düşüktür. Bu, risk faktörünüz "
            "olmadığı anlamına gelmez; sigara, yaş veya mesleki maruziyet gibi etkenler "
            "varsa önemini korur (aşağıdaki tarama değerlendirmesine bakınız). Sigara "
            "kullanıyorsanız bırakmanız ve yıllık kontrollerinizi düzenli yaptırmanız "
            "önerilir. Semptomlarınızda değişiklik olursa aile hekiminize başvurunuz."
        ),
        "en": (
            "Your symptom-based risk is low. This does not mean you have no risk factors; "
            "smoking, age, or occupational exposure remain important if present (see the "
            "screening assessment below). If you smoke, quitting is strongly recommended, "
            "and annual check-ups should be maintained. Consult your physician if symptoms change."
        ),
    },
    "moderate": {
        "tr": (
            "Risk skorunuz orta seviyededir. Bir göğüs hastalıkları uzmanına "
            "başvurmanız önerilir. Gerekli görüldüğü takdirde düşük doz bilgisayarlı "
            "tomografi (LDCT) taraması planlanabilir. Sigara kullanıyorsanız derhal "
            "bırakmanız kritik önem taşımaktadır. En yakın KETEM'e (Kanser Erken "
            "Teşhis ve Tarama Merkezi) başvurabilirsiniz."
        ),
        "en": (
            "Your risk score is at a moderate level. Consultation with a pulmonologist "
            "is recommended. A low-dose computed tomography (LDCT) screening may be "
            "planned if deemed necessary. If you smoke, immediate cessation is critically "
            "important. You may visit your nearest KETEM (Cancer Early Diagnosis Center)."
        ),
    },
    "high": {
        "tr": (
            "Risk skorunuz yüksek seviyededir. En kısa sürede bir göğüs hastalıkları "
            "veya onkoloji uzmanına başvurmanız şiddetle önerilir. Düşük doz bilgisayarlı "
            "tomografi (LDCT) ve gerekli ek tetkiklerin acil olarak yapılması gerekmektedir. "
            "Bu raporu doktorunuzla paylaşınız. En yakın KETEM'e derhal başvurunuz."
        ),
        "en": (
            "Your risk score is at a high level. Immediate consultation with a pulmonologist "
            "or oncologist is strongly recommended. Low-dose computed tomography (LDCT) and "
            "necessary additional tests should be performed urgently. Share this report with "
            "your physician. Visit your nearest KETEM immediately."
        ),
    },
}


def _num(x: float, tr: bool = True) -> str:
    """Yüzde değeri: %10 altında iki ondalık; Türkçe metinde virgül."""
    s = f"{x:.2f}" if x < 10 else f"{x:.1f}"
    return s.replace(".", ",") if tr else s


def _pct(x: float, tr: bool = True) -> str:
    """Yüzde, işaretiyle; sıfıra yuvarlanan küçük bir olasılık "%0,00" diye yazılmaz."""
    if x < 0.01:                     # model iki ondalığa yuvarlar: 0,00 "sıfır" değil, "0,01'den az" demektir
        return "%0,01'den az" if tr else "below 0.01%"
    return f"%{_num(x)}" if tr else f"{_num(x, False)}%"


# Modelin kısa sürede hekim gerekçeleri (hybrid_bayesian_network_v3) → raporda iki dilde, okunur biçimde.
# Model metni değiştirilmez; tanınmayan bir gerekçe olduğu gibi (yalnız Türkçe) yazılır.
_URGENT_REASONS = [
    (r"^≥40 yaş ve (\d+) açıklanamayan semptom \(NICE NG12\)$",
     r"40 yaş ve üzeri, açıklanamayan \1 belirti (NICE NG12 kuralı)",
     r"Aged 40 or over with \1 unexplained symptoms (NICE NG12 rule)"),
    (r"^≥40 yaş, sigara öyküsü ve en az bir açıklanamayan semptom \(NICE NG12\)$",
     "40 yaş ve üzeri, sigara öyküsü ve en az bir açıklanamayan belirti (NICE NG12 kuralı)",
     "Aged 40 or over, has smoked, and at least one unexplained symptom (NICE NG12 rule)"),
    (r"^Hemoptizi \(kan tükürme\).*$",
     "Kan tükürme: kısa sürede hekim değerlendirmesi gerektiren bir belirti",
     "Haemoptysis: a symptom that calls for prompt assessment"),
    (r"^Kan tükürme her yaşta.*$",
     "Kan tükürme her yaşta kısa sürede hekim değerlendirmesi gerektirir; enfeksiyon gibi kanser dışı nedenleri de olabilir",
     "Haemoptysis calls for prompt assessment at any age; it can also have causes other than cancer, such as infection"),
]


def urgent_reason_lines(risk_result: dict) -> list:
    import re
    sa = risk_result.get("symptom_assessment") or {}
    out = []
    for r in risk_result.get("urgent_reasons_tr") or []:
        if r.startswith("Belirti tablonuz") and sa.get("percent") is not None:
            thr = f"{sa.get('threshold', 0.03) * 100:g}"
            out.append({"tr": f"Belirti tahmini %{_num(sa['percent'])}: sevk eşiğinin (%{thr}) üzerinde (model tahmini)",
                        "en": f"Symptom estimate {_num(sa['percent'], False)}%: above the referral threshold ({thr}%) (model estimate)"})
            continue
        for pat, tr, en in _URGENT_REASONS:
            if re.match(pat, r):
                out.append({"tr": re.sub(pat, tr, r), "en": re.sub(pat, en, r)})
                break
        else:
            out.append({"tr": r, "en": ""})
    return out


def symptom_verdict(risk_result: dict) -> dict:
    """Birinci soru: bildirilen belirtiler için ne öneriliyor? urgent | advise | none. Metinler modelin kendi
    öneri ve belirti notu alanlarından gelir (uygulamanın sonuç ekranıyla aynı); "tanı koymaz" cümlesi raporun
    altındaki uyarıda durduğu için burada tekrar edilmez."""
    sa = risk_result.get("symptom_assessment") or {}
    cut = lambda t, tail: (t or "").replace(tail, "").strip()
    if risk_result.get("urgent_assessment"):
        return {"kind": "urgent", "title_tr": "Kısa sürede bir hekime başvurulmalı",
                "title_en": "Prompt assessment by a physician is advised",
                "reasons": urgent_reason_lines(risk_result),
                "text_tr": cut(risk_result.get("recommendation_tr"), " Bu bir tarama aracıdır, tanı koymaz."),
                "text_en": cut(risk_result.get("recommendation_en"), " This is a screening tool, not a diagnosis.")}
    if sa.get("level") == "low" and sa.get("message_tr"):
        return {"kind": "advise", "title_tr": "Belirtiler sürerse aile hekimine başvurulmalı",
                "title_en": "See the family physician if the symptoms persist", "reasons": [],
                "text_tr": sa["message_tr"], "text_en": sa.get("message_en") or ""}
    return {"kind": "none", "title_tr": "Belirti bildirilmedi; belirtiler için başvuru gerekmiyor",
            "title_en": "No symptom reported; no visit is needed for symptoms", "reasons": [],
            "text_tr": "Geçmeyen öksürük, nefes darlığı, göğüs ağrısı, kan tükürme ya da istemsiz kilo kaybı gibi yeni bir "
                       "belirti olursa hekime başvurulmalı.",
            "text_en": "A physician should be seen if a new symptom appears, such as a cough that does not go away, "
                       "breathlessness, chest pain, coughing up blood or unintended weight loss."}


def screening_verdict(p6: float, screening: dict, symptom_kind: str) -> dict:
    """İkinci soru: düşük doz BT ile tarama. İki ölçüt ayrı ayrı gösterilir, çünkü ayrışabilirler: 6 yıllık risk
    (PLCOm2012 eşiği) ve USPSTF 2021 ölçütleri (yaş, paket-yıl, bırakma süresi). Biri karşılanıyorsa tarama
    hekimle görüşülmeli denir (uzman doğrulamasında modelin tarama cevabı da böyle tanımlandı)."""
    from model.plcom2012 import SCREEN_THRESHOLD
    thr = SCREEN_THRESHOLD * 100
    by_risk = p6 >= thr
    elig = (screening or {}).get("eligible")
    rows = [{"met": by_risk,
             "tr": f"6 yıllık risk {_pct(p6)}; tarama eşiği %{_num(thr)} (PLCOm2012):",
             "en": f"6-year risk {_pct(p6, False)}; screening threshold {_num(thr, False)}% (PLCOm2012):",
             "state_tr": "eşiğin üzerinde" if by_risk else "eşiğin altında", "state_en": "above" if by_risk else "below"}]
    crit_tr = "USPSTF 2021 ölçütleri (50–80 yaş, en az 20 paket-yıl, içiyor ya da son 15 yılda bırakmış):"
    crit_en = "USPSTF 2021 criteria (age 50–80, at least 20 pack-years, smokes or quit within 15 years):"
    if elig is True:
        rows.append({"met": True, "tr": crit_tr, "en": crit_en, "state_tr": "karşılıyor", "state_en": "met"})
    else:
        why_tr, why_en = (screening or {}).get("message_tr") or "", (screening or {}).get("message_en") or ""
        state = ("belirlenemedi", "could not be determined") if elig is None else ("karşılamıyor", "not met")
        rows.append({"met": False, "tr": crit_tr, "en": crit_en, "state_tr": state[0], "state_en": state[1],
                     "why_tr": why_tr, "why_en": why_en})
    if by_risk or elig is True:
        out = {"kind": "yes", "title_tr": "Düşük doz BT ile tarama hekimle görüşülmeli",
               "title_en": "Low-dose CT screening should be discussed with a physician"}
    elif elig is None:
        out = {"kind": "unknown", "title_tr": "Tarama uygunluğu belirlenemedi",
               "title_en": "Eligibility for screening could not be determined"}
    else:
        out = {"kind": "no", "title_tr": "Şu an tarama ölçütlerini karşılamıyor",
               "title_en": "Does not meet the screening criteria at present"}
    out["rows"] = rows
    out["note_tr"] = out["note_en"] = ""
    if out["kind"] == "yes" and symptom_kind in ("urgent", "advise"):
        out["note_tr"] = "Önce belirtiler değerlendirilmelidir."
        out["note_en"] = "The symptoms should be assessed first."
    return out


def estimate_cells(p6: float, risk_result: dict) -> list:
    """İki tahmin yan yana, her biri kendi eşiğiyle. Tam skor (iki katman birlikte) 21 Ara 2026'da rapordan
    çıkarıldı: iki farklı zaman ufkunu karıştırıyordu ve eşiği olmadığı için okuyana bir şey söylemiyordu."""
    from model.plcom2012 import SCREEN_THRESHOLD
    def scale(value, thr):
        top = max(2 * thr, value * 1.15)
        return round(min(100, value / top * 100), 1), round(thr / top * 100, 1)
    thr6 = SCREEN_THRESHOLD * 100
    up6 = p6 >= thr6
    fill, tick = scale(p6, thr6)
    cells = [{"label_tr": "6 yıllık akciğer kanseri riski (risk etkenlerinden)",
              "label_en": "6-year lung cancer risk (from risk factors)",
              "value": _pct(p6), "color": "#0e6b6b" if up6 else "#5a6b70", "fill": fill, "tick": tick,
              "threshold": f"%{_num(thr6)}",
              "note_tr": ("Tarama eşiğinin üzerinde" if up6 else "Tarama eşiğinin altında") + " (PLCOm2012)",
              "note_en": ("Above" if up6 else "Below") + " the screening threshold (PLCOm2012)"}]
    sa = risk_result.get("symptom_assessment") or {}
    lab_tr = "Bugünkü belirtilerin akciğer kanserine bağlı olma olasılığı (model tahmini)"
    lab_en = "Probability that today's symptoms are due to lung cancer (model estimate)"
    if sa.get("level") in ("low", "elevated") and sa.get("percent") is not None:
        thr = sa.get("threshold", 0.03) * 100
        up = sa["level"] == "elevated"
        fill, tick = scale(sa["percent"], thr)
        by_rule = bool(risk_result.get("urgent_assessment")) and not up
        cells.append({"label_tr": lab_tr, "label_en": lab_en, "value": _pct(sa["percent"]),
                      "color": "#b3261e" if up else "#5a6b70", "fill": fill, "tick": tick, "threshold": f"%{thr:g}",
                      "note_tr": ("Sevk eşiğinin üzerinde" if up else "Sevk eşiğinin altında") + " (NICE NG12)"
                                 + ("; kısa sürede hekim önerisi bu sayıya değil yukarıdaki kurala dayanıyor" if by_rule else ""),
                      "note_en": ("Above" if up else "Below") + " the referral threshold (NICE NG12)"
                                 + ("; the advice to see a physician soon rests on the rule above, not on this number" if by_rule else "")})
    else:
        cells.append({"label_tr": lab_tr, "label_en": lab_en, "value": "—", "color": "#8a9a9d", "fill": 0, "tick": None,
                      "threshold": "", "note_tr": "Belirti bildirilmedi", "note_en": "No symptom reported"})
    return cells


def _determine_risk_level(score: float) -> str:
    """Determine risk level from score percentage."""
    if score < 5.0:
        return "low"
    elif score < 15.0:
        return "moderate"
    else:
        return "high"


def prepare_template_data(risk_result: dict, evidence: dict = None) -> dict:
    """
    Transform risk engine output into template-ready data.

    Args:
        risk_result: Output from HybridLungCancerEngine.predict_risk()
        evidence: Original evidence dict (optional, for extracting patient profile)

    Returns:
        dict ready for Jinja2 template rendering
    """
    score = risk_result.get("risk_score", 0)
    risk_level = risk_result.get("risk_level", _determine_risk_level(score)).lower()

    # Build risk factors list
    risk_factors = []
    if evidence:
        if "AGE" in evidence:
            age_labels = AGE_GROUP_LABELS.get(evidence["AGE"], {"tr": "Bilinmiyor", "en": "Unknown"})
            exact = evidence.get("_age_exact")           # hekim için kesin yaş (grup parantez içinde)
            risk_factors.append({
                "name_tr": "Yaş" if exact else "Yaş Grubu", "name_en": "Age" if exact else "Age Group",
                "value_tr": f"{exact} ({age_labels['tr']})" if exact else age_labels["tr"],
                "value_en": f"{exact} ({age_labels['en']})" if exact else age_labels["en"]
            })
        if "GENDER" in evidence:
            g_labels = GENDER_LABELS.get(evidence["GENDER"], {"tr": "Bilinmiyor", "en": "Unknown"})
            risk_factors.append({
                "name_tr": "Cinsiyet", "name_en": "Gender",
                "value_tr": g_labels["tr"], "value_en": g_labels["en"]
            })
        if "SMOKING" in evidence:
            s_labels = SMOKING_LABELS.get(evidence["SMOKING"], {"tr": "Bilinmiyor", "en": "Unknown"})
            # Doz ayrıntısı (hekim için): adet/gün × yıl, paket-yıl, bırakma süresi
            cigs, yrs, py, yq = (evidence.get("_cigs_per_day"), evidence.get("_years_smoked"),
                                 evidence.get("_pack_years"), evidence.get("_years_quit"))
            det_tr, det_en = [], []
            if py == 0:
                s_labels = {"tr": "Hiç içmemiş", "en": "Never smoker"}
            if cigs and yrs:
                det_tr.append(f"{cigs:g} adet/gün × {yrs:g} yıl"); det_en.append(f"{cigs:g}/day × {yrs:g} years")
            if py:
                det_tr.append(f"{py:g} paket-yıl"); det_en.append(f"{py:g} pack-years")
            if yq is not None and evidence["SMOKING"] == 0 and py != 0:
                det_tr.append(f"{yq:g} yıl önce bırakmış"); det_en.append(f"quit {yq:g} years ago")
            risk_factors.append({
                "name_tr": "Sigara Durumu", "name_en": "Smoking Status",
                "value_tr": s_labels["tr"] + (" — " + ", ".join(det_tr) if det_tr else ""),
                "value_en": s_labels["en"] + (" — " + ", ".join(det_en) if det_en else "")
            })
        # Yeni risk faktörleri
        if "FAMILY_HISTORY" in evidence:
            fh = FAMILY_HISTORY_LABELS.get(evidence["FAMILY_HISTORY"], {"tr": "Bilinmiyor", "en": "Unknown"})
            risk_factors.append({
                "name_tr": "Ailede Kanser Öyküsü", "name_en": "Family History",
                "value_tr": fh["tr"], "value_en": fh["en"]
            })
        if "ASBESTOS" in evidence:
            ab = ASBESTOS_LABELS.get(evidence["ASBESTOS"], {"tr": "Bilinmiyor", "en": "Unknown"})
            risk_factors.append({
                "name_tr": "Mesleki Maruziyet", "name_en": "Occupational Exposure",
                "value_tr": ab["tr"], "value_en": ab["en"]
            })
        if "COPD" in evidence:
            cp = COPD_LABELS.get(evidence["COPD"], {"tr": "Bilinmiyor", "en": "Unknown"})
            risk_factors.append({
                "name_tr": "KOAH / Kronik Bronşit", "name_en": "COPD / Chronic Bronchitis",
                "value_tr": cp["tr"], "value_en": cp["en"]
            })
        if "AIR_POLLUTION" in evidence:
            ap = AIR_POLLUTION_LABELS.get(evidence["AIR_POLLUTION"], {"tr": "Bilinmiyor", "en": "Unknown"})
            prov = evidence.get("_province")
            val_tr = ap["tr"] + (f" — {prov}" if prov else "")
            risk_factors.append({
                "name_tr": "Hava Kirliliği", "name_en": "Air Pollution",
                "value_tr": val_tr, "value_en": ap["en"]
            })

    # İki tablo, her birinin tek işi var (4 Ara 2026): belirtiler üç durumlu; risk etkenleri yalnız var olanlar.
    # Önceden "ICD-10 Klinik Bulgular" var olan belirtileri de listeliyor (Semptom Özeti ile tekrar), bulgu adı
    # yerine değişken adını (COUGHING) yazıyor ve cevaplanmayan belirti "Yok" görünüyordu.
    symptoms = symptom_rows(evidence)
    factor_codes = risk_factor_codes(evidence)

    # Açıklanabilirlik: her risk faktörünün odds-ratio katkısı
    risk_drivers = [
        {"name": name, "multiplier": f"×{mult:.2f}"}
        for name, mult in risk_result.get("or_contributions", {}).items()
    ]

    # Tarama uygunluğu (semptom skorundan bağımsız)
    from model.screening import assess_screening_eligibility
    screening = risk_result.get("screening") or assess_screening_eligibility(evidence or {})

    # v3: rapor iki soruyla açılır (belirtiler için ne öneriliyor, tarama öneriliyor mu), sayılar sonra gelir;
    # öneri metinleri motorun ürettiği metinlerdir. v2 raporu eskisi gibi tek skor.
    def _fmt(x):
        return f"{x:.2f}" if x < 10 else f"{x:.1f}"
    is_v3 = risk_result.get("risk_6y_factors") is not None
    alarm = risk_result.get("alarm") or {}
    if is_v3:
        p6 = risk_result["risk_6y_factors"]
        lvl6 = risk_result.get("risk_level_factors") or _determine_risk_level(p6)
        banner = {"label": "6 Yıllık Tahmini Risk (risk etkenleri) / 6-Year Risk (risk factors)",
                  "value": _fmt(p6), "level": "below" if lvl6 == "low" else lvl6,
                  "level_tr": (risk_result.get("risk_level_factors_display_tr") or RISK_LEVEL_LABELS[lvl6]["tr"])
                  .replace("i", "İ").replace("ı", "I").upper(),                     # Türkçe büyük harf (EŞİĞİNİN)
                  "level_en": (risk_result.get("risk_level_factors_display_en") or RISK_LEVEL_LABELS[lvl6]["en"]).upper()}
        fr = risk_result.get("frequency") or {}
        context_lines = [x for x in ((fr.get("message_tr") or risk_result.get("relative_message_tr"),
                                      fr.get("message_en") or risk_result.get("relative_message_en") or ""),) if x[0]]
        pr = risk_result.get("projection") or {}
        projection = ({"age": pr["age"], "cont": f"%{_num(pr['continue_6y'])}", "quit": f"%{_num(pr['quit_6y'])}"}
                      if pr.get("age") is not None and pr.get("continue_6y") is not None and pr.get("quit_6y") is not None
                      else None)
        full_line = None
        symptoms_advice = symptom_verdict(risk_result)
        screening_advice = screening_verdict(p6, screening, symptoms_advice["kind"])
        symptoms_advice["topic"] = "Belirtiler: hekime başvuru / Symptoms: seeing a physician"
        screening_advice["topic"] = "Tarama: düşük doz BT / Screening: low-dose CT"
        # Yapılacak bir şey söyleyen kart üstte: belirti yokken tarama öneriliyorsa önce tarama okunur
        first_screening = symptoms_advice["kind"] == "none" and screening_advice["kind"] == "yes"
        advice = {"symptoms": symptoms_advice, "screening": screening_advice,
                  "cards": [screening_advice, symptoms_advice] if first_screening else [symptoms_advice, screening_advice]}
        cells = estimate_cells(p6, risk_result)
        if risk_result.get("urgent_assessment"):
            alarm = {**alarm, "level": "urgent", "reasons_tr": risk_result.get("urgent_reasons_tr") or [],
                     "message_tr": alarm.get("message_tr") or "Kısa sürede bir hekim değerlendirmesi önerilir.",
                     "message_en": alarm.get("message_en") or "Prompt physician assessment is advised."}
        rec_level = "high" if alarm.get("level") == "urgent" else lvl6
        rec_tr, rec_en = risk_result.get("recommendation_tr"), risk_result.get("recommendation_en")
        src = risk_result.get("base_risk_source", "nlst")
        rf_source = {"plco": "PLCOm2012 (Tammemägi 2013, NEJM) + NLST (n=53,452) faktör çarpanları",
                     "wakelee2007": "Hiç içmemiş insidansı: Wakelee 2007 (J Clin Oncol) + literatür OR'leri",
                     }.get(src, "NLST Clinical Trial (n=53,452), NCI/NIH")
        sym_source = ("Hamilton (2005) ve diğer literatür; NHANES 2007–12 taban sıklıkları; "
                      "ortak nedenler: KOAH, başka bir hastalık")
    else:
        banner = {"label": "Risk Skoru / Risk Score", "value": f"{score:.1f}", "level": risk_level,
                  "level_tr": RISK_LEVEL_LABELS[risk_level]["tr"], "level_en": RISK_LEVEL_LABELS[risk_level]["en"]}
        full_line, rec_level, context_lines, cells = None, risk_level, [], []
        advice, projection = None, None
        rec_tr, rec_en = RECOMMENDATIONS[risk_level]["tr"], RECOMMENDATIONS[risk_level]["en"]
        rf_source = "NLST Clinical Trial (n=53,452), NCI/NIH"
        sym_source = "Hamilton (2005), Beckles (2003), Kvale (2006), Hopwood (2000)"

    return {
        "banner": banner,
        "full_line": full_line,
        "advice": advice,
        "estimates": cells,
        "projection": projection,
        "context_lines": context_lines,
        "alarm": alarm if alarm.get("level") == "urgent" else None,
        "screening": screening,
        "smoking_note": risk_result.get("smoking_adjustment"),
        "report_date": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "report_id": f"PRA-{uuid.uuid4().hex[:8].upper()}",
        "risk_score": f"{score:.1f}",
        "risk_level": risk_level,
        "risk_level_tr": RISK_LEVEL_LABELS[risk_level]["tr"],
        "risk_level_en": RISK_LEVEL_LABELS[risk_level]["en"],
        "risk_factors": risk_factors,
        "risk_drivers": risk_drivers,
        "symptoms": symptoms,
        "symptoms_unknown": sum(1 for r in symptoms if r["status"] == "unknown"),
        "risk_factor_codes": factor_codes,
        "recommendation_tr": rec_tr or RECOMMENDATIONS[risk_level]["tr"],
        "recommendation_en": rec_en or RECOMMENDATIONS[risk_level]["en"],
        "rec_level": rec_level,
        "data_sources": {"risk_factors": rf_source, "symptoms": sym_source},
    }


def render_html(template_data: dict) -> str:
    """Render Jinja2 HTML from template data."""
    env = Environment(
        loader=FileSystemLoader(str(REPORT_TEMPLATE_DIR)),
        autoescape=True
    )
    template = env.get_template("report_template.html")
    return template.render(**template_data)


def generate_report(
    risk_result: dict,
    evidence: dict = None,
    output_path: str = None,
    format: str = "pdf",
    engine=None
) -> str:
    """
    Generate a Doctor-Ready PDF report.

    Args:
        risk_result: Output from HybridLungCancerEngine.predict_risk()
        evidence: Original evidence dict for patient profile
        output_path: Custom output path (auto-generated if None)
        format: "pdf" or "html"

    Returns:
        Path to the generated report file
    """
    print("📄 Generating Doctor-Ready Report...")

    # Prepare data
    template_data = prepare_template_data(risk_result, evidence)

    # Render HTML
    html_content = render_html(template_data)

    # Determine output path
    REPORTS_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if output_path is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        uid = uuid.uuid4().hex[:6]
        filename = f"praevidio_report_{timestamp}_{uid}"
        output_path = str(REPORTS_OUTPUT_DIR / f"{filename}.{format}")

    if format == "html":
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(html_content)
        print(f"   ✅ HTML report saved: {output_path}")
    else:
        # PDF generation with WeasyPrint
        try:
            from weasyprint import HTML
            HTML(string=html_content).write_pdf(output_path)
            print(f"   ✅ PDF report saved: {output_path}")
        except ImportError:
            # Fallback to HTML if WeasyPrint not installed
            html_path = output_path.replace(".pdf", ".html")
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(html_content)
            print(f"   ⚠️  WeasyPrint not installed — saved as HTML: {html_path}")
            output_path = html_path
        except Exception as e:
            # WeasyPrint can have system dependency issues
            html_path = output_path.replace(".pdf", ".html")
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(html_content)
            print(f"   ⚠️  PDF generation failed ({e}) — saved as HTML: {html_path}")
            output_path = html_path

    # Skor analizi (.md) — aynı dosya adıyla, skorun nasıl üretildiğini gösterir
    if engine is not None and evidence is not None:
        try:
            from model.explainability import score_analysis_markdown
            md = score_analysis_markdown(engine, evidence, risk_result)
            md_path = os.path.splitext(output_path)[0] + ".md"
            with open(md_path, "w", encoding="utf-8") as f:
                f.write(md)
            print(f"   🧾 Score analysis saved: {md_path}")
        except Exception as e:
            print(f"   ⚠️  Score analysis not written: {e}")

    return output_path


# ==============================================================
# MAIN — Test with demo data
# ==============================================================

if __name__ == "__main__":
    print("📄 PRAEVIDIO AI — Report Generator Test")
    print("=" * 50)

    # Simulate risk engine output (Patient C — High Risk)
    demo_risk_result = {
        "cancer_probability": 0.247,
        "risk_level": "HIGH",
        "risk_score": 24.7,
        "recommendations": {
            "tr": "Yüksek risk — acil değerlendirme gerekli",
            "en": "High risk — urgent evaluation required",
        }
    }

    demo_evidence = {
        "AGE": 3,       # 65-69
        "GENDER": 1,    # Male
        "SMOKING": 1,   # Current smoker
        "COUGHING": 1,
        "HEMOPTYSIS": 1,
        "FATIGUE": 1,
        "WEIGHT_LOSS": 1,
        "SHORTNESS_OF_BREATH": 0,
        "CHEST_PAIN": 0,
        "WHEEZING": 0,
    }

    # Generate PDF report
    pdf_path = generate_report(
        demo_risk_result, demo_evidence, format="pdf"
    )
    print(f"\n   📂 Report: {pdf_path}")

    # Generate HTML report as well (fallback / debug)
    html_path = generate_report(
        demo_risk_result, demo_evidence, format="html"
    )
    print(f"   📂 Report: {html_path}")
