# PROJECT: ECHO — NUSA FIA 심문 단말기

2079년 나이트 시티 외곽 배드랜즈(Badlands)의 구 아라사카 신경망·기억 연구 벙커 격리 서버를 배경으로 한 AI 심문 추리 웹 애플리케이션입니다. Google OAuth 로그인으로 사용자별 심문 진행 및 최종 판정 기록을 분리 저장합니다.

---

## ⚡ 빠른 시작 — 로컬 서버 켜기 (개인 개발 환경)

> **참고:** Windows 애플리케이션 제어 정책으로 `uvicorn.exe`가 차단되는 환경에서는 반드시 `python -m uvicorn`으로 실행하세요. pgAdmin은 관리 도구일 뿐이므로 계속 띄워 둘 필요는 없으며, PostgreSQL을 사용하는 경우 DB 서비스가 실행 중인지 확인하세요.

### 1) 백엔드 서버 실행 (터미널 #1)
```powershell
cd C:\Users\Jiwoo\cyberpunk-ai-detective\backend
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000