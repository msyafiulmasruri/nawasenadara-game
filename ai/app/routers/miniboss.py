import re
from fastapi import APIRouter, Depends

from app.core.security import verify_internal_api_key
from app.schemas import (
    EmotionLabel,
    MiniBossDialogueItem,
    MiniBossDialoguesResponse,
    MiniBossEvaluateRequest,
    MiniBossEvaluateResponse,
    MiniBossTierInfo,
)
from app.services.groq_client import GroqMiniBossClient, get_miniboss_client
from app.services.sentiment_model import SentimentModel, get_sentiment_model

router = APIRouter(prefix="/miniboss", tags=["Mini Boss Reno"])

_LABEL_TO_TIER: dict[str, int] = {
    "aman": 1,
    "netral": 2,
    "sedih": 3,
    "takut": 4,
    "menyinggung": 5,
    "marah": 6,
}

_TIER_META: dict[int, dict[str, object]] = {
    1: {
        "id": 1,
        "label": "aman",
        "name": "Aman",
        "description": "Paling Baik (Sangat Positif & Asertif)",
        "color": "#22c55e",
    },
    2: {
        "id": 2,
        "label": "netral",
        "name": "Netral",
        "description": "Baik (Objektif / Stabil)",
        "color": "#10b981",
    },
    3: {
        "id": 3,
        "label": "sedih",
        "name": "Sedih",
        "description": "Cukup Buruk (Rentan / Terluka)",
        "color": "#38bdf8",
    },
    4: {
        "id": 4,
        "label": "takut",
        "name": "Takut",
        "description": "Buruk (Cemas / Terintimidasi)",
        "color": "#eab308",
    },
    5: {
        "id": 5,
        "label": "menyinggung",
        "name": "Menyinggung",
        "description": "Buruk (Risih / Terganggu)",
        "color": "#f97316",
    },
    6: {
        "id": 6,
        "label": "marah",
        "name": "Marah",
        "description": "Paling Buruk (Agresif / Distres Tinggi)",
        "color": "#ef4444",
    },
}

_CURSE_RE = re.compile(
    r"\b(anjing|babi|bangsat|tolol|goblok|bodoh|bego|bacot|brengsek|kampret|"
    r"sialan|bajingan|jancok|asu|setan|mati lu|bunuh|tonjok|hajar|tampar)\b",
    re.IGNORECASE,
)
_PASSIVE_RE = re.compile(
    r"^(ya udah|yaudah|maaf|terserah|ampun|jangan ganggu aku ya|iya deh|ok deh|oke deh|diam aja)$",
    re.IGNORECASE,
)
_ASSERTIVE_CUE_RE = re.compile(
    r"\b(stop|berhenti|jangan|tolak|tidak|nggak|gak|risih|privasi|hargai|batasan|"
    r"lapor|satpam|guru|bk|hak|hapus|gak nyaman|tidak nyaman)\b",
    re.IGNORECASE,
)


def _heuristic_emotion(text: str) -> tuple[EmotionLabel, float]:
    lower = text.lower()
    if _CURSE_RE.search(lower) or re.search(r"\b(marah|benci|kesel banget|muak)\b", lower):
        return "marah", 0.92
    if re.search(r"\b(takut|gemetar|cemas|panik|ancam)\b", lower):
        return "takut", 0.85
    if re.search(r"\b(sedih|kecewa|sakit hati|hancur)\b", lower):
        return "sedih", 0.82
    if _ASSERTIVE_CUE_RE.search(lower):
        return "aman", 0.88
    return "netral", 0.80


@router.post(
    "/dialogues",
    response_model=MiniBossDialoguesResponse,
    dependencies=[Depends(verify_internal_api_key)],
)
def get_miniboss_dialogues(
    client: GroqMiniBossClient = Depends(get_miniboss_client),
) -> MiniBossDialoguesResponse:
    source, dialogues = client.generate_dialogues()
    return MiniBossDialoguesResponse(
        source=source,
        dialogues=[MiniBossDialogueItem(**item) for item in dialogues],
    )


@router.post(
    "/evaluate-response",
    response_model=MiniBossEvaluateResponse,
    dependencies=[Depends(verify_internal_api_key)],
)
def evaluate_miniboss_response(
    payload: MiniBossEvaluateRequest,
    model: SentimentModel = Depends(get_sentiment_model),
    client: GroqMiniBossClient = Depends(get_miniboss_client),
) -> MiniBossEvaluateResponse:
    text = payload.text.strip()
    lower = text.lower()

    if model.is_loaded:
        label, confidence, _scores = model.predict(text)
    else:
        label, confidence = _heuristic_emotion(text)

    has_curse = bool(_CURSE_RE.search(lower))
    is_too_short = len(text) < 5
    has_assertive_cue = bool(_ASSERTIVE_CUE_RE.search(lower))
    is_passive = not has_assertive_cue and bool(_PASSIVE_RE.match(lower))
    is_gibberish = not re.search(r"[aiueo]{1}", lower) or bool(re.search(r"(.)\1{4,}", lower))

    groq_eval = client.evaluate_response(
        text=text,
        round_num=payload.round,
        topic=payload.topic or "",
        npc_line=payload.npc_line or "",
    )

    if groq_eval is not None:
        is_assertive = bool(groq_eval.get("is_assertive"))
        raw_score = groq_eval.get("score")
        score = max(0, min(100, int(raw_score) if isinstance(raw_score, (int, float)) else (85 if is_assertive else 35)))
        feedback = str(groq_eval.get("feedback") or "Kamu berhasil menyampaikan batasan dirimu dengan tenang dan tegas.")
        boss_reaction = str(groq_eval.get("boss_reaction") or "Cih... kok lu malah natap gue berani gitu sih?!")
    else:
        if has_curse:
            is_assertive = False
        elif is_too_short or is_passive or is_gibberish:
            is_assertive = False
        elif label in ("marah", "menyinggung", "takut", "sedih") and not has_assertive_cue:
            is_assertive = False
        else:
            is_assertive = has_assertive_cue or (label in ("aman", "netral") and len(text) >= 8)

        score = 84 if is_assertive else 35
        feedback = (
            "Kamu berhasil menjaga ketenangan dan menyatakan batasan diri secara tegas."
            if is_assertive
            else "Coba jawab dengan kepala dingin dan tolak perlakuan tidak sopan secara lugas."
        )
        boss_reaction = (
            "Cih... kok lu malah jawab tenang dan berani gitu sih?!"
            if is_assertive
            else "Tuh kan, responmu goyah! Makin gampang deh gue pojokin!"
        )

    if has_curse:
        is_assertive = False
        score = 25
        feedback = "Hindari membalas makian dengan makian kasar. Latihlah berbicara lugas dan tegas dengan kepala dingin."
        boss_reaction = "Hahaha! Tuh kan, kepancing emosi juga lu! Emang baperan lu mah!"
        label = "marah"
    elif is_too_short or is_passive or is_gibberish:
        is_assertive = False
        score = 30
        feedback = "Jangan langsung mengalah atau mengetik asal. Nyatakan dengan jelas batasanmu."
        boss_reaction = "Tuh kan, cuma bisa diam doang! Makanya gak usah sok jual mahal!"

    detected_tier = _LABEL_TO_TIER.get(label, 2)
    if is_assertive:
        # Kalimat tegas yang tenang tidak boleh menghukum pemain dengan lonjakan bar emosi marah
        detected_tier = min(detected_tier, 2)
        if label in ("marah", "menyinggung"):
            label = "netral"
    elif detected_tier < 4:
        detected_tier = 6 if has_curse else 5

    current_tier = max(1, min(6, int(payload.current_emotion_tier)))
    new_tier = current_tier
    if detected_tier > current_tier:
        new_tier = detected_tier
    elif detected_tier < current_tier:
        new_tier = max(detected_tier, current_tier - 1)

    tier_meta = _TIER_META.get(new_tier, _TIER_META[2])

    return MiniBossEvaluateResponse(
        is_assertive=is_assertive,
        score=score,
        feedback=feedback,
        boss_reaction=boss_reaction,
        damage_boss=is_assertive,
        damage_player=not is_assertive,
        detected_emotion=label,
        confidence=round(float(confidence), 4),
        previous_emotion_tier=current_tier,
        current_emotion_tier=new_tier,
        tier_info=MiniBossTierInfo(**tier_meta),
    )
