"""분석 API 테스트"""
import json
import urllib.request
import urllib.error

# 샘플 JD (간결한 버전)
jd_text = """제목: 게임 콘텐츠 심의·운영 담당 (Trust & Safety)
회사: (주)바바이게임즈
경력: 2년 이상
연봉: 3,600만 원 ~ 4,000만 원
고용형태: 정규직
마감일: 2027년 1월 20일
업무 내용:
  - 게임 내 UGC·커뮤니티 콘텐츠 모니터링 및 판정
  - 이용약관·커뮤니티 가이드라인에 따른 제재 조치
  - 등급 분류 고시·정책 변경 사항 반영 및 운영
  - 월간 운영 리포트 작성"""

user_profile = """경력: TikTok(Bytedance LLC) T&S 4년, 콘텐츠 모더레이터·emerging product 팀
성과: 승진 2회(G1→G3), 최우수 사원 3회, 분기 최우수 4회
주요 업무: 가이드라인 개선·Policy Playbook 신설, 신종 어뷰징 탐지, 멀티 플랫폼 모더레이션
자격증: SQLD, GA4, TOEIC Speaking AL"""

payload = json.dumps({
    "jd": jd_text,
    "user_profile": user_profile,
}).encode("utf-8")

req = urllib.request.Request(
    "http://127.0.0.1:8000/analyze",
    data=payload,
    headers={"Content-Type": "application/json"},
    method="POST",
)

try:
    with urllib.request.urlopen(req, timeout=30) as response:
        data = json.loads(response.read().decode("utf-8"))
        print("=== 분석 결과 ===\n")
        for key in ["jd_summary", "criteria_judgment", "resume_draft", "checklist", "pre_submit_check", "next_actions", "alert_email"]:
            item = data.get(key, {})
            print(f"--- {item.get('title', key)} ---")
            print(item.get("content", ""))
            print()
        print(f"알림 기준일: {data.get('maitu_date', 'N/A')}")
        print(f"판정 요약: {data.get('judge_summary', 'N/A')}")
except urllib.error.HTTPError as e:
    print(f"HTTP 에러: {e.code}")
    print(e.read().decode("utf-8"))
except Exception as e:
    print(f"에러: {e}")
