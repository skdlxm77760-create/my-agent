# JD 분석 웹 앱

공고 JD와 사용자 이력·경력 정보를 입력하면 LLM이 **공고 1건 지원 준비 화면의 7개 출력 항목**을 자동으로 생성하는 FastAPI 웹 애플리케이션이에요.

- **백엔드**: FastAPI (`main.py`)
- **프론트엔드**: 단일 HTML 파일 (`index.html`, 외부 라이브러리 없음)
- **LLM 연동**: OpenAI 호환 API (OpenAI, Azure OpenAI, 호환 제공자 등)

## 구동 방식

```
[브라우저]  ←→  http://127.0.0.1:8000  ←→  [FastAPI]  ←→  [LLM API]
     ↑                                        ↑
  HTML 입력 폼                          /analyze 에서
  결과 표시                                 LLM 호출·JSON 파싱
```

## 준비

### 1. 환경변수 설정

`jd-web/.env` 파일을 만들고 아래 값을 실제 키로 채워 주세요. (.env.example 을 복사해 쓰면 돼요.)

```env
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4o
LLM_API_BASE=https://api.openai.com/v1
LLM_TIMEOUT=60
```

- **LLM_API_KEY**: 사용하는 LLM 제공자의 API 키
- **LLM_API_KEY**: 사용하는 LLM 제공자의 API 키
- **LLM_MODEL**: 모델 이름 (기본 추천: `gpt-4o-mini` — 비용 효율 높고 이 작업 용도로 충분, 예: `gpt-4o`, `gpt-4o-mini`)
- **LLM_API_BASE**: OpenAI 외 제공자를 쓸 때만 변경 (기본값: OpenAI)
- **LLM_TIMEOUT**: LLM 호출 타임아웃(초)

### 2. 패키지 설치

```bash
cd jd-web
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt
```

### 3. 앱 실행

```bash
cd jd-web
.venv/Scripts/uvicorn main:app --host 127.0.0.1 --port 8000
```

브라우저에서 `http://127.0.0.1:8000` 을 열면 돼요.

## 사용법

1. **JD 입력** — 공고 제목·회사·마감일·경력·연봉·고용형태·업무 내용 등을 텍스트로 붙여넣기
2. **사용자 이력·경력 정보** (선택) — 있으면 작성, 없으면 비워 두기
3. **분석하기** 버튼 클릭 — LLM이 7개 항목을 생성
4. 결과 화면에서 각 항목 확인, 하단 "LLM 원본 텍스트 보기"로 원본 확인
5. **처리 현황** 버튼 — 공고별 이메일 발송/지원 현황을 확인하고 지원 현황을 체크할 수 있어요.

### 4. Discord 알림 (선택)

Discord 개인/팀 채널에 웹훅을 만들고, `.env`에 웹훅 URL을 넣으면 분석 완료나 지원 현황 변경 시 알림이 가요.

1. Discord 채널 → 채널 설정 → 연동/서비스 → 웹훅 → 새 웹훅 → URL 복사
2. `.env`에 추가:
```env
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
```
3. 앱 재시작
4. 공고 분석 후 Discord 채널에 알림이 오는지 확인

- 웹훅 URL은 비밀번호처럼 비밀 정보예요. 저장소에 커밋하거나 프론트엔드에 노출하지 마세요. 유출되면 Discord에서 삭제/재발급하세요.
- Discord 웹훅이 없어도 분석/처리 현황 기능은 정상 동작해요. 알림만 생략돼요.
- 알림에는 공고명·회사·마감일·지원/메일 상태 정도만 담고, 이력서 본문 같은 개인 정보는 넣지 않아요.

## LLM이 생성하는 7개 출력 항목

| 번호 | 항목 | 설명 |
| --- | --- | --- |
| 1 | JD 요약 | 공고 제목·회사·마감일·경력·연봉·고용형태·업무 내용 |
| 2 | 조건 충족 판정 | 경력·연봉·고용형태·직무군·지원 이력 중복 검토, 충족/불충족/확인 필요 |
| 3 | 맞춤형 이력서 초안 | JD 요구 ↔ 사용자 경력·역량 연결, 보유 역량, 강조 포인트 |
| 4 | 보완 체크리스트 | 제출 전 추가로 확인할 항목 |
| 5 | 제출 전 확인 항목 | 회사 채용 절차·개인정보·일정 등 확인 항목 |
| 6 | 다음 행동 | 알림 메일 발송·검토·직접 제출 흐름 |
| 7 | 알림 메일 | 메일 제목·본문 (공고명·회사·마감일·맞춤 이력서·검토 요청·실행 유도 문구 포함) |

## 안전장치

- **API 키 미설정 시**: 분석 버튼이 동작하지 않고 안내 메시지가 표시돼요.
- **없는 정보**: 사용자 이력이나 공고에 없는 정보는 추측하지 않고 "확인 필요"/"미정"으로 표시해요.
- **LLM 응답 파싱 오류**: JSON 블록이 올바르게 파싱되지 않으면 LLM 원본 텍스트를 그대로 화면에 표시해요.

## 테스트용 목업 서버

실제 API 키 없이도 전체 흐름을 확인할 수 있는 목업 서버가 포함돼 있어요.

```bash
# 터미널 1: 목업 LLM 서버 (포트 9999)
cd jd-web
.venv/Scripts/python mock_llm_server.py

# 터미널 2: 메인 앱 (목업 서버 연결)
cd jd-web
LLM_API_KEY=dummy LLM_API_BASE=http://127.0.0.1:9999 .venv/Scripts/uvicorn main:app --host 127.0.0.1 --port 8000
```

목업 서버는 입력과 무관하게 미리 준비된 분석 결과를 반환해요. 실제 사용 시에는 이 서버 없이 LLM API만 연결하면 돼요.

## 파일 구성

```
jd-web/
├── main.py              # FastAPI 백엔드 (HTML 서빙 + /analyze 엔드포인트)
├── index.html           # 프론트엔드 (단일 파일, 외부 라이브러리 없음)
├── mock_llm_server.py   # 테스트용 목업 LLM 서버 (선택)
├── requirements.txt     # 패키지 목록
├── .env.example         # 환경변수 설정 예시
└── README.md            # 이 파일
```
