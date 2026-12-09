from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
from uuid import uuid4
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import GameSession, get_db, init_db
from llm import generate_turn_with_ai

BASE_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = Path(__file__).resolve().parent
SCENARIOS_DIR = BASE_DIR / "scenarios"
load_dotenv(BACKEND_DIR / ".env")

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Sector-09 AI Detective API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CreateSessionRequest(BaseModel):
    scenario_id: str = Field(default="project-echo", min_length=1)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)


class VerdictRequest(BaseModel):
    decision: str = Field(..., min_length=1, max_length=64)


def verify_google_user(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Google login required")

    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Empty Google ID token")

    if not GOOGLE_CLIENT_ID or GOOGLE_CLIENT_ID.startswith("여기에_"):
        raise HTTPException(status_code=500, detail="GOOGLE_CLIENT_ID is not configured on backend")

    try:
        claims = google_id_token.verify_oauth2_token(
            token,
            google_requests.Request(),
            GOOGLE_CLIENT_ID,
        )
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Invalid Google token: {exc}") from exc

    sub = claims.get("sub")
    if not sub:
        raise HTTPException(status_code=401, detail="Missing subject claim in token")

    return {
        "user_id": f"google:{sub}",
        "email": claims.get("email", ""),
        "name": claims.get("name", ""),
    }


def get_owned_session(db: Session, session_id: str, user_id: str) -> GameSession:
    db_session = db.query(GameSession).filter(GameSession.session_id == session_id).first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    if db_session.user_id != user_id:
        raise HTTPException(status_code=403, detail="Access denied for this session")
    return db_session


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


def build_verdict_summary(status: str, decision: str, suspect_name: str, clues_count: int) -> dict:
    labels = {
        "purge": ("소거 프로토콜 실행 (PURGE)", f"{suspect_name} 코어 및 잔존 데이터 소거 완료. 확보 핵심 단서 {clues_count}건 기록됨."),
        "isolation": ("영구 격리 이관 (PERMANENT ISOLATION)", f"{suspect_name} 완전 격리 유지 및 FIA 보안 보관소 이관 확정. 확보 핵심 단서 {clues_count}건 기록됨."),
        "lockdown": ("강제 포트 봉쇄 (HARD LOCKDOWN)", f"심문 종료에 따른 {suspect_name} 서브넷 포트 즉시 봉쇄. 미확보 단서 상태로 현장 기록 봉인."),
        "emergency_wipe": ("비상 소거 지시 (EMERGENCY WIPE)", f"블랙월 신호 잔재 확산 방지를 위해 {suspect_name} 비상 초기화 보고 및 실행."),
    }
    if decision not in labels:
        raise HTTPException(status_code=400, detail="Invalid verdict decision")

    if status == "won" and decision not in ("purge", "isolation"):
        raise HTTPException(status_code=400, detail="Decision does not match WON state")
    if status == "lost" and decision not in ("lockdown", "emergency_wipe"):
        raise HTTPException(status_code=400, detail="Decision does not match LOST state")
    if status not in ("won", "lost"):
        raise HTTPException(status_code=400, detail="Verdict is only available after interrogation ends")

    title, summary = labels[decision]
    return {
        "decision": decision,
        "title": title,
        "summary": summary,
    }


def evaluate_turn(db_session: GameSession, scenario: dict, user_message: str) -> dict:
    clues = scenario.get("clues", [])
    secret = scenario.get("secret", {})
    clue_map = {c["id"]: c for c in clues if "id" in c}

    current_clues = list(db_session.discovered_clues or [])
    known_ids = {c["id"] for c in current_clues}

    existing_messages = list(db_session.messages or [])
    minor_notes: list[str] = [
        m["content"] for m in existing_messages if m.get("role") == "note" and m.get("content")
    ]

    provisional_status = "won" if db_session.defense == 0 else ("lost" if db_session.turns_left == 0 else "active")
    fallback_reply = (
        "내부 기록은 규정대로 유지되고 있으며, 제 입장은 달라지지 않습니다. "
        "더 캐낼 게 있다고 생각하신다면 근거를 대보시죠."
    )

    ai_result = generate_turn_with_ai(
        scenario=scenario,
        user_message=user_message,
        turns_left=db_session.turns_left,
        defense=db_session.defense,
        status=provisional_status,
        already_found_ids=list(known_ids),
        fallback_reply=fallback_reply,
        fallback_clue_ids=[],
        fallback_minor_note=None,
    )

    newly_found_clues: list[dict] = []
    for cid in ai_result["matched_clue_ids"]:
        if cid not in known_ids and cid in clue_map:
            clue_summary = {"id": cid, "title": clue_map[cid].get("title", cid)}
            current_clues.append(clue_summary)
            newly_found_clues.append(clue_summary)
            known_ids.add(cid)

    db_session.discovered_clues = current_clues

    if newly_found_clues:
        raw_delta = -20 * len(newly_found_clues)
    else:
        raw_delta = -7

    prev_defense = db_session.defense
    new_defense = max(0, prev_defense + raw_delta)
    actual_delta = new_defense - prev_defense
    db_session.defense = new_defense

    confession_text = None
    if new_defense == 0:
        db_session.status = "won"
        confession_text = secret.get("confession", "진실이 밝혀졌습니다.")
    elif db_session.turns_left == 0:
        db_session.status = "lost"
    else:
        db_session.status = "active"

    added_note = ai_result.get("minor_note")
    if added_note and added_note not in minor_notes:
        minor_notes.append(added_note)

    return {
        "reply": ai_result["reply"],
        "defense_delta": actual_delta,
        "newly_found_clues": newly_found_clues,
        "confession": confession_text,
        "minor_note": added_note,
        "minor_notes": minor_notes,
    }


@app.get("/")
def read_root():
    return {
        "status": "ok",
        "game": "Sector-09: AI Detective",
        "message": "Interrogation server is online.",
    }


@app.get("/health")
def health_check():
    return {"healthy": True}


@app.get("/auth/config")
def get_auth_config():
    configured = bool(GOOGLE_CLIENT_ID and not GOOGLE_CLIENT_ID.startswith("여기에_"))
    return {
        "google_client_id": GOOGLE_CLIENT_ID if configured else "",
        "configured": configured,
    }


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
        "intel": data.get("intel", []),
    }


@app.get("/sessions")
def list_sessions(
    limit: int = 20,
    user: dict = Depends(verify_google_user),
    db: Session = Depends(get_db),
):
    safe_limit = max(1, min(limit, 100))
    order_col = getattr(GameSession, "id", None)
    query = db.query(GameSession).filter(GameSession.user_id == user["user_id"])
    if order_col is not None:
        query = query.order_by(order_col.desc())
    rows = query.limit(safe_limit).all()

    return {
        "user": {"email": user["email"], "name": user["name"]},
        "sessions": [
            {
                "session_id": row.session_id,
                "scenario_id": row.scenario_id,
                "status": row.status,
                "turns_left": row.turns_left,
                "defense": row.defense,
                "clues_count": len(row.discovered_clues or []),
                "messages_count": len(row.messages or []),
            }
            for row in rows
        ],
    }


@app.post("/sessions", status_code=201)
def create_session(
    req: CreateSessionRequest,
    user: dict = Depends(verify_google_user),
    db: Session = Depends(get_db),
):
    scenario = load_scenario_file(req.scenario_id)
    session_id = str(uuid4())

    db_session = GameSession(
        session_id=session_id,
        user_id=user["user_id"],
        scenario_id=scenario["id"],
        turns_left=scenario["max_turns"],
        defense=scenario["initial_defense"],
        status="active",
        discovered_clues=[],
        messages=[],
    )
    db.add(db_session)
    db.commit()
    db.refresh(db_session)

    return {
        "session_id": db_session.session_id,
        "scenario_id": db_session.scenario_id,
        "turns_left": db_session.turns_left,
        "defense": db_session.defense,
        "status": db_session.status,
        "discovered_clues": db_session.discovered_clues,
        "minor_notes": [],
        "verdict": None,
    }


@app.get("/sessions/{session_id}")
def get_session(
    session_id: str,
    user: dict = Depends(verify_google_user),
    db: Session = Depends(get_db),
):
    db_session = get_owned_session(db, session_id, user["user_id"])
    scenario = load_scenario_file(db_session.scenario_id)
    confession_text = (
        scenario.get("secret", {}).get("confession")
        if db_session.status == "won"
        else None
    )

    all_msgs = list(db_session.messages or [])
    chat_messages = [m for m in all_msgs if m.get("role") in ("detective", "suspect")]
    minor_notes = [m["content"] for m in all_msgs if m.get("role") == "note" and m.get("content")]
    verdict_entries = [m for m in all_msgs if m.get("role") == "verdict"]
    verdict_data = verdict_entries[-1].get("verdict") if verdict_entries else None

    return {
        "session_id": db_session.session_id,
        "scenario_id": db_session.scenario_id,
        "scenario_title": scenario.get("title"),
        "scenario_setting": scenario.get("setting"),
        "suspect_name": scenario.get("suspect", {}).get("name", "ECHO-7"),
        "initial_defense": scenario.get("initial_defense", 100),
        "turns_left": db_session.turns_left,
        "defense": db_session.defense,
        "status": db_session.status,
        "discovered_clues": db_session.discovered_clues or [],
        "messages": chat_messages,
        "minor_notes": minor_notes,
        "confession": confession_text,
        "verdict": verdict_data,
    }


@app.post("/sessions/{session_id}/chat")
def chat_with_suspect(
    session_id: str,
    req: ChatRequest,
    user: dict = Depends(verify_google_user),
    db: Session = Depends(get_db),
):
    db_session = get_owned_session(db, session_id, user["user_id"])

    if db_session.status != "active" or db_session.turns_left <= 0:
        if db_session.status == "active":
            db_session.status = "lost"
            db.commit()
        raise HTTPException(status_code=400, detail="Session has already ended")

    scenario = load_scenario_file(db_session.scenario_id)

    db_session.turns_left -= 1
    result = evaluate_turn(db_session, scenario, req.message)

    updated_messages = list(db_session.messages or [])
    updated_messages.append({"role": "detective", "content": req.message})
    updated_messages.append({"role": "suspect", "content": result["reply"]})
    if result.get("minor_note"):
        updated_messages.append({"role": "note", "content": result["minor_note"]})
    db_session.messages = updated_messages

    db.commit()
    db.refresh(db_session)

    return {
        "session_id": db_session.session_id,
        "reply": result["reply"],
        "turns_left": db_session.turns_left,
        "defense": db_session.defense,
        "defense_delta": result["defense_delta"],
        "discovered_clues": db_session.discovered_clues,
        "newly_found_clues": result["newly_found_clues"],
        "minor_notes": result["minor_notes"],
        "confession": result["confession"],
        "status": db_session.status,
    }


@app.post("/sessions/{session_id}/verdict")
def submit_verdict(
    session_id: str,
    req: VerdictRequest,
    user: dict = Depends(verify_google_user),
    db: Session = Depends(get_db),
):
    db_session = get_owned_session(db, session_id, user["user_id"])
    scenario = load_scenario_file(db_session.scenario_id)
    suspect_name = scenario.get("suspect", {}).get("name", "ECHO-7")
    clues_count = len(db_session.discovered_clues or [])

    verdict_data = build_verdict_summary(
        status=db_session.status,
        decision=req.decision.strip(),
        suspect_name=suspect_name,
        clues_count=clues_count,
    )

    updated_messages = [
        m for m in (db_session.messages or []) if m.get("role") != "verdict"
    ]
    updated_messages.append({
        "role": "verdict",
        "content": verdict_data["title"],
        "verdict": verdict_data,
    })
    db_session.messages = updated_messages

    db.commit()
    db.refresh(db_session)

    return {
        "session_id": db_session.session_id,
        "status": db_session.status,
        "verdict": verdict_data,
    }
