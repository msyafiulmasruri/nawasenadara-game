from typing import Literal
from pydantic import BaseModel, Field

# 6 label sentimen/emosi persis sesuai config.json model IndoBERT yang
# sudah dilatih (lihat id2label): aman, menyinggung, takut, marah,
# netral, sedih.
EmotionLabel = Literal["aman", "menyinggung", "takut", "marah", "netral", "sedih"]

# Heuristik tingkat risiko v1 — dipetakan langsung dari label emosi.
# CATATAN: ini BUKAN model deteksi darurat/intent yang sesungguhnya
# (itu dataset & model terpisah, lihat kolom "AI Engineer NLP" di
# checklist tech stack: intent curhat/bertanya/minta_saran/
# minta_bantuan/darurat, masih tahap "to do"). Selama model intent itu
# belum ada, endpoint /chat/counseling di sini memakai heuristik
# sederhana ini sebagai sinyal awal untuk memutuskan nada respons &
# kapan menyisipkan ajakan halus ke bantuan profesional.
RiskLevel = Literal["rendah", "sedang", "tinggi"]


class AnalyzeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)


class AnalyzeResponse(BaseModel):
    label: EmotionLabel
    confidence: float
    scores: dict[EmotionLabel, float]


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class CounselingChatRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    # Riwayat percakapan sebelumnya (opsional) — dikirim balik oleh
    # backend Express setiap kali memanggil endpoint ini, supaya Groq
    # punya konteks percakapan multi-turn (service ini sendiri tidak
    # menyimpan riwayat percakapan di memori/DB, itu tanggung jawab
    # backend Express + PostgreSQL sesuai proposal 3.1.2).
    history: list[ChatMessage] = Field(default_factory=list)
    user_name: str | None = None


class CounselingChatResponse(BaseModel):
    reply: str
    emotion_detected: EmotionLabel
    emotion_confidence: float
    risk_level: RiskLevel
    # True kalau respons chatbot sudah menyisipkan ajakan mencari
    # bantuan profesional/orang dewasa terpercaya — dipakai backend
    # Express untuk memutuskan apakah perlu memicu notifikasi darurat
    # ke dashboard guru BK (lihat proposal Bab 2.2.6 & Gambar 3.1).
    escalated: bool


class NpcDialogueLineRequest(BaseModel):
    # Nama NPC yang mengucapkan baris ini (mis. "Rafi") — dipakai untuk
    # menjaga konsistensi persona/gaya bicara saat parafrase.
    npc_name: str = Field(..., min_length=1, max_length=60)
    # Baris dialog yang SUDAH DIPLOT naskah (lihat episode1Dialogue.js/
    # episode2Dialogue.js — field `text` pada node ber-`dynamic: true`).
    # Ini BUKAN prompt bebas — maknanya WAJIB dipertahankan, cuma
    # redaksi/kalimatnya yang diparafrase ulang supaya terasa bervariasi
    # tiap kali node yang sama dikunjungi.
    plotted_line: str = Field(..., min_length=1, max_length=600)
    # Konteks singkat opsional (dari `situationHint` di naskah) supaya
    # parafrase tetap nyambung dengan apa yang baru terjadi di cerita.
    situation: str | None = Field(default=None, max_length=400)
    # Label pilihan jawaban terakhir yang diambil pemain (opsional) —
    # membantu Groq memahami apa yang baru saja pemain katakan sebelum
    # NPC ini membalas.
    player_choice_label: str | None = Field(default=None, max_length=200)


class NpcDialogueLineResponse(BaseModel):
    line: str


class MiniBossDialogueItem(BaseModel):
    round: int
    topic: str
    npc_name: str
    npc_line: str
    context: str
    guide_hint: str


class MiniBossDialoguesResponse(BaseModel):
    source: str
    dialogues: list[MiniBossDialogueItem]


class MiniBossEvaluateRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    round: int = Field(default=1, ge=1, le=5)
    topic: str | None = Field(default="", max_length=200)
    npc_line: str | None = Field(default="", max_length=600)
    current_emotion_tier: int = Field(default=2, ge=1, le=6)


class MiniBossTierInfo(BaseModel):
    id: int
    label: EmotionLabel
    name: str
    description: str
    color: str


class MiniBossEvaluateResponse(BaseModel):
    is_assertive: bool
    score: int
    feedback: str
    boss_reaction: str
    damage_boss: bool
    damage_player: bool
    detected_emotion: EmotionLabel
    confidence: float
    previous_emotion_tier: int
    current_emotion_tier: int
    tier_info: MiniBossTierInfo


class HealthResponse(BaseModel):
    status: str
    model_loaded: bool
    groq_configured: bool
