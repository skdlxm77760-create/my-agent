"""
JD 분석 웹 앱 - FastAPI 백엔드
공고 JD를 입력하면 LLM이 분석해서 7개 출력 항목을 생성해요.
"""

import os
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from openai import OpenAI

app = FastAPI(title="JD 분석 툴", description="공고 JD를 입력하면 분석 결과를 제공해요")

# OpenAI 클라이언트 - 환경변수에서 API 키 읽기
api_key = os.environ.get("OPENAI_API_KEY")
if not api_key:
    raise RuntimeError("OPENAI_API_KEY 환경변수를 설정해주세요")

client = OpenAI(api_key=api_key)


# ---------- 요청/응답 모델 ----------

class JDRequest(BaseModel):
    jd_text: str            # 공고 JD 원문
    user_profile: str = ""  # 사용자 이력/경력 요약 (선택)


class JDResponse(BaseModel):
    jd_summary: str
    condition_judgment: str
    resume_draft: str
    supplement_checklist: str
    pre_submit_check: str
    next_actions: str
    alert_email: str
    analyzed_at: str


# ---------- 프롬프트 ----------

SYSTEM_PROMPT = """당신은 채용 공고 JD 분석 전문가예요. 사용자가 제공한 공고 JD와 사용자 이력 정보를 바탕으로 채용 지원 준비에 필요한 분석 결과를 제공해요.

분석 결과는 아래 7개 섹션으로 구성된 마크다운 형식이어야 해요.

## 1. JD 요약
공고의 핵심 정보를 표로 정리해요.
- 제목, 회사, 마감일, 경력, 연봉, 고용형태, 업무 내용(핵심) 항목을 표로 제공

## 2. 조건 충족 판정
공고 요건과 사용자 조건을 대조한 판정 결과를 표로 정리해요.
- 판정 항목, 내용, 결과(충족/확인 필요/미충족) 3열 표
- 경력 매칭, 연봉 조건, 고용 형태, 직무군 해당 여부, 지원 이력 중복 항목을 포함
- 마지막에 판정 요약 문장 추가

## 3. 맞춤형 이력서 초안
JD 핵심 업무·자격 요건에 맞춰 사용자 경력과 보유 역량을 연결 지어 구성해요.
### 3-1. 핵심 경력 요약
JD 요구별 사용자 연결 경력·역량 표
### 3-2. 보유 역량
자격증, 언어, 경력 기간 등 표
### 3-3. 강조 포인트
지원서 반영 제안 불릿 목록

## 4. 보완 체크리스트
제출 전 이력서 초안에서 추가로 확인할 항목 표
- 확인 항목, 상태(확인 필요) 2열 표

## 5. 제출 전 확인 항목
회사 지원과 직접 연결해서 제출할 때 확인할 항목 표
- 확인 항목, 상태(확인 필요) 2열 표

## 6. 다음 행동
번호 목록으로 다음 행동 단계 제시
1. 알림 메일 검토 요청 마감: 마감 2일 전까지
2. 맞춤형 이력서 초안과 보완 체크리스트를 사용자에게 전달해 검토 요청
3. 사용자 검토 후 직접 제출
4. 지원 완료 후 지원일·지원 상태 기록 갱신

## 7. 알림 메일
### 7-1. 메일 제목
[검토 요청] {공고명} — {회사명}, 마감 {마감일}
### 7-2. 메일 본문
사용자 이름 님, ... 형식의 본문
■ 공고명, ■ 회사, ■ 마감일, ■ 맞춤형 이력서, ■ 검토 요청, 실행 유도 문구 포함
### 7-3. 알림 메일 발송일 기록
표: 공고명, 회사, 마감일, 발송 기준일(마감 2일 전), 실제 발송일(미정), 발송 완료 여부(미정)

=== 중요 규칙 ===
1. 사용자 이력 정보가 없으면 "확인 필요"로 표시하고 추측해서 채우지 마세요.
2. 마감일은 JD에서 추출하고, 없으면 "확인 필요"로 표시하세요.
3. 발송 기준일은 마감일 기준 2일 전으로 계산하세요.
4. 모든 표는 마크다운 표 형식을 사용하세요.
5. 결과는 한국어로 작성하세요.
6. 없는 정보는 "아직", "확인 필요", "미정"으로 남기고 추측하지 마세요.
"""

USER_PROMPT_TEMPLATE = """아래 공고 JD와 사용자 정보를 바탕으로 위 7개 섹션의 분석 결과를 마크다운으로 작성해 주세요.

=== 공고 JD ===
{jd_text}

=== 사용자 정보 ===
{user_profile}

위 정보를 바탕으로 분석 결과를 작성하세요."""

# ---------- 라우트 ----------

def analyze_jd(jd_text: str, user_profile: str) -> dict:
    """OpenAI API 호출해서 JD 분석 결과 생성"""
    user_prompt = USER_PROMPT_TEMPLATE.format(
        jd_text=jd_text,
        user_profile=user_profile if user_profile else "사용자 이력 정보가 제공되지 않았어요. 가능한 범위에서 분석하고, 없는 정보는 '확인 필요'로 표시하세요."
    )

    response = client.chat.completions.create(
        model="gpt-4o",
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.3,
        max_tokens=4000,
    )

    content = response.choices[0].message.content

    # 마크다운을 섹션별로 분리
    sections = parse_sections(content)

    return sections


def parse_sections(markdown_text: str) -> dict:
    """마크다운 분석 결과에서 7개 섹션을 추출"""
    sections = {
        "jd_summary": "",
        "condition_judgment": "",
        "resume_draft": "",
        "supplement_checklist": "",
        "pre_submit_check": "",
        "next_actions": "",
        "alert_email": "",
    }

    # 섹션 구분자 기준으로 분리
    # "## 1. JD 요약" ... "## 2. 조건 충족 판정" ... 형식
    import re

    patterns = [
        (r"## 1\. JD 요약\n(.*?)(?=\n## 2\.)", "jd_summary"),
        (r"## 2\. 조건 충족 판정\n(.*?)(?=\n## 3\.)", "condition_judgment"),
        (r"## 3\. 맞춤형 이력서 초안\n(.*?)(?=\n## 4\.)", "resume_draft"),
        (r"## 4\. 보완 체크리스트\n(.*?)(?=\n## 5\.)", "supplement_checklist"),
        (r"## 5\. 제출 전 확인 항목\n(.*?)(?=\n## 6\.)", "pre_submit_check"),
        (r"## 6\. 다음 행동\n(.*?)(?=\n## 7\.)", "next_actions"),
        (r"## 7\. 알림 메일\n(.*)", "alert_email"),
    ]

    for pattern, key in patterns:
        match = re.search(pattern, markdown_text, re.DOTALL)
        if match:
            sections[key] = match.group(1).strip()

    return sections


@app.get("/", response_class=HTMLResponse)
async def root():
    """프론트엔드 HTML 반환"""
    html_path = Path(__file__).parent / "index.html"
    if html_path.exists():
        return html_path.read_text(encoding="utf-8")
    # 폴백: 간단한 HTML 반환
    return """<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>JD 분석 툴</title>
</head>
<body>
  <h1>JD 분석 툴</h1>
  <p>프론트엔드 파일이 없어요.</p>
</body>
</html>"""


@app.post("/analyze", response_model=JDResponse)
async def analyze(request: JDRequest):
    """JD 분석 API - JD와 사용자 정보를 받아 분석 결과 반환"""
    if not request.jd_text or not request.jd_text.strip():
        raise HTTPException(status_code=400, detail="공고 JD 내용이 필요해요")

    try:
        result = analyze_jd(request.jd_text, request.user_profile)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"분석 중 에러: {str(e)}")

    return JDResponse(
        jd_summary=result.get("jd_summary", ""),
        condition_judgment=result.get("condition_judgment", ""),
        resume_draft=result.get("resume_draft", ""),
        supplement_checklist=result.get("supplement_checklist", ""),
        pre_submit_check=result.get("pre_submit_check", ""),
        next_actions=result.get("next_actions", ""),
        alert_email=result.get("alert_email", ""),
        analyzed_at=datetime.now().isoformat(),
    )


@app.get("/health")
async def health():
    """health check"""
    return {"status": "ok", "timestamp": datetime.now().isoformat()}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
