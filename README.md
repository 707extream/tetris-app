# 테트리스 (풀스택)

FastAPI + SQLite 백엔드를 가진 테트리스 게임. 회원가입/로그인, 점수 기록, 전체 순위 전광판을 제공한다.

## 구성
- `index.html` — 프론트엔드 (게임 + 로그인 + 전광판). 백엔드가 같은 주소에서 서빙한다.
- `main.py` — FastAPI 백엔드 (API + SQLite DB + 프론트 서빙)
- `requirements.txt` — 파이썬 의존성
- `render.yaml` — Render 배포 설정

## 로컬 실행
```bash
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --port 8000
```
브라우저에서 http://localhost:8000/ 접속.

## Render 배포
이 저장소를 Render의 Web Service로 연결하면 `render.yaml` 설정으로 자동 배포된다.
- Build: `pip install -r requirements.txt`
- Start: `uvicorn main:app --host 0.0.0.0 --port $PORT`

> 참고: Render 무료 플랜은 디스크가 임시라서 재배포·재시작 시 `tetris.db`(점수)가 초기화될 수 있다.
> 점수를 영구 보관하려면 유료 디스크(Persistent Disk)나 Railway/Fly.io의 볼륨이 필요하다.
