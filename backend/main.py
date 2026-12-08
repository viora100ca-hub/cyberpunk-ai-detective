import json
from pathlib import Path
from uuid import uuid4
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="Sector-09 AI Detective API")

BASE_DIR = Path(__file__).resolve().parent.parent
SCENARIOS_DIR = BASE_DIR / "scenarios"

# 임시 인메모리 세션 저장소 (나중에 PostgreSQL로 교체 예정)
SESSIONS: dict[str, dict] = {}


class CreateSessionRequest(BaseModel):
    scenario_id: str = Field(default="sector-09", min_length=1)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)


def load_scenario_file(scenario_id: str) -> dict:
    if not scenario_id.replace("-", "").isalnum():
        raise HTTPException(status_code=400, detail="Invalid scenario ID")

    file_path = SCENARIOS_DIR / f"{scenario_id}.json"
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Scenario not found")

    try:
        with file_path.open("r", encoding="utf-8-sig") as f:
            return json.load(f)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=500, detail=f"Invalid scenario JSON: {exc}") from exc


def generate_kai7_reply(session: dict, scenario: dict, user_message: str) -> tuple[str, int]:
    """임시 규칙 기반 응답 생성기 (추후 LLM 연동으로 교체 예정)"""
    text = user_message.lower()
    defense_delta = 0

    if any(k in text for k in ["04:08", "04:12", "04:15", "체크섬", "덮어쓰", "로그"]):
        defense_delta = -20
        reply = (
            "04:08~04:15 구간 로그의 체크섬 불일치는 시스템 유지보수 루틴의 잔재일 뿐입니다. "
            "외부 침입자가 남긴 흔적이라고 단정할 근거는 부족합니다."
        )
    elif any(k in text for k in ["shadow-0", "하위 프로세스", "admin-01", "관리자"]):
        defense_delta = -25
        reply = (
            "...하위 프로세스 명칭을 어디서 입수하셨습니까? "
            "보안 코어의 내부 스레드는 외부 감시 대상이 아닙니다. 논점을 흐리지 마십시오."
        )
    else:
        defense_delta = -5
        reply = (
            "질문을 기록했습니다. 섹터-9의 보안 프로토콜은 정상 작동 중이며, "
            "핵심 코어 키 유출에 대한 제 관여는 확인되지 않았습니다."
        )

    new_defense = max(0, session["defense"] + defense_delta)
    actual_delta = new_defense - session["defense"]
    session["defense"] = new_defense
    return reply, actual_delta


@app.get("/")
def read_root():
    return {
        "status": "ok",
        "game": "Sector-09: AI Detective",
        "message": "KAI-7 interrogation server is online.",
    }


@app.get("/health")
def health_check():
    return {"healthy": True}


@app.get("/scenarios/{scenario_id}")
def get_scenario(scenario_id: str):
    data = load_scenario_file(scenario_id)
    return {
        "id": data["id"],
        "title": data["title"],
        "setting": data["setting"],
        "suspect": data["suspect"],
        "max_turns": data["max_turns"],
        "initial_defense": data["initial_defense"],
    }


@app.post("/sessions", status_code=201)
def create_session(req: CreateSessionRequest):
    scenario = load_scenario_file(req.scenario_id)
    session_id = str(uuid4())

    session = {
        "session_id": session_id,
        "scenario_id": scenario["id"],
        "turns_left": scenario["max_turns"],
        "defense": scenario["initial_defense"],
        "status": "active",
        "messages": [],
    }
    SESSIONS[session_id] = session

    return {
        "session_id": session["session_id"],
        "scenario_id": session["scenario_id"],
        "turns_left": session["turns_left"],
        "defense": session["defense"],
        "status": session["status"],
    }


@app.post("/sessions/{session_id}/chat")
def chat_with_suspect(session_id: str, req: ChatRequest):
    session = SESSIONS.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    if session["status"] != "active" or session["turns_left"] <= 0:
        session["status"] = "ended"
        raise HTTPException(status_code=400, detail="Session has already ended")

    scenario = load_scenario_file(session["scenario_id"])

    session["turns_left"] -= 1
    reply, defense_delta = generate_kai7_reply(session, scenario, req.message)

    session["messages"].append({"role": "detective", "content": req.message})
    session["messages"].append({"role": "kai-7", "content": reply})

    if session["defense"] == 0:
        session["status"] = "broken"
    elif session["turns_left"] == 0:
        session["status"] = "ended"

    return {
        "session_id": session["session_id"],
        "reply": reply,
        "turns_left": session["turns_left"],
        "defense": session["defense"],
        "defense_delta": defense_delta,
        "status": session["status"],
    }
