"""
테트리스 백엔드 (FastAPI + SQLite)

- 이메일 + 비밀번호 회원가입 / 로그인
- 플레이 점수 기록 저장
- 전체 사용자 중 최고 점수 조회

DB는 SQLite 파일(tetris.db) 하나로, 이 파일이 없으면 첫 실행 시 자동 생성된다.
실행: uvicorn main:app --reload --port 8000
"""

import hashlib
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, EmailStr, Field

# ---------------------------------------------------------------------------
# 경로 설정
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent          # main.py가 있는 폴더
DB_PATH = BASE_DIR / "tetris.db"                     # SQLite 파일 위치


def _find_frontend() -> Path:
    """index.html을 같은 폴더 → 상위 폴더 순으로 찾는다.
    (로컬은 backend/ 안이라 ../index.html, 배포는 같은 폴더에 둠 → 둘 다 대응)"""
    for candidate in (BASE_DIR / "index.html", BASE_DIR.parent / "index.html"):
        if candidate.exists():
            return candidate
    return BASE_DIR / "index.html"


FRONTEND_PATH = _find_frontend()                     # 게임 화면 파일


# ---------------------------------------------------------------------------
# DB 유틸
# ---------------------------------------------------------------------------
def get_conn() -> sqlite3.Connection:
    """요청마다 새 DB 연결을 연다. row_factory로 컬럼명 접근을 가능하게 한다."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row          # row["email"] 형태로 접근 가능
    conn.execute("PRAGMA foreign_keys = ON")  # FK 제약 활성화
    return conn


def init_db() -> None:
    """필요한 테이블이 없으면 만든다. (앱 시작 시 1회 호출)"""
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                email         TEXT    NOT NULL UNIQUE,
                password_hash TEXT    NOT NULL,   -- 'salt$hash' 형식 (평문 저장 금지)
                created_at    TEXT    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS scores (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER NOT NULL,
                score      INTEGER NOT NULL,
                lines      INTEGER NOT NULL DEFAULT 0,
                level      INTEGER NOT NULL DEFAULT 1,
                created_at TEXT    NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token      TEXT    PRIMARY KEY,
                user_id    INTEGER NOT NULL,
                created_at TEXT    NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id)
            );
            """
        )


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# 비밀번호 해시 (표준 라이브러리만 사용)
# ---------------------------------------------------------------------------
def hash_password(password: str) -> str:
    """사용자별 랜덤 salt + PBKDF2-HMAC-SHA256 으로 비밀번호를 해시한다."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """저장된 'salt$hash' 와 입력 비밀번호를 비교한다."""
    try:
        salt, expected = stored.split("$", 1)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
    # timing-safe 비교
    return secrets.compare_digest(digest.hex(), expected)


# ---------------------------------------------------------------------------
# 요청/응답 모델
# ---------------------------------------------------------------------------
class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=4, max_length=128)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class ScoreIn(BaseModel):
    score: int = Field(ge=0)
    lines: int = Field(ge=0, default=0)
    level: int = Field(ge=1, default=1)


# ---------------------------------------------------------------------------
# 앱 + CORS
# ---------------------------------------------------------------------------
app = FastAPI(title="Tetris Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "https://707extream.github.io",  # 배포된 프론트(클라우드 배포 시 대비)
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup() -> None:
    init_db()


# ---------------------------------------------------------------------------
# 인증 의존성: Authorization: Bearer <token> 헤더로 사용자 식별
# ---------------------------------------------------------------------------
def get_current_user(authorization: str = Header(default="")) -> sqlite3.Row:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    token = authorization[len("Bearer "):].strip()
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT users.id AS id, users.email AS email
            FROM sessions JOIN users ON users.id = sessions.user_id
            WHERE sessions.token = ?
            """,
            (token,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="유효하지 않은 세션입니다. 다시 로그인하세요.")
    return row


# ---------------------------------------------------------------------------
# API 엔드포인트
# ---------------------------------------------------------------------------
@app.post("/api/register")
def register(body: RegisterIn):
    email = body.email.lower()
    with get_conn() as conn:
        exists = conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone()
        if exists:
            raise HTTPException(status_code=409, detail="이미 가입된 이메일입니다.")
        conn.execute(
            "INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)",
            (email, hash_password(body.password), now_iso()),
        )
    return {"message": "회원가입 완료", "email": email}


@app.post("/api/login")
def login(body: LoginIn):
    email = body.email.lower()
    with get_conn() as conn:
        user = conn.execute(
            "SELECT id, password_hash FROM users WHERE email = ?", (email,)
        ).fetchone()
        if user is None or not verify_password(body.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="이메일 또는 비밀번호가 올바르지 않습니다.")
        token = secrets.token_hex(32)
        conn.execute(
            "INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)",
            (token, user["id"], now_iso()),
        )
    return {"token": token, "email": email}


@app.post("/api/logout")
def logout(authorization: str = Header(default="")):
    if authorization.startswith("Bearer "):
        token = authorization[len("Bearer "):].strip()
        with get_conn() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    return {"message": "로그아웃 되었습니다."}


@app.get("/api/me")
def me(user: sqlite3.Row = Depends(get_current_user)):
    return {"id": user["id"], "email": user["email"]}


@app.post("/api/scores")
def submit_score(body: ScoreIn, user: sqlite3.Row = Depends(get_current_user)):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO scores (user_id, score, lines, level, created_at) VALUES (?, ?, ?, ?, ?)",
            (user["id"], body.score, body.lines, body.level, now_iso()),
        )
        # 이 사용자의 개인 최고 점수도 함께 반환
        best = conn.execute(
            "SELECT MAX(score) AS best FROM scores WHERE user_id = ?", (user["id"],)
        ).fetchone()
    return {"message": "점수 저장 완료", "my_best": best["best"] or 0}


@app.get("/api/leaderboard")
def leaderboard(limit: int = 50):
    """플레이한 모든 사람의 점수 기록을 점수 높은 순으로 반환한다 (전광판용)."""
    limit = max(1, min(limit, 200))  # 과도한 조회 방지
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT users.email AS email, scores.score AS score,
                   scores.lines AS lines, scores.level AS level,
                   scores.created_at AS created_at
            FROM scores JOIN users ON users.id = scores.user_id
            ORDER BY scores.score DESC, scores.created_at ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/leaderboard/top")
def leaderboard_top():
    """전체 사용자 중 최고 점수 1건을 반환한다. 기록이 없으면 null."""
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT users.email AS email, scores.score AS score, scores.created_at AS created_at
            FROM scores JOIN users ON users.id = scores.user_id
            ORDER BY scores.score DESC, scores.created_at ASC
            LIMIT 1
            """
        ).fetchone()
    if row is None:
        return {"email": None, "score": 0}
    return {"email": row["email"], "score": row["score"], "created_at": row["created_at"]}


# ---------------------------------------------------------------------------
# 프론트엔드 서빙 (같은 출처에서 게임 + API 제공 → CORS 불필요)
# ---------------------------------------------------------------------------
@app.get("/")
def index():
    return FileResponse(FRONTEND_PATH)
