"""API 테스트 스크립트"""
import json
import urllib.request
import urllib.error

# 샘플 데이터 읽기
with open("../sample/input-2.txt", encoding="utf-8") as f:
    jd_text = f.read()

user_profile = """TikTok(Bytedance LLC) T&S 4년, 콘텐츠 모더레이터·emerging product 팀.
승진 2회(G1→G3), 최우수 사원 3회, 분기 최우수 4회.
가이드라인 개선·Policy Playbook 신설, 신종 어뷰징 탐지, 멀티 플랫폼 모더레이션.
SQLD, GA4 자격증 보유. TOEIC Speaking AL."""

payload = json.dumps({
    "jd_text": jd_text,
    "user_profile": user_profile,
}).encode("utf-8")

req = urllib.request.Request(
    "http://localhost:8000/analyze",
    data=payload,
    headers={"Content-Type": "application/json"},
    method="POST",
)

try:
    with urllib.request.urlopen(req, timeout=60) as response:
        data = json.loads(response.read().decode("utf-8"))
        print("=== 분석 결과 ===\n")
        for key, value in data.items():
            if key != "analyzed_at":
                print(f"--- {key} ---")
                print(value)
                print()
        print(f"\n분석 시각: {data.get('analyzed_at', 'N/A')}")
except urllib.error.HTTPError as e:
    print(f"HTTP 에러: {e.code}")
    print(e.read().decode("utf-8"))
except Exception as e:
    print(f"에러: {e}")
