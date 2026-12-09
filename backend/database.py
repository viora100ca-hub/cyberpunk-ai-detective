import os
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import Column, Integer, JSON, String, create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    f"sqlite:///{(BASE_DIR / 'sessions.db').as_posix()}",
)

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class GameSession(Base):
    __tablename__ = "game_sessions"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String(64), unique=True, index=True, nullable=False)
    user_id = Column(String(128), index=True, nullable=True)
    scenario_id = Column(String(64), nullable=False)
    turns_left = Column(Integer, nullable=False)
    defense = Column(Integer, nullable=False)
    status = Column(String(32), nullable=False, default="active")
    discovered_clues = Column(JSON, nullable=False, default=list)
    messages = Column(JSON, nullable=False, default=list)


def _ensure_user_id_column() -> None:
    inspector = inspect(engine)
    if "game_sessions" not in inspector.get_table_names():
        return
    columns = {col["name"] for col in inspector.get_columns("game_sessions")}
    if "user_id" not in columns:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE game_sessions ADD COLUMN user_id VARCHAR(128)"))


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    _ensure_user_id_column()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
