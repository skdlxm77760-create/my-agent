import hashlib
import json
import os
import re
import smtplib
import socket
import ssl
import ipaddress
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

load_dotenv()

app = FastAPI(title="JD 분석 웹 앱")

# ---------- 설정 ----------
# 환경변수 또는 .env 로 설정. 없으면 실행 시 안내만 띄우고 분석 호출은 막음.
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "gpt-4o-mini")
LLM_API_BASE = os.environ.get("LLM_API_BASE", "https://api.openai.com/v1")
# 기본 타임아웃 60초
LLM_TIMEOUT = float(os.environ.get("LLM_TIMEOUT", "60"))

BASE_DIR = Path(__file__).resolve().parent
INDEX_PATH = BASE_DIR / "index.html"
STATUS_PATH = BASE_DIR / "status.json"

SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("SMTP_FROM", "") or SMTP_USER
SMTP_STARTTLS = os.environ.get("SMTP_STARTTLS", "1") == "1"
SMTP_SSL = os.environ.get("SMTP_SSL", "0") == "1"
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()


# ---------- 요청/응답 모델 ----------
class AnalyzeRequest(BaseModel):
    jd: str
    user_profile: str = ""
    email: str = ""  # 알림 받을 이메일 주소 (선택)


class Section(BaseModel):
    title: str
    content: str


class AnalyzeResponse(BaseModel):
    jd_summary: Section
    criteria_judgment: Section
    resume_draft: Section
    checklist: Section
    pre_submit_check: Section
    next_actions: Section
    alert_email: Section
    maitu_date: str  # 알림 기준일 (마감 2일 전)
    judge_summary: str
    raw_llm_text: str


# ---------- LLM 호출 ----------
def call_llm(prompt: str) -> str:
    if not LLM_API_KEY:
        raise HTTPException(
            status_code=503,
            detail=(
                "LLM_API_KEY 환경변수가 설정되지 않았어요. "
                "실행 전에 export LLM_API_KEY='sk-...' 를 설정하거나 .env 파일을 만들어 주세요."
            ),
        )

    headers = {
        "Authorization": f"Bearer {LLM_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": LLM_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 8192,
        "temperature": 0.2,
    }

    try:
        with httpx.Client(timeout=LLM_TIMEOUT) as client:
            resp = client.post(LLM_API_BASE + "/chat/completions", json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return content
    except httpx.HTTPStatusError as e:
        body = e.response.text if e.response is not None else ""
        raise HTTPException(
            status_code=e.response.status_code if e.response is not None else 502,
            detail=f"LLM API 오류 (HTTP {e.response.status_code if e.response is not None else 'unknown'}): {body[:500]}",
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"LLM API 호출 중 오류: {str(e)}")


def _repair_json_string(s: str) -> str:
    """JSON 문자열 값 안의 문제를 고쳐서 json.loads 가 성공하도록 만든다.

    처리하는 문제:
      1. HTML 속성 값 안의 큰따옴표(예: <th scope="col">) → \\"로 이스케이프.
         JSON 파서가 문자열 종료로 착각하지 않도록 한다.
      2. JSON 문자열 값 안의 제어문자(개행 \\n, 탭 \\t 등) → \\n, \\t 등으로
         이스케이프. RFC 8259는 문자열 안의 제어문자를 이스케이프해야 한다고 규정한다.
    """
    out = []
    i = 0
    n = len(s)
    in_json_str = False      # JSON 문자열 값("...") 내부인가
    in_html_tag = False      # JSON 문자열 내 HTML/open 태그 내부인가

    while i < n:
        c = s[i]

        if not in_json_str:
            if c == '"':
                in_json_str = True
                out.append(c)
                i += 1
            else:
                out.append(c)
                i += 1
            continue

        # --- in_json_str == True ---

        if c == "\\":
            # 이미 이스케이프된 시퀀스 — 그대로 통과
            out.append(c)
            i += 1
            if i < n:
                out.append(s[i])
                i += 1
            continue

        if c == '"':
            if in_html_tag:
                out.append('\\"')
                i += 1
            else:
                in_json_str = False
                in_html_tag = False
                out.append(c)
                i += 1
            continue

        if c == "<":
            in_html_tag = True
            out.append(c)
            i += 1
            continue

        if c == ">":
            in_html_tag = False
            out.append(c)
            i += 1
            continue

        # 제어문자 이스케이프 (JSON 문자열 안에서만)
        if c == "\n":
            out.append("\\n")
            i += 1
            continue
        if c == "\r":
            out.append("\\r")
            i += 1
            continue
        if c == "\t":
            out.append("\\t")
            i += 1
            continue
        if c == "\b":
            out.append("\\b")
            i += 1
            continue
        if c == "\f":
            out.append("\\f")
            i += 1
            continue

        out.append(c)
        i += 1

    return "".join(out)


def extract_json_block(text: str) -> dict:
    """프롬프트 응답에서 ```json ... ``` 블록을 찾아 파싱.
    HTML 속성 따옴표(scope="col" 등)가 JSON 문자열 안에 들어 있어
    파싱이 실패할 경우, 문자열 내부의 큰따옴표를 \\"로 이스케이프한 뒤
    다시 파싱을 시도한다."""
    import json

    def try_parse(txt: str):
        try:
            return json.loads(txt)
        except json.JSONDecodeError:
            return None

    match = re.search(r"```json\s*(\{[\s\S]*?\})\s*```", text, re.MULTILINE)
    if match:
        repaired = _repair_json_string(match.group(1))
        result = try_parse(repaired)
        if result is not None:
            return result
        # repair로도 안 되면 원본 시도
        result = try_parse(match.group(1))
        if result is not None:
            return result
        raise ValueError("LLM 응답의 JSON 블록을 파싱할 수 없어요.")

    # 폴백: 전체 텍스트에서 첫 { ... 마지막 } 추출 시도
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        fragment = text[start : end + 1]
        repaired = _repair_json_string(fragment)
        result = try_parse(repaired)
        if result is not None:
            return result
        result = try_parse(fragment)
        if result is not None:
            return result
        raise ValueError("LLM 응답에서 JSON 블록을 찾을 수 없어요.")

    raise ValueError("LLM 응답에서 JSON 블록을 찾을 수 없어요.")


# ---------- 분석 프롬프트 ----------
SYSTEM_PROMPT = """
당신은 공고 1건 지원 준비를 돕는 JD 분석 전문가예요.
사용자가 공고 JD와 자신의 이력·경력 정보를 주면, 아래 7개 출력 항목을 모두 채워서 JSON으로 반환해요.

출력은 반드시 아래 스키마의 JSON 하나여야 해요. 다른 설명이나 마크다운 바깥 텍스트는 붙이지 마세요.
```json
{
  "jd_summary": {"title": "1. JD 요약", "content": "..."},
  "criteria_judgment": {"title": "2. 조건 충족 판정", "content": "..."},
  "resume_draft": {"title": "3. 맞춤형 이력서 초안", "content": "..."},
  "checklist": {"title": "4. 보완 체크리스트", "content": "..."},
  "pre_submit_check": {"title": "5. 제출 전 확인 항목", "content": "..."},
  "next_actions": {"title": "6. 다음 행동", "content": "..."},
  "alert_email": {"title": "7. 알림 메일", "content": "..."},
  "maitu_date": "YYYY-MM-DD",
  "judge_summary": "판정 요약 한 줄",
  "raw_llm_text": "LLM이 생성한 전체 텍스트 (화면 표시용)"
}
```

규칙:
- 7개 항목은 모두 채워야 해요. 비어 있으면 안 돼요.
- '사용자 이력·경력 정보에 없는 내용'은 추측해서 채우지 말고 "확인 필요" 또는 "미정"으로 남기세요.
- '공고 JD에 없는 내용'도 추측하지 마세요.
- 조건 충족 판정(2번)은 경력·연봉·고용형태·직무군·지원 이력 중복 항목을 반드시 검토하고 각각 충족/불충족/확인 필요로 표시하세요.
- 연봉 비교: 공고 연봉 범위가 있으면 하한·상한을 확인하고, 선별 기준(예: 3,500만 원 이상)이 주어졌으면 비교 결과를 적으세요.
- 알림 메일(7번): 메일 제목과 본문을 포함하고, 공고명·회사·마감일·맞춤 이력서·검토 요청·실행 유도 문구("문제 없으면 회사 채용 절차에 따라 직접 제출해 주세요. (최종 제출은 본인이 직접 해요.)" 류)가 모두 들어가게 하세요.
- maitu_date는 공고 마감일에서 달력 기준 2일 전 날짜를 YYYY-MM-DD 형식으로 계산하세요. 마감일이 불명확하면 오늘 기준 + 합리적인 추정 마감일을 가정해 계산하세요.
- content는 HTML 형식으로 작성해도 좋아요. 테이블은 <table>...</table>로, 목록은 <ul><li>...</li></ul>로, 강조는 <strong>...</strong>로 표현하세요.
- raw_llm_text에는 LLM이 생성한 전체 텍스트를 그대로 넣으세요 (JSON 블록 포함).
"""


def build_user_prompt(jd: str, user_profile: str, email: str = "") -> str:
    today = datetime.now().strftime("%Y-%m-%d")
    profile_block = f"\n\n[user_profile]\n{user_profile}\n[/user_profile]" if user_profile.strip() else "\n\n[user_profile]\n(사용자 이력·경력 정보가 별도로 주어지지 않았어요. 공고 JD만으로 분석하고, 없는 정보는 '확인 필요' 또는 '미정'으로 남기세요)\n[/user_profile]"
    email_block = f"\n\n[알림 수신 이메일]\n{email}\n[/알림 수신 이메일]" if email.strip() else "\n\n[알림 수신 이메일]\n(이메일 주소가 주어지지 않았어요. 알림 메일 생성 시 이메일 주소가 없으면 '[이메일 미정]'으로 표시하세요)\n[/알림 수신 이메일]"

    return f"""오늘 날짜: {today}

아래 [JD], [user_profile], [알림 수신 이메일] 을 바탕으로 공고 1건 지원 준비 화면의 7개 출력 항목을 만들어 주세요.

[JD]
{jd}
[/JD]{profile_block}{email_block}

주의:
- 사용자 프로필에 없는 개인 정보는 추측하지 마세요.
- 공고 JD에 없는 정보도 추측하지 마세요.
- 조건 충족 판정, 알림 메일 필수 요소, 발송 기준일 계산이 모두 들어가게 하세요.
- 알림 메일(7번) 생성 시 [알림 수신 이메일] 값이 있으면 메일 수신자 주소로 반영하고, 없으면 '[이메일 미정]'으로 표시하세요.
"""


# ---------- 엔드포인트 ----------
@app.get("/", response_class=HTMLResponse)
async def index():
    if not INDEX_PATH.exists():
        raise HTTPException(status_code=500, detail="index.html 을 찾을 수 없어요.")
    return HTMLResponse(content=INDEX_PATH.read_text(encoding="utf-8"))


class FetchUrlRequest(BaseModel):
    url: str


def _is_safe_url(url: str) -> bool:
    """SSRF 방지: http/https만, 사설/루프백/링크로컬 IP는 차단."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = parsed.hostname
    if not host:
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            return False
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return True


def _html_to_text(html: str) -> str:
    """HTML에서 본문 텍스트를 뽑아요. 스크립트·스타일은 제거."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "iframe"]):
        tag.decompose()
    # 본문 영역 우선, 없으면 body 전체
    main = soup.find("main") or soup.find("article") or soup.body or soup
    text = main.get_text("\n")
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _load_status() -> dict:
    if not STATUS_PATH.exists():
        return {"jobs": []}
    try:
        data = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"jobs": []}
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        return {"jobs": []}
    return data


def _save_status(data: dict) -> None:
    tmp = STATUS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATUS_PATH)


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "")).strip()


def _pick_label(lines: list[str], labels: list[str]) -> str:
    """'라벨: 값' 형태에서 값을 찾아요. 없으면 빈 문자열."""
    for line in lines:
        s = line.strip()
        if not s:
            continue
        for label in labels:
            m = re.match(rf"^\s*{re.escape(label)}\s*[:：]\s*(.+?)\s*$", s)
            if m:
                return _norm(m.group(1))
    return ""


def parse_job_fields(jd: str) -> dict:
    """JD 텍스트에서 상태표용 기본 정보를 뽑아요. 없는 항목은 '확인 필요'."""
    lines = [line for line in jd.splitlines() if line.strip()]
    company = _pick_label(lines, [r"회사", r"기업명", r"채용\s*기업", r"회사\s*명"])
    title = _pick_label(lines, [r"제목", r"직무\s*명", r"모집\s*부문", r"포지션"])
    salary = _pick_label(lines, [r"연봉", r"급여", r"보수"])
    employment = _pick_label(lines, [r"고용\s*형태", r"고용형태"])
    location = _pick_label(lines, [r"근무\s*지", r"근무\s*위치", r"근무지", r"지역"])
    deadline = _pick_label(lines, [r"마감\s*일", r"마감일", r"접수\s*마감", r"마감"])

    return {
        "company": company or "확인 필요",
        "title": title or "확인 필요",
        "salary": salary or "확인 필요",
        "employment_type": employment or "확인 필요",
        "location": location or "확인 필요",
        "deadline": deadline or "확인 필요",
    }


def _upsert_job(jd: str, email: str, alert_email: str = "", maitu_date: str = "", judge_summary: str = "") -> dict:
    fields = parse_job_fields(jd)
    job_id = hashlib.sha256(jd.encode("utf-8")).hexdigest()[:16]
    data = _load_status()
    jobs = data["jobs"]
    now = datetime.now().isoformat(timespec="seconds")

    existing = next((j for j in jobs if j.get("id") == job_id), None)
    if existing:
        existing.update(
            {
                **fields,
                "email": email or existing.get("email", ""),
                "alert_email": alert_email or existing.get("alert_email", ""),
                "maitu_date": maitu_date or existing.get("maitu_date", ""),
                "judge_summary": judge_summary or existing.get("judge_summary", ""),
                "updated_at": now,
            }
        )
        job = existing
    else:
        job = {
            "id": job_id,
            **fields,
            "email": email,
            "email_sent": False,
            "email_sent_at": "",
            "discord_sent": False,
            "discord_sent_at": "",
            "applied": False,
            "applied_at": "",
            "alert_email": alert_email,
            "maitu_date": maitu_date,
            "judge_summary": judge_summary,
            "created_at": now,
            "updated_at": now,
        }
        jobs.append(job)

    _save_status(data)
    return job


def _get_job(job_id: str) -> dict | None:
    data = _load_status()
    return next((j for j in data["jobs"] if j.get("id") == job_id), None)


def _send_email(to: str, subject: str, html_body: str) -> None:
    """SMTP로 알림 메일을 보내요. 설정이 없으면 503으로 알려요."""
    if not SMTP_HOST:
        raise HTTPException(
            status_code=503,
            detail=(
                "SMTP 설정이 없어 메일을 보낼 수 없어요. "
                ".env에 SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM을 설정한 뒤 다시 시도해 주세요."
            ),
        )
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = SMTP_FROM
    msg["To"] = to
    msg.set_content("알림 메일을 보내는 중이에요.")
    msg.add_alternative(html_body, subtype="html")

    try:
        if SMTP_SSL:
            with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30) as client:
                if SMTP_USER:
                    client.login(SMTP_USER, SMTP_PASSWORD)
                client.send_message(msg)
        else:
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as client:
                if SMTP_STARTTLS:
                    client.starttls()
                if SMTP_USER:
                    client.login(SMTP_USER, SMTP_PASSWORD)
                client.send_message(msg)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"메일 발송 실패: {exc}")


async def _notify_discord(job: dict, event: str, job_id: str | None = None) -> bool:
    """Discord 웹훅으로 알림을 보내요. 설정이 없거나 실패해도 분석/상태 저장은 유지해요."""
    if not DISCORD_WEBHOOK_URL:
        return False
    applied = "지원 완료" if job.get("applied") else "미지원"
    email_sent = "발송 완료" if job.get("email_sent") else "미발송"
    lines = [
        f"**{event}**",
        f"- 공고: {job.get('title') or '확인 필요'}",
        f"- 회사: {job.get('company') or '확인 필요'}",
        f"- 마감일: {job.get('deadline') or '확인 필요'}",
        f"- 지원 현황: {applied}",
        f"- 메일 발송: {email_sent}",
    ]
    payload = {"content": "\n".join(lines)[:1900], "allowed_mentions": {"parse": []}}
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(DISCORD_WEBHOOK_URL, json=payload)
            resp.raise_for_status()
        if job_id:
            data = _load_status()
            updated = next((j for j in data["jobs"] if j.get("id") == job_id), None)
            if updated:
                updated["discord_sent"] = True
                updated["discord_sent_at"] = datetime.now().isoformat(timespec="seconds")
                updated["updated_at"] = datetime.now().isoformat(timespec="seconds")
                _save_status(data)
        return True
    except Exception as exc:
        print(f"Discord webhook failed: {exc}")
        return False


@app.post("/fetch-url")
async def fetch_url(req: FetchUrlRequest):
    """공고 페이지 URL을 받아 JD 본문을 추출해요. (JS 렌더링 페이지는 실패할 수 있어요)"""
    url = req.url.strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="http:// 또는 https:// 주소만 가능해요.")
    if not _is_safe_url(url):
        raise HTTPException(status_code=400, detail="내부/사설 주소는 불러올 수 없어요.")

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml",
    }
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=15.0) as client:
            resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            if "html" not in resp.headers.get("content-type", "").lower():
                raise HTTPException(status_code=415, detail="HTML 페이지가 아니에요.")
            html = resp.text
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"페이지를 불러오지 못했어요: {exc}")

    title_soup = BeautifulSoup(html, "html.parser")
    title = title_soup.title.get_text(strip=True) if title_soup.title else ""
    text = _html_to_text(html)
    if len(text.strip()) < 50:
        raise HTTPException(
            status_code=422,
            detail="본문을 충분히 추출하지 못했어요. JS로 그려지는 페이지일 수 있어요. JD 내용을 직접 붙여넣어 주세요.",
        )
    return {"url": url, "title": title, "text": text}


MAX_FILES = 3
MAX_FILE_BYTES = 20 * 1024 * 1024
ALLOWED_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf"}


@app.post("/extract-image")
async def extract_image(files: list[UploadFile] = File(...)):
    """이미지/PDF를 Document Parse로 텍스트로 바꿔 반환해요. 최대 3개까지."""
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"한 번에 최대 {MAX_FILES}개까지만 업로드할 수 있어요.")

    pieces = []
    for upload in files:
        filename = upload.filename or "unknown"
        suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if suffix not in ALLOWED_SUFFIXES:
            raise HTTPException(status_code=415, detail=f"지원하지 않는 형식이에요: {filename} (이미지 또는 PDF만 가능해요)")

        data = await upload.read()
        if not data:
            raise HTTPException(status_code=400, detail=f"빈 파일이에요: {filename}")
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(status_code=413, detail=f"파일이 너무 커요(20MB 초과): {filename}")

        if not LLM_API_KEY:
            raise HTTPException(status_code=503, detail="LLM_API_KEY가 설정되지 않아 문서 파싱을 호출할 수 없어요.")

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(
                    "https://api.upstage.ai/v1/document-digitization",
                    headers={"Authorization": f"Bearer {LLM_API_KEY}"},
                    files={"document": (filename, data, "application/pdf" if suffix == ".pdf" else f"image/{suffix.lstrip('.')}")},
                    data={
                        "model": "document-parse",
                        "ocr": "auto",
                        "output_formats": '["text"]',
                    },
                )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"문서 파싱 요청 중 오류: {exc}")

        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail=f"문서 파싱 실패 (HTTP {resp.status_code}): {resp.text[:500]}")

        try:
            result = resp.json()
        except Exception:
            raise HTTPException(status_code=502, detail="문서 파싱 응답을 해석하지 못했어요.")

        content = (result or {}).get("content") or {}
        text = (content.get("text") or "").strip()
        if not text:
            # text가 없으면 markdown/html에서 뽑기
            markdown = (content.get("markdown") or "").strip()
            html = (content.get("html") or "").strip()
            text = markdown or (_html_to_text(html) if html else "")
        text = text.strip()

        if not text:
            pieces.append(f"[{filename}] 텍스트를 추출하지 못했어요. 이미지가 흐리거나 잘렸는지 확인해 주세요.")
        else:
            pieces.append(f"[{filename}]\n{text}")
        await upload.close()

    return {"text": "\n\n".join(pieces)}


@app.post("/analyze", response_model=AnalyzeResponse)
async def analyze(req: AnalyzeRequest):
    if not req.jd.strip():
        raise HTTPException(status_code=400, detail="JD 내용이 비어 있어요.")

    user_prompt = build_user_prompt(req.jd, req.user_profile, req.email)
    full_prompt = SYSTEM_PROMPT + "\n\n" + user_prompt

    llm_text = call_llm(full_prompt)

    try:
        data = extract_json_block(llm_text)
    except ValueError:
        # JSON 파싱 실패 시 LLM 텍스트를 그대로 반환 (전면이 LLM 텍스트로 표시됨)
        data = {
            "jd_summary": {"title": "1. JD 요약", "content": llm_text},
            "criteria_judgment": {"title": "2. 조건 충족 판정", "content": ""},
            "resume_draft": {"title": "3. 맞춤형 이력서 초안", "content": ""},
            "checklist": {"title": "4. 보완 체크리스트", "content": ""},
            "pre_submit_check": {"title": "5. 제출 전 확인 항목", "content": ""},
            "next_actions": {"title": "6. 다음 행동", "content": ""},
            "alert_email": {"title": "7. 알림 메일", "content": ""},
            "maitu_date": "",
            "judge_summary": "",
            "raw_llm_text": llm_text,
        }

    # 필수 키가 빠졌으면 기본값 채움
    defaults = {
        "jd_summary": {"title": "1. JD 요약", "content": ""},
        "criteria_judgment": {"title": "2. 조건 충족 판정", "content": ""},
        "resume_draft": {"title": "3. 맞춤형 이력서 초안", "content": ""},
        "checklist": {"title": "4. 보완 체크리스트", "content": ""},
        "pre_submit_check": {"title": "5. 제출 전 확인 항목", "content": ""},
        "next_actions": {"title": "6. 다음 행동", "content": ""},
        "alert_email": {"title": "7. 알림 메일", "content": ""},
        "maitu_date": "",
        "judge_summary": "",
        "raw_llm_text": llm_text,
    }
    for key, val in defaults.items():
        if key not in data:
            data[key] = val

    job = _upsert_job(
        req.jd,
        req.email,
        data["alert_email"].get("content", ""),
        data.get("maitu_date", ""),
        data.get("judge_summary", ""),
    )
    await _notify_discord(job, "공고 분석 완료", job.get("id"))

    return AnalyzeResponse(
        jd_summary=Section(**data["jd_summary"]),
        criteria_judgment=Section(**data["criteria_judgment"]),
        resume_draft=Section(**data["resume_draft"]),
        checklist=Section(**data["checklist"]),
        pre_submit_check=Section(**data["pre_submit_check"]),
        next_actions=Section(**data["next_actions"]),
        alert_email=Section(**data["alert_email"]),
        maitu_date=data.get("maitu_date", ""),
        judge_summary=data.get("judge_summary", ""),
        raw_llm_text=data.get("raw_llm_text", llm_text),
    )


@app.get("/status")
async def get_status():
    """처리 현황 목록(공고별 이메일 발송·지원 상태)을 반환해요."""
    return _load_status()


@app.post("/status/upsert")
async def upsert_status(req: dict):
    """JD를 기준으로 처리 현황 항목을 저장하거나 갱신해요."""
    jd = (req.get("jd") or "").strip()
    if not jd:
        raise HTTPException(status_code=400, detail="JD 내용이 비어 있어요.")
    email = (req.get("email") or "").strip()
    job = _upsert_job(jd, email)
    return job


class AppliedRequest(BaseModel):
    applied: bool


@app.post("/status/{job_id}/applied")
async def update_applied(job_id: str, req: AppliedRequest):
    """지원 현황 체크를 저장해요."""
    data = _load_status()
    job = next((j for j in data["jobs"] if j.get("id") == job_id), None)
    if not job:
        raise HTTPException(status_code=404, detail="해당 공고를 찾을 수 없어요.")
    job["applied"] = bool(req.applied)
    job["applied_at"] = datetime.now().isoformat(timespec="seconds") if req.applied else ""
    job["updated_at"] = datetime.now().isoformat(timespec="seconds")
    _save_status(data)
    await _notify_discord(job, "지원 현황 변경", job_id)
    data = _load_status()
    job = next((j for j in data["jobs"] if j.get("id") == job_id), job)
    return job


@app.post("/status/{job_id}/send-email")
async def send_alert_email(job_id: str):
    """저장된 알림 메일 본문으로 실제 발송하고, 성공하면 발송 여부를 갱신해요."""
    job = _get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="해당 공고를 찾을 수 없어요.")
    to = (job.get("email") or "").strip()
    if not to:
        raise HTTPException(status_code=400, detail="알림 받을 이메일이 없어요. 분석 시 이메일을 입력해 주세요.")
    html_body = job.get("alert_email") or ""
    if not html_body.strip():
        raise HTTPException(status_code=400, detail="알림 메일 본문이 없어요. 먼저 분석해 주세요.")

    subject = f"[알림] {job.get('title', '')} — {job.get('company', '')}"
    _send_email(to, subject, html_body)

    data = _load_status()
    job = next(j for j in data["jobs"] if j.get("id") == job_id)
    job["email_sent"] = True
    job["email_sent_at"] = datetime.now().isoformat(timespec="seconds")
    job["updated_at"] = datetime.now().isoformat(timespec="seconds")
    _save_status(data)
    await _notify_discord(job, "메일 발송 완료", job_id)
    return job


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "llm_configured": bool(LLM_API_KEY),
        "model": LLM_MODEL,
        "discord_webhook_configured": bool(DISCORD_WEBHOOK_URL),
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
