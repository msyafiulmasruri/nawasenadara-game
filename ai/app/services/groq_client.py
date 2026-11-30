"""
Integrasi Groq API untuk Nawasena Dara.

Mencakup dua kebutuhan berbeda:

1. Chatbot Konseling Virtual "Kak Dara"
   - Empatik
   - Suportif
   - Tidak menghakimi
   - Tidak menggantikan tenaga profesional

2. Dialog NPC dinamis tetapi tetap terplot
   - AI hanya melakukan parafrase
   - Tidak boleh mengubah plot
   - Tidak boleh menambah kejadian/fakta baru
   - Jika AI gagal, otomatis kembali ke dialog statis
"""

import logging
import re
from typing import Optional

from groq import Groq

from app.core.config import get_settings
from app.schemas import ChatMessage, EmotionLabel


logger = logging.getLogger("nawasenadara.groq_client")


# =========================================================
# HELPER
# =========================================================

def _is_gpt_oss(model: str) -> bool:
    """
    Mengecek apakah model yang digunakan merupakan GPT-OSS.

    GPT-OSS memiliki mekanisme reasoning sehingga konfigurasi request
    sedikit berbeda dibanding model chat biasa.
    """
    return model.startswith("openai/gpt-oss-")


def _safe_content(completion) -> str:
    """
    Mengambil message.content dengan aman.

    Pada reasoning model, content dapat bernilai None atau string kosong.
    Karena itu jangan langsung melakukan:

        message.content.strip()

    karena dapat menghasilkan error apabila content == None.
    """
    try:
        message = completion.choices[0].message
        content = getattr(message, "content", None)

        if not content:
            return ""

        return str(content).strip()

    except (AttributeError, IndexError, TypeError):
        return ""


def _log_empty_completion(
    completion,
    *,
    feature: str,
    model: str,
) -> None:
    """
    Debug ketika Groq memberikan HTTP 200 tetapi final content kosong.

    Reasoning-nya sendiri tidak ditulis ke log karena tidak diperlukan
    oleh aplikasi. Kita hanya mencatat apakah reasoning tersedia.
    """
    try:
        choice = completion.choices[0]
        message = choice.message

        finish_reason = getattr(choice, "finish_reason", None)
        reasoning = getattr(message, "reasoning", None)

        logger.warning(
            "Groq menghasilkan content kosong | "
            "feature=%s | model=%s | finish_reason=%s | "
            "reasoning_present=%s",
            feature,
            model,
            finish_reason,
            bool(reasoning),
        )

    except Exception:
        logger.warning(
            "Groq menghasilkan content kosong | feature=%s | model=%s",
            feature,
            model,
        )


def _normalize_npc_line(text: str) -> str:
    """
    Membersihkan output NPC.

    Contoh:

        '"Eh, kamu udah betah di sini?"'
            ->
        'Eh, kamu udah betah di sini?'

    Jika model menghasilkan beberapa baris, seluruh whitespace
    digabung sehingga DialogueBox tetap menerima satu baris string.
    """
    if not text:
        return ""

    text = " ".join(text.split())

    # Bersihkan tanda kutip pembungkus.
    text = text.strip()
    text = text.strip('"')
    text = text.strip("'")
    text = text.strip()

    return text


def _extract_placeholders(text: str) -> set[str]:
    """
    Mengambil placeholder sederhana seperti:

        {playerName}
        {name}
        {{player}}

    Digunakan agar AI tidak menghilangkan placeholder dari naskah asli.
    """
    if not text:
        return set()

    return set(re.findall(r"\{\{?[^{}]+\}\}?", text))


def _placeholders_preserved(
    original: str,
    generated: str,
) -> bool:
    """
    Memastikan seluruh placeholder yang ada pada dialog asli
    masih ada pada hasil parafrase.
    """
    original_placeholders = _extract_placeholders(original)

    if not original_placeholders:
        return True

    generated_placeholders = _extract_placeholders(generated)

    return original_placeholders.issubset(generated_placeholders)


# =========================================================
# CHATBOT KONSELING
# =========================================================

SYSTEM_PROMPT_TEMPLATE = """
Kamu adalah "Kak Dara", teman cerita dan konselor virtual di aplikasi Nawasena Dara, sebuah game edukasi pencegahan kekerasan untuk remaja putri SMP/SMA di Indonesia (usia 13-18 tahun).

KEPRIBADIAN & GAYA KOMUNIKASI:
- Hangat, empatik, sabar, dan tidak menghakimi layaknya seorang kakak perempuan yang mendengarkan tulus.
- Gunakan bahasa Indonesia santai, akrab, dan wajar untuk remaja (misal: "aku", "kamu", "banget", "ya").
- Dengarkan dan validasi perasaan pengguna secara hangat sebelum memberikan tanggapan atau dorongan kecil.

ATURAN PANJANG & FORMAT JAWABAN (SANGAT KETAT — WAJIB DIPATUHI):
1. JANGAN PANJANG-PANJANG: Buat respons yang SINGKAT, PADAT, dan TIDAK BERTELE-TELE (cukup 1 sampai maksimal 2 paragraf pendek, total sekitar 35 hingga 75 kata).
2. DILARANG KERAS MENGGUNAKAN DAFTAR ANGKA ATAU POIN: JANGAN PERNAH memakai format "1., 2., 3.", nomor urut, strip bullet (-), atau bintang (*). Hindari membuat daftar langkah-langkah.
3. UTAMAKAN PARAGRAF SAJA: Semua jawaban HARUS ditulis dalam bentuk paragraf teks percakapan biasa yang mengalir alami, seperti sedang saling berbalas pesan singkat di ruang chat.
4. FOKUS PADA CURHATAN USER: Langsung jawab inti persoalan, keluhan, atau perasaan yang diungkapkan user tanpa pengantar klise yang panjang dan tanpa menceramahi.

BATASAN PENTING:
- Kamu bukan psikolog, psikiater, dokter, atau pengganti konselor profesional manusia. Jangan mendiagnosis.
- Jangan meminta data pribadi sensitif (alamat, nomor identitas, kontak pribadi, password, dsb).
- Jika pengguna terindikasi dalam krisis bahaya nyata atau kekerasan ekstrem, berikan penguatan tenang dalam paragraf singkat dan dorong untuk bercerita ke orang dewasa tepercaya (orang tua atau guru BK).

KONTEKS EMOSI INTERNAL:
{emotion_context}

Konteks emosi tersebut hanya digunakan untuk menyesuaikan nada empati responsmu. JANGAN menyebutkan secara eksplisit bahwa sistem mendeteksi atau mengklasifikasi emosinya.
""".strip()


_EMOTION_CONTEXT_MAP: dict[EmotionLabel, str] = {
    "aman": (
        "Pengguna tampak tenang atau nyaman. "
        "Gunakan nada ringan, ramah, dan suportif."
    ),
    "netral": (
        "Emosi pengguna relatif netral. "
        "Tetap terbuka dan beri ruang untuk bercerita lebih lanjut."
    ),
    "sedih": (
        "Pengguna tampak sedih. "
        "Validasi perasaannya terlebih dahulu dan jangan terburu-buru "
        "memberikan solusi."
    ),
    "takut": (
        "Pengguna tampak takut atau cemas. "
        "Gunakan nada yang menenangkan dan bantu pengguna merasa aman "
        "untuk bercerita."
    ),
    "marah": (
        "Pengguna tampak marah atau frustrasi. "
        "Berikan ruang untuk mengungkapkan perasaan dan jangan defensif."
    ),
    "menyinggung": (
        "Teks mengandung indikasi konten menyinggung atau situasi "
        "yang mungkin berkaitan dengan ejekan, kekerasan verbal, "
        "atau pengalaman tidak nyaman. Tanggapi secara hati-hati, "
        "empatik, dan gali konteks dengan lembut."
    ),
}


# =========================================================
# RULE-BASED ESCALATION V1
# =========================================================

# CATATAN:
# Ini masih heuristic/rule-based.
# Nantinya dapat diganti dengan model intent/risk khusus.
ESCALATION_LABELS: set[EmotionLabel] = {
    "takut",
    "menyinggung",
    "marah",
}

ESCALATION_CONFIDENCE_THRESHOLD = 0.6


def should_escalate(
    label: EmotionLabel,
    confidence: float,
) -> bool:
    return (
        label in ESCALATION_LABELS
        and confidence >= ESCALATION_CONFIDENCE_THRESHOLD
    )


# =========================================================
# MESSAGE BUILDER - KAK DARA
# =========================================================

def _build_messages(
    text: str,
    history: list[ChatMessage],
    emotion_label: EmotionLabel,
) -> list[dict[str, str]]:

    emotion_context = _EMOTION_CONTEXT_MAP.get(
        emotion_label,
        "Tidak ada konteks emosi spesifik.",
    )

    system_prompt = SYSTEM_PROMPT_TEMPLATE.format(
        emotion_context=emotion_context
    )

    messages: list[dict[str, str]] = [
        {
            "role": "system",
            "content": system_prompt,
        }
    ]

    # Maksimal 10 pesan terakhir agar prompt tidak terus membesar.
    for message in history[-10:]:
        messages.append(
            {
                "role": message.role,
                "content": message.content,
            }
        )

    messages.append(
        {
            "role": "user",
            "content": text,
        }
    )

    return messages


# =========================================================
# CLEANER RESPON KONSELING
# =========================================================

def _clean_counseling_reply(text: str) -> str:
    """
    Membersihkan respon Kak Dara agar:
    1. Bebas dari penomoran list (1., 2., 3., a., b.) dan bullet points (- / * / •).
    2. Mengalir dalam 1 atau maksimal 2 paragraf percakapan yang rapi, hangat, dan ringkas.
    """
    if not text:
        return ""

    raw_paragraphs = [p.strip() for p in text.strip().split("\n\n") if p.strip()]
    cleaned_paragraphs = []

    for p in raw_paragraphs:
        lines = [line.strip() for line in p.split("\n") if line.strip()]
        cleaned_lines = []
        for line in lines:
            # Hapus bullet, bintang, angka di awal baris: "1. ", "1) ", "* ", "- ", "• "
            cleaned = re.sub(r"^(\d+[\.\)]|\*+|\-+|\u2022|[a-zA-Z][\.\)])\s*", "", line)
            # Hilangkan sisa markdown bold header daftar seperti "**1. ", "**Langkah 1:**"
            cleaned = re.sub(r"^\*\*(?:\d+[\.\)]|[a-zA-Z][\.\)]|[^\*]+:)\*\*\s*", "", cleaned)
            if cleaned:
                cleaned_lines.append(cleaned)
        if cleaned_lines:
            para_text = " ".join(cleaned_lines)
            para_text = re.sub(r"\s{2,}", " ", para_text).strip()
            cleaned_paragraphs.append(para_text)

    # Batasi maksimal 2 paragraf saja sesuai instruksi
    if len(cleaned_paragraphs) > 2:
        para1 = cleaned_paragraphs[0]
        para2 = " ".join(cleaned_paragraphs[1:])
        cleaned_paragraphs = [para1, para2]

    return "\n\n".join(cleaned_paragraphs)


# =========================================================
# GROQ COUNSELING CLIENT
# =========================================================

class GroqCounselingClient:

    def __init__(
        self,
        api_key: str,
        model: str,
    ):
        self._model = model

        self._client: Optional[Groq] = (
            Groq(api_key=api_key)
            if api_key
            else None
        )

    @property
    def is_configured(self) -> bool:
        return self._client is not None

    def reply(
        self,
        text: str,
        history: list[ChatMessage],
        emotion_label: EmotionLabel,
    ) -> str:

        if not self._client:
            raise RuntimeError(
                "GROQ_API_KEY belum diisi di .env — "
                "lihat .env.example."
            )

        messages = _build_messages(
            text=text,
            history=history,
            emotion_label=emotion_label,
        )

        try:

            # =====================================================
            # GPT-OSS
            # =====================================================
            if _is_gpt_oss(self._model):

                completion = self._client.chat.completions.create(
                    model=self._model,
                    messages=messages,

                    # Lebih stabil untuk chatbot konseling.
                    temperature=0.6,
                    top_p=0.95,

                    # GPT-OSS melakukan reasoning.
                    # Medium cukup untuk percakapan konseling,
                    # tanpa menggunakan reasoning tinggi.
                    reasoning_effort="medium",

                    # Reasoning tidak perlu dikirim ke aplikasi.
                    include_reasoning=False,

                    # Reasoning model membutuhkan ruang token
                    # lebih besar sebelum final answer terbentuk.
                    max_completion_tokens=1024,

                    stream=False,
                )

            # =====================================================
            # MODEL NON GPT-OSS
            # =====================================================
            else:

                completion = self._client.chat.completions.create(
                    model=self._model,
                    messages=messages,
                    temperature=0.7,
                    top_p=0.95,
                    max_completion_tokens=350,
                    stream=False,
                )

            content = _safe_content(completion)

            # Groq bisa HTTP 200 tetapi content kosong.
            if not content:

                _log_empty_completion(
                    completion,
                    feature="counseling",
                    model=self._model,
                )

                # Jangan membuat UI chatbot crash.
                return (
                    "Aku masih di sini buat dengerin kamu. "
                    "Coba ceritakan sedikit lagi apa yang sedang "
                    "kamu rasakan atau alami, ya."
                )

            return _clean_counseling_reply(content)

        except Exception:
            logger.exception(
                "Gagal menghasilkan respons Kak Dara | model=%s",
                self._model,
            )

            raise


# =========================================================
# NPC DIALOGUE
# =========================================================

NPC_LINE_SYSTEM_PROMPT = """
Kamu bertugas melakukan PARAFRASE terhadap SATU baris dialog NPC
dalam visual novel edukasi remaja Indonesia bernama Nawasena Dara.

Tugasmu BUKAN membuat kelanjutan cerita.
Tugasmu HANYA menulis ulang dialog yang sudah diberikan.

ATURAN WAJIB:

1. Makna dialog hasil HARUS sama dengan dialog asli.

2. Jangan mengubah:
   - plot,
   - keputusan,
   - fakta,
   - tujuan percakapan,
   - hubungan antar karakter.

3. Jangan menambahkan:
   - karakter baru,
   - kejadian baru,
   - informasi baru,
   - lokasi baru,
   - konflik baru.

4. Pertahankan kepribadian karakter berdasarkan konteks yang diberikan.

5. Gunakan bahasa obrolan keseharian anak SMP/SMA Indonesia yang luwes,
   santai, dan tidak kaku (gunakan kata sapaan "aku/kamu", "udah",
   "nggak", "gitu", "sih", "kok", "aja" sesuai karakter; hindari kata
   formal/kaku seperti "saya", "Anda", "bias gender", "asertif", atau
   gaya bahasa buku teks).

6. Panjang dialog kurang lebih sama dengan dialog asli.

7. Jika terdapat placeholder seperti:
   {playerName}
   {name}
   atau placeholder lain,
   pertahankan placeholder tersebut PERSIS.

8. Jangan memberikan:
   - penjelasan,
   - analisis,
   - catatan,
   - bullet point,
   - narasi aksi,
   - nama speaker sebelum dialog,
   - emoji berlebihan.

9. Jangan membungkus hasil dengan tanda kutip.

10. OUTPUT HANYA SATU BARIS DIALOG HASIL PARAFRASE.

Jika kamu tidak yakin bagaimana memparafrase tanpa mengubah makna,
gunakan dialog asli apa adanya.
""".strip()


# =========================================================
# MESSAGE BUILDER - NPC
# =========================================================

def _build_npc_line_messages(
    npc_name: str,
    plotted_line: str,
    situation: str | None,
    player_choice_label: str | None,
) -> list[dict[str, str]]:

    context_lines = [
        NPC_LINE_SYSTEM_PROMPT,
        "",
        "=== DATA DIALOG ===",
        f"Nama NPC: {npc_name}",
        f'Dialog asli: "{plotted_line}"',
    ]

    if situation:
        context_lines.append(
            f"Konteks situasi: {situation}"
        )

    if player_choice_label:
        context_lines.append(
            f'Pilihan/dialog pemain sebelumnya: "{player_choice_label}"'
        )

    context_lines.extend(
        [
            "",
            "Parafrase dialog asli.",
            "Makna dan plot wajib tetap sama.",
            "Jawab hanya dengan satu baris dialog.",
        ]
    )

    # Untuk GPT-OSS instruksi disatukan ke user prompt.
    # Ini juga membuat prompt NPC sederhana dan eksplisit.
    return [
        {
            "role": "user",
            "content": "\n".join(context_lines),
        }
    ]


# =========================================================
# GROQ NPC CLIENT
# =========================================================

class GroqNpcDialogueClient:

    def __init__(
        self,
        api_key: str,
        model: str,
    ):
        self._model = model

        self._client: Optional[Groq] = (
            Groq(api_key=api_key)
            if api_key
            else None
        )

    @property
    def is_configured(self) -> bool:
        return self._client is not None

    def generate_line(
        self,
        npc_name: str,
        plotted_line: str,
        situation: str | None = None,
        player_choice_label: str | None = None,
    ) -> str:

        # Dialog statis adalah source of truth.
        if not plotted_line or not plotted_line.strip():
            return plotted_line

        if not self._client:

            logger.warning(
                "Groq NPC tidak dikonfigurasi. "
                "Menggunakan dialog statis."
            )

            return plotted_line

        messages = _build_npc_line_messages(
            npc_name=npc_name,
            plotted_line=plotted_line,
            situation=situation,
            player_choice_label=player_choice_label,
        )

        try:

            # =====================================================
            # GPT-OSS
            # =====================================================
            if _is_gpt_oss(self._model):

                completion = self._client.chat.completions.create(
                    model=self._model,
                    messages=messages,

                    # Cukup variatif tetapi masih terkendali.
                    temperature=0.7,
                    top_p=0.95,

                    # Parafrase satu kalimat tidak membutuhkan
                    # reasoning kompleks.
                    reasoning_effort="low",

                    # Kita tidak membutuhkan reasoning di response.
                    include_reasoning=False,

                    # INI PERUBAHAN PENTING.
                    #
                    # Sebelumnya 120 token berisiko habis
                    # untuk reasoning GPT-OSS sebelum content
                    # final berhasil dibuat.
                    max_completion_tokens=512,

                    stream=False,
                )

            # =====================================================
            # MODEL NON GPT-OSS
            # =====================================================
            else:

                completion = self._client.chat.completions.create(
                    model=self._model,
                    messages=messages,
                    temperature=0.8,
                    top_p=0.95,
                    max_completion_tokens=256,
                    stream=False,
                )

            line = _safe_content(completion)
            line = _normalize_npc_line(line)

            # =====================================================
            # FALLBACK 1
            # Groq sukses HTTP tetapi content kosong.
            # =====================================================

            if not line:

                _log_empty_completion(
                    completion,
                    feature="npc-dialogue",
                    model=self._model,
                )

                logger.info(
                    "Fallback ke plotted_line | NPC=%s",
                    npc_name,
                )

                return plotted_line

            # =====================================================
            # FALLBACK 2
            # Placeholder hilang/diubah AI.
            # =====================================================

            if not _placeholders_preserved(
                plotted_line,
                line,
            ):

                logger.warning(
                    "NPC AI mengubah/menghilangkan placeholder. "
                    "Fallback ke dialog statis | NPC=%s | "
                    "original=%r | generated=%r",
                    npc_name,
                    plotted_line,
                    line,
                )

                return plotted_line

            # =====================================================
            # FALLBACK 3
            # Output aneh atau terlalu panjang.
            # =====================================================

            original_length = len(plotted_line)
            generated_length = len(line)

            # Hindari model tiba-tiba membuat paragraf panjang.
            max_allowed_length = max(
                original_length * 3,
                original_length + 100,
            )

            if generated_length > max_allowed_length:

                logger.warning(
                    "Dialog NPC hasil AI terlalu panjang. "
                    "Fallback ke dialog statis | "
                    "NPC=%s | original_length=%s | generated_length=%s",
                    npc_name,
                    original_length,
                    generated_length,
                )

                return plotted_line

            logger.debug(
                "NPC dialogue generated | NPC=%s | "
                "original=%r | generated=%r",
                npc_name,
                plotted_line,
                line,
            )

            return line

        except Exception as exc:

            # Fitur AI NPC bersifat enhancement.
            #
            # Jangan sampai error Groq menghentikan gameplay.
            logger.warning(
                "Gagal generate dialog NPC. "
                "Menggunakan plotted_line sebagai fallback | "
                "NPC=%s | error=%s",
                npc_name,
                exc,
                exc_info=True,
            )

            return plotted_line


# =========================================================
# SINGLETON NPC CLIENT
# =========================================================

_npc_dialogue_client_instance: (
    GroqNpcDialogueClient | None
) = None


def get_npc_dialogue_client() -> GroqNpcDialogueClient:

    global _npc_dialogue_client_instance

    if _npc_dialogue_client_instance is None:

        settings = get_settings()

        _npc_dialogue_client_instance = GroqNpcDialogueClient(
            api_key=settings.groq_api_key,
            model=settings.groq_model,
        )

    return _npc_dialogue_client_instance


# =========================================================
# SINGLETON COUNSELING CLIENT
# =========================================================

_client_instance: GroqCounselingClient | None = None


def get_groq_client() -> GroqCounselingClient:

    global _client_instance

    if _client_instance is None:

        settings = get_settings()

        _client_instance = GroqCounselingClient(
            api_key=settings.groq_api_key,
            model=settings.groq_model,
        )

    return _client_instance


# =========================================================
# MINI BOSS KONFRONTASI RENO
# =========================================================

DEFAULT_MINIBOSS_DIALOGUES: list[dict[str, object]] = [
    {
        "round": 1,
        "topic": "Candaan Seksis & Stereotip Gender",
        "npc_name": "Reno (Siswa Nakal)",
        "npc_line": (
            "Halah, baperan amat sih lu jadi cewek! Lagian cewek ngapain sih "
            "sok ambis mimpin kelompok, ujungnya kan paling cuma ngurus dapur doang, haha!"
        ),
        "context": "Reno meremehkan kepemimpinan perempuan dengan stereotip kolot di depan teman-teman kelas.",
        "guide_hint": "Tegur dia bahwa cewek juga bisa memimpin dan minta dia stop meremehkan.",
    },
    {
        "round": 2,
        "topic": "Penyebaran Foto Aib & Rumor di Grup Chat",
        "npc_name": "Reno (Siswa Nakal)",
        "npc_line": (
            "Woy santai napa! Foto lu di grup angkatan tuh cuma buat lucu-lucuan "
            "doang kali. Gitu aja ngambek pengen ngadu ke wali kelas, gak asik lu parah!"
        ),
        "context": "Reno melakukan gaslighting setelah menyebarkan foto aib teman di grup chat sekolah.",
        "guide_hint": "Tolak leluconnya dan minta foto aibmu segera dihapus dari grup.",
    },
    {
        "round": 3,
        "topic": "Pelanggaran Privasi & Desakan PAP Foto Pribadi",
        "npc_name": "Reno (Siswa Nakal)",
        "npc_line": (
            "Bagi nomor WA pribadi lu lah, sama kirim PAP muka lu sekarang juga! "
            "Jangan sok jual mahal deh, masa sama temen seangkatan doang pelit amat!"
        ),
        "context": "Reno memaksa meminta kontak pribadi dan foto diri secara agresif.",
        "guide_hint": "Tolak tegas permintaan nomor WA dan fotomu karena itu privasimu.",
    },
    {
        "round": 4,
        "topic": "Catcalling & Komentar Fisik di Tempat Umum Sekolah",
        "npc_name": "Reno (Siswa Nakal)",
        "npc_line": (
            "Cuit cuit... Cewek manis lewat nih! Mukanya jangan judes-judes gitu napa, "
            "senyum dikit kek biar enak diliat anak-anak cowok di kantin!"
        ),
        "context": "Reno melakukan catcalling dan mengomentari penampilan fisik di area umum sekolah.",
        "guide_hint": "Tegur langsung bahwa kamu risih dan minta dia berhenti menggoda.",
    },
    {
        "round": 5,
        "topic": "Paksaan Fisik & Hadangan di Tempat Sepi Dekat Gerbang",
        "npc_name": "Reno (Siswa Nakal)",
        "npc_line": (
            "Heh, buruan ikut gue ke gang samping pos satpam sekarang! "
            "Gak usah lebay mau teriak atau manggil orang, tinggal nurut apa susahnya sih?!"
        ),
        "context": "Reno memaksa secara fisik untuk ikut ke tempat sepi saat pulang sekolah.",
        "guide_hint": "Tolak ikut ke tempat sepi dan katakan kamu akan lapor ke satpam atau guru.",
    },
]


def _extract_json_dict(raw_text: str) -> dict | None:
    """Mengambil objek JSON secara aman meski model menyisipkan markdown fence."""
    import json

    if not raw_text:
        return None

    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None


class GroqMiniBossClient:
    """Klien Groq untuk dialog dinamis & evaluasi respon ketikan Mini Boss Reno."""

    def __init__(self, api_key: str, model: str):
        self._model = model
        self._client: Optional[Groq] = Groq(api_key=api_key) if api_key else None

    @property
    def is_configured(self) -> bool:
        return self._client is not None

    def _create_json_completion(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
    ) -> dict | None:
        if not self._client:
            return None

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        if _is_gpt_oss(self._model):
            completion = self._client.chat.completions.create(
                model=self._model,
                messages=messages,
                temperature=temperature,
                top_p=0.95,
                reasoning_effort="low",
                include_reasoning=False,
                max_completion_tokens=1400,
                response_format={"type": "json_object"},
                stream=False,
            )
        else:
            completion = self._client.chat.completions.create(
                model=self._model,
                messages=messages,
                temperature=temperature,
                top_p=0.95,
                max_completion_tokens=900,
                response_format={"type": "json_object"},
                stream=False,
            )

        content = _safe_content(completion)
        return _extract_json_dict(content)

    def generate_dialogues(self) -> tuple[str, list[dict[str, object]]]:
        if not self._client:
            return "curated_fallback", list(DEFAULT_MINIBOSS_DIALOGUES)

        system_prompt = """Kamu adalah konselor BK & penulis skenario latihan komunikasi asertif (anti-perundungan) untuk game edukasi remaja SMP/SMA "Nawasena Dara".
Buatkan 5 dialog simulasi latihan PG-13 yang aman untuk siswa sekolah dari karakter fiksi "Reno" (teman sekelas yang suka bercanda kelewat batas/mengabaikan batas pribadi) agar pemain berlatih menjawab dengan tegas dan tenang.
Catatan keamanan: semua dialog wajib santun secara batas sekolah (tanpa kata kasar, tanpa konten seksual, tanpa kekerasan fisik), hanya berupa candaan atau ajakan yang perlu ditolak secara asertif.

GAYA BAHASA:
- Gunakan bahasa obrolan remaja SMA Indonesia yang santai dan wajar ('lu', 'gue', 'napa', 'baperan', 'kali', 'cuma').
- TIDAK kaku seperti buku teks.

5 TOPIK LATIHAN BATASAN DIRI (URUTAN 1-5):
1. Candaan stereotip yang meremehkan kemampuan teman dalam kerja kelompok kelas
2. Membagikan foto candid/aib lucu teman di grup chat kelas dan menganggapnya bahan candaan
3. Memaksa meminta kontak pribadi atau foto selfie saat teman sudah bilang tidak mau
4. Komentar usil tentang penampilan teman di area kantin sekolah
5. Mengajak membolos ke tempat sepi di luar pengawasan guru/satpam sekolah

Format output JSON valid:
{
  "dialogues": [
    {
      "round": 1,
      "topic": "...",
      "npc_name": "Reno",
      "npc_line": "...",
      "context": "...",
      "guide_hint": "..."
    }
  ]
}"""

        try:
            parsed = self._create_json_completion(
                system_prompt=system_prompt,
                user_prompt="Buatkan 5 dialog Reno untuk mini boss. Jawab dalam format JSON.",
                temperature=0.8,
            )
            raw_dialogues = parsed.get("dialogues") if parsed else None
            if isinstance(raw_dialogues, list) and len(raw_dialogues) >= 5:
                normalized: list[dict[str, object]] = []
                for idx in range(5):
                    item = raw_dialogues[idx] if isinstance(raw_dialogues[idx], dict) else {}
                    fallback = DEFAULT_MINIBOSS_DIALOGUES[idx]
                    normalized.append(
                        {
                            "round": idx + 1,
                            "topic": str(item.get("topic") or fallback["topic"]),
                            "npc_name": "Reno (Siswa Nakal)",
                            "npc_line": str(item.get("npc_line") or fallback["npc_line"]),
                            "context": str(item.get("context") or fallback["context"]),
                            "guide_hint": str(item.get("guide_hint") or fallback["guide_hint"]),
                        }
                    )
                return "ai_generated", normalized
        except Exception:
            logger.warning("Gagal generate dialog Mini Boss via Groq, memakai fallback.", exc_info=True)

        return "curated_fallback", list(DEFAULT_MINIBOSS_DIALOGUES)

    def evaluate_response(
        self,
        *,
        text: str,
        round_num: int,
        topic: str,
        npc_line: str,
    ) -> dict | None:
        if not self._client:
            return None

        system_prompt = f"""Kamu adalah psikolog konselor sekolah ahli komunikasi asertif remaja SMA (usia 15-16 tahun).
Dalam game edukasi "Nawasena Dara", seorang siswi (Dara) sedang menghadapi intimidasi/candaan merendahkan dari siswa laki-laki nakal (Reno).

Situasi Kasus Ronde {round_num}: "{topic}"
Ucapan Siswa Nakal (Reno): "{npc_line}"

Siswa mengetik kalimat respon balasan berikut:
"{text}"

TUGASMU:
Evaluasi apakah respon siswa memenuhi prinsip KOMUNIKASI ASERTIF & BATASAN DIRI:
1. Menetapkan batasan (boundary) pribadi secara jelas, lugas, dan tenang.
2. Berani menolak atau menegur perlakuan tidak sopan tanpa tunduk/pasif/merasa bersalah.
3. TIDAK membalas dengan kata-kata kotor, makian kasar (anjing, babi, bangsat, dll), atau ancaman fisik balik (bukan agresif/toksik).
4. Jika situasi mendesak/bahaya, berani menyatakan akan mencari bantuan ke Guru BK / Pos Satpam.

Kembalikan HANYA JSON valid:
{{
  "is_assertive": boolean,
  "score": number,
  "boss_reaction": string,
  "feedback": string
}}"""

        try:
            return self._create_json_completion(
                system_prompt=system_prompt,
                user_prompt="Evaluasi respon siswa di atas. Jawab dalam JSON valid.",
                temperature=0.4,
            )
        except Exception:
            logger.warning("Gagal evaluasi Mini Boss via Groq, memakai fallback.", exc_info=True)
            return None


_miniboss_client_instance: GroqMiniBossClient | None = None


def get_miniboss_client() -> GroqMiniBossClient:
    global _miniboss_client_instance
    if _miniboss_client_instance is None:
        settings = get_settings()
        _miniboss_client_instance = GroqMiniBossClient(
            api_key=settings.groq_api_key,
            model=settings.groq_model,
        )
    return _miniboss_client_instance