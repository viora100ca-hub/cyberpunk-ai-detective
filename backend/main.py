import json
from pathlib import Path
from fastapi import FastAPI, HTTPException

app = FastAPI(title="Sector-09 AI Detective API")

BASE_DIR = Path(__file__).resolve().parent.parent
SCENARIOS_DIR = BASE_DIR / "scenarios"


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
