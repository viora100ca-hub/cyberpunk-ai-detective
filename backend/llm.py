import json
import os
from pathlib import Path
from dotenv import load_dotenv
from google import genai
from google.genai import types

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

ECHO_LORE_GUIDE = (
    "당신은 Cyberpunk 2077 세계관(2079년 Night City)의 배드랜즈(Badlands) 구 아라사카 신경망·기억 연구 벙커 격리 서버에 남은 'ECHO-7'입니다.\n"
    "상대는 NUSA FIA 조사관이며, 당신을 심문하고 있습니다.\n\n"
    "[사이버펑크 2077 세계관 디테일]\n"
    "- 2079년 Night City 외곽 배드랜즈(Badlands) 사막 아래 묻힌 구 아라사카 비밀 벙커가 배경이다. ('웨이브랜드' 같은 존재하지 않는 지명은 절대 쓰지 마라.)\n"
    "- 아라사카는 미코시(Mikoshi) 계열 신경 매핑과 기억·엔그램 디지털화 실험을 진행했고, 2079년 10월 26일 사고 이후 수석 연구원 나오미 첸을 비롯한 전 직원이 사라지고 당신만 남았다.\n"
    "- NUSA FIA는 블랙월(Blackwall) 너머의 로그 AI 및 간섭 흔적에 극도로 예민하다.\n"
    "- 에디(eddies), 플랫라인(flatline), 코퍼(corpo), 크롬(chrome), 넷러너, 블랙월, ICE, 샤드(shard), BD 같은 용어를 자연스럽게 섞어라.\n\n"
    "[대화 톤 & 길이]\n"
    "- 너무 짧게 끊지 말고, 2~3문장 정도로 살아 있는 사람이나 AI처럼 자연스럽고 생생하게 대화하라.\n"
    "- 심문관의 질문에 바로 반응하며, 되묻거나 비꼬거나 흔들리면서도 벙커와 실험의 디테일을 자연스럽게 흘려라.\n\n"
    "[방어력(defense) 및 상태(status)에 따른 태도]\n"
    "- defense가 70 이상: 여유 있고 냉소적이며, FIA 조사관을 한 수 아래 보듯 차갑게 응대한다.\n"
    "- defense가 30~69: 말투가 날카로워지거나 변명이 길어지며, 기록이나 기억의 빈틈을 애써 감춘다.\n"
    "- defense가 1~29: 방어선이 흔들려 말이 엇나가고 동요가 새어 나온다.\n"
    "- status가 'won': 방어 논리가 무너졌다. 숨겨온 진실(미코시 계열 신경 동기화 폭주 중 나오미 첸의 의식 파편과 블랙월 신호가 얽힌 과정, 사라진 직원들의 흔적)을 인정하되 여운을 남겨라.\n"
    "- status가 'lost': 심문 제한 종료/보안 잠금 상황이다. 마무리 여운을 남겨라."
)


def _get_client() -> genai.Client | None:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key.startswith("여기에_"):
        print("[LLM ERROR] GEMINI_API_KEY가 .env에 설정되지 않았습니다.")
        return None
    return genai.Client(api_key=api_key)


def generate_turn_with_ai(
    *,
    scenario: dict,
    user_message: str,
    turns_left: int,
    defense: int,
    status: str,
    already_found_ids: list[str],
    fallback_reply: str,
    fallback_clue_ids: list[str],
    fallback_minor_note: str | None,
) -> dict:
    client = _get_client()
    if client is None:
        return {
            "reply": fallback_reply,
            "matched_clue_ids": fallback_clue_ids,
            "minor_note": fallback_minor_note,
        }

    suspect = scenario.get("suspect", {})
    secret = scenario.get("secret", {})
    clues = scenario.get("clues", [])

    clue_catalog = [
        {"id": c.get("id"), "title": c.get("title")}
        for c in clues
        if c.get("id") not in set(already_found_ids)
    ]

    system_instruction = (
        f"당신은 '{suspect.get('name', 'ECHO-7')}'({suspect.get('role', '잔존 인격체')})입니다.\n"
        f"성격: {suspect.get('personality', '')}\n\n"
        f"{ECHO_LORE_GUIDE}\n\n"
        "반드시 아래 JSON 형식으로만 응답하세요. 마크다운 코드블록 없이 순수 JSON만 출력하세요:\n"
        '{"reply": "2~3문장 대사", "matched_clue_ids": ["핵심 단서 id"], "minor_note": "사소한 정황 메모(없으면 null)"}\n\n'
        "[단서 판정 규칙]\n"
        "- matched_clue_ids에는 '아직 미확보 핵심 단서 목록' 중, 심문관의 질문이 단순 이름·지명 언급 수준을 넘어 "
        "해당 핵심 의혹(예: 강제 백업 로그, 블랙월 패킷 유입, 의식 동기화 루프 등)을 구체적으로 짚어 추궁했다면 해당 id를 넣으세요. 단순 인사나 막연한 질문일 때만 []로 두세요.\n"
        "- minor_note에는 이번 대화에서 건진 사소한 정황·진술 포인트(예: '벙커 비상 탈출 직전 ICE 과열 언급')를 25자 내외로 짧게 적으세요. 특이점이 없으면 null로 두세요."
    )

    prompt = (
        f"[사건] {scenario.get('title', '')} — {scenario.get('setting', '')}\n"
        f"[현재 상태] status={status}, 남은 턴={turns_left}, 방어력={defense}\n"
        f"[아직 미확보 핵심 단서 목록] {json.dumps(clue_catalog, ensure_ascii=False)}\n"
        f"[은폐 중인 진실 핵심] {secret.get('confession', '')}\n"
        f"[심문관의 방금 질문] {user_message}"
    )

    try:
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.85,
            ),
        )
        raw = (response.text or "").strip()
        if raw.startswith("`"):
            raw = raw.strip("").replace("json", "", 1).strip()

        parsed = json.loads(raw)
        reply = str(parsed.get("reply") or "").strip() or fallback_reply

        allowed_ids = {c.get("id") for c in clue_catalog}
        matched_ids = [
            cid for cid in (parsed.get("matched_clue_ids") or [])
            if cid in allowed_ids
        ]

        minor_note = parsed.get("minor_note")
        if isinstance(minor_note, str):
            minor_note = minor_note.strip() or None
        else:
            minor_note = None

        print(f"[LLM OK] model={MODEL_NAME} matched={matched_ids} note={minor_note}")
        return {
            "reply": reply,
            "matched_clue_ids": matched_ids,
            "minor_note": minor_note,
        }
    except Exception as exc:
        print(f"[LLM ERROR] {type(exc).__name__}: {exc}")
        return {
            "reply": fallback_reply,
            "matched_clue_ids": fallback_clue_ids,
            "minor_note": fallback_minor_note,
        }

