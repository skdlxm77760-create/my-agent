"""간단한 OpenAI 호환 목업 LLM 서버.

실제 API 키 없이도 /analyze 전체 흐름을 테스트하는 용도예요.
python mock_llm_server.py 로 실행하고, 메인 앱에서는
LLM_API_BASE=http://127.0.0.1:9999 LLM_API_KEY=dummy 로 연결하세요."""

import json
from http.server import HTTPServer, BaseHTTPRequestHandler


MOCK_RESPONSE = """취업 준비를 돕는 JD 분석 전문가예요.
아래는 요청받은 공고 1건에 대한 분석 결과예요.

```json
{
  "jd_summary": {"title": "1. JD 요약", "content": "<table><tbody><tr><th>제목</th><td>게임 콘텐츠 심의·운영 담당</td></tr><tr><th>회사</th><td>(주)바바이게임즈</td></tr><tr><th>마감일</th><td>2027년 1월 20일</td></tr><tr><th>경력</th><td>2년 이상</td></tr><tr><th>연봉</th><td>3,600만 원 ~ 4,000만 원</td></tr><tr><th>고용형태</th><td>정규직</td></tr></tbody></table><p>JD에서 추출한 핵심 정보예요.</p>"},
  "criteria_judgment": {"title": "2. 조건 충족 판정", "content": "<table><caption>공고 요건과 사용자 조건 대조</caption><thead><tr><th scope=\"col\">판정 항목</th><th scope=\"col\">내용</th><th scope=\"col\">결과</th></tr></thead><tbody><tr><th scope=\"row\">경력 매칭</th><td>공고: 2년 이상 / 사용자: TikTok T&amp;S 4년</td><td class=\"pass-text\">충족</td></tr><tr><th scope=\"row\">연봉 조건</th><td>공고 하한 3,600만 원 ≥ 선별 기준 3,500만 원</td><td class=\"pass-text\">충족</td></tr><tr><th scope=\"row\">고용 형태</th><td>정규직 — 사용자 선호 확인 필요</td><td class=\"check-text\">확인 필요</td></tr><tr><th scope=\"row\">직무군</th><td>게임 콘텐츠 심의·운영 — 주제 범위 내</td><td class=\"pass-text\">충족</td></tr><tr><th scope=\"row\">중복 지원</th><td>첫 지원 — 중복 아님</td><td class=\"pass-text\">충족</td></tr></tbody></table><p><strong>판정 요약</strong>: 경력·연봉·직무군·중복 지원 4개 충족. 고용 형태는 확인 필요.</p>"},
  "resume_draft": {"title": "3. 맞춤형 이력서 초안", "content": "<h3>3-1. 핵심 경력 요약</h3><p>TikTok(Bytedance LLC) T&amp;S 4년 — 멀티 플랫폼 모더레이션, 신종 어뷰징 탐지, UGC·커뮤니티 모니터링·판정 실무. 게임 특화 사례·처리량은 확인 필요.</p><h3>3-2. 보유 역량</h3><ul><li>자격증: SQLD, GA4 (기취득)</li><li>언어: 한국어, 영어 — TOEIC Speaking AL</li><li>경력 기간: 4년</li></ul><h3>3-3. 강조 포인트</h3><ul><li>TikTok T&amp;S 4년·G1→G3 승진 2회·최우수 사원 3회·분기 최우수 4회를 검수·판정 실무와 연결</li><li>가이드라인 개선·Policy Playbook 신설과 신종 어뷰징 탐지 경험을 정책·가이드라인 운영 요구에 연결</li></ul>"},
  "checklist": {"title": "4. 보완 체크리스트", "content": "<table><caption>제출 전 추가 확인 항목</caption><thead><tr><th scope=\"col\">확인 항목</th><th scope=\"col\">상태</th></tr></thead><tbody><tr><th scope=\"row\">JD 핵심 업무 4개 영역과 연결 문장 포함 여부</th><td class=\"check-text\">확인 필요</td></tr><tr><th scope=\"row\">경력-JD 연결 근거 구체성</th><td class=\"check-text\">확인 필요</td></tr><tr><th scope=\"row\">게임·등급 분류·리포트 구체 사례 확인</th><td class=\"check-text\">확인 필요</td></tr><tr><th scope=\"row\">보유 자격증 제시 방식 결정</th><td class=\"check-text\">확인 필요</td></tr><tr><th scope=\"row\">이력서 형식·분량 기준 확인</th><td class=\"check-text\">확인 필요</td></tr></tbody></table>"},
  "pre_submit_check": {"title": "5. 제출 전 확인 항목", "content": "<table><caption>회사 지원 직접 연결 확인 항목</caption><thead><tr><th scope=\"col\">확인 항목</th><th scope=\"col\">상태</th></tr></thead><tbody><tr><th scope=\"row\">회사 채용 절차 확인</th><td class=\"check-text\">확인 필요</td></tr><tr><th scope=\"row\">개인정보 제공 범위 확인</th><td class=\"check-text\">확인 필요</td></tr><tr><th scope=\"row\">마감일 전 직접 제출 가능 일정</th><td class=\"check-text\">확인 필요</td></tr><tr><th scope=\"row\">현재 이력서와 초안 차이 정리</th><td class=\"check-text\">확인 필요</td></tr><tr><th scope=\"row\">자기소개 자료 공고 맞춤 다듬기</th><td class=\"check-text\">확인 필요</td></tr></tbody></table>"},
  "next_actions": {"title": "6. 다음 행동", "content": "<ol><li><strong>알림 메일 검토 요청 마감: 2027년 1월 18일까지</strong> (마감 2일 전)</li><li><strong>맞춤형 이력서 초안과 보완 체크리스트를 사용자에게 전달해 검토 요청</strong></li><li><strong>사용자 검토 후 직접 제출 — 회사 채용 절차 확인 후 지원</strong></li><li><strong>지원 완료 후 지원일·지원 상태 기록 갱신</strong> (자동 갱신 아님)</li></ol>"},
  "alert_email": {"title": "7. 알림 메일", "content": "<p><strong>발송 기준일: 2027년 1월 18일</strong> (마감 2027-01-20 기준 2일 전)</p><h3>7-1. 메일 제목</h3><pre>[검토 요청] 게임 콘텐츠 심의·운영 담당 (Trust &amp; Safety) — (주)바바이게임즈, 마감 2027-01-20</pre><h3>7-2. 메일 본문</h3><pre>최대한 님,\n\n게임 콘텐츠 심의·운영 담당 (Trust &amp; Safety) 공고 지원을 준비했어요.\n아래 내용 확인 후 검토 부탁드려요.\n\n■ 공고명: 게임 콘텐츠 심의·운영 담당 (Trust &amp; Safety)\n■ 회사: (주)바바이게임즈\n■ 마감일: 2027년 1월 20일\n■ 맞춤형 이력서: 핵심 경력 TikTok T&amp;S 4년, G1→G3 승진 2회, 최우수 사원 3회·분기 최우수 4회\n  보유 자격증: SQLD, GA4\n  JD 연계: 게임 UGC·커뮤니티 모니터링·판정, 가이드라인 기반 제재 조치, 정책 변경 반영·운영, 운영 리포트 작성\n\n■ 검토 요청\n  1. 맞춤형 이력서 초안을 확인해 주세요.\n  2. 보완 체크리스트·제출 전 확인 항목을 함께 점검해 주세요.\n  3. 문제 없으면 회사 채용 절차에 따라 직접 제출해 주세요. (최종 제출은 본인이 직접 해요.)\n\n알림 메일 수식으로는 지원이 완료되지 않아요.\n반드시 직접 제출까지 마쳐야 지원이 완료돼요.</pre><h3>7-3. 알림 메일 발송일 기록</h3><table><caption>공고별 알림 발송일 기록</caption><thead><tr><th scope=\"col\">공고명</th><th scope=\"col\">회사</th><th scope=\"col\">마감일</th><th scope=\"col\">발송 기준일</th><th scope=\"col\">실제 발송일</th><th scope=\"col\">발송 완료</th></tr></thead><tbody><tr><td>게임 콘텐츠 심의·운영 담당 (Trust &amp; Safety)</td><td>(주)바바이게임즈</td><td>2027-01-20</td><td>2027-01-18</td><td class=\"check-text\">미정</td><td class=\"check-text\">미정</td></tr></tbody></table>"},
  "maitu_date": "2027-01-18",
  "judge_summary": "경력·연봉·직무군·중복 지원 4개 항목 충족. 고용 형태는 사용자 확인 필요.",
  "raw_llm_text": "Mock LLM 응답 — 전체 분석 결과가 생성됐어요."
}
```"""
class MockHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length) if content_length else b"{}"
        try:
            payload = json.loads(body)
            model = payload.get("model", "unknown")
        except Exception:
            model = "unknown"

        response_data = {
            "id": "mock-id",
            "object": "chat.completion",
            "created": 1700000000,
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": MOCK_RESPONSE},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 100, "completion_tokens": 500, "total_tokens": 600},
        }

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(response_data, ensure_ascii=False).encode("utf-8"))

    def log_message(self, format, *args):
        print(f"[mock-llm] {args[0]}")


if __name__ == "__main__":
    server = HTTPServer(("127.0.0.1", 9999), MockHandler)
    print("[mock-llm] 목업 LLM 서버 실행 중: http://127.0.0.1:9999")
    server.serve_forever()
