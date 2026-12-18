# -*- coding: utf-8 -*-
"""연습 실행: 연습자료(가짜 학생 4명)로 데일리·자체시험·월간 리포트를 모두 만들어 본다.
실제 점수기록.xlsx 는 건드리지 않고, 결과는 도구/연습자료 안에만 생긴다.
실행:  python 도구/연습실행.py
"""
import os, pathlib, subprocess, sys

TOOL = pathlib.Path(__file__).resolve().parent
PRACTICE = TOOL / "연습자료"
env = dict(os.environ, REPORT_ROOT=str(PRACTICE), PYTHONIOENCODING="utf-8")

# 지난 연습 결과 지우기 (연습자료 안의 결과물·기록만)
# (구글 드라이브가 동기화 중이면 폴더는 못 지우므로 파일만 지우고, 못 지우면 덮어쓴다)
for f in [PRACTICE / "점수기록.xlsx", *PRACTICE.glob("시험/*/결과물/*"), *PRACTICE.glob("기간리포트/*/*.p[dn][fg]")]:
    try:
        f.unlink(missing_ok=True)
    except OSError:
        pass

def run(*args):
    print(">", " ".join(args))
    r = subprocess.run([sys.executable, str(TOOL / "report.py"), *args], env=env)
    if r.returncode:
        sys.exit("[실패] 위 오류를 확인하세요.")

for folder in sorted(PRACTICE.glob("시험/*")):
    run("check", str(folder))
    run("make", str(folder))
run("period", "2026-12-01", "2026-12-31", "중1")

print("\n[성공] 연습 리포트를 모두 만들었습니다.")
print("결과 보기:", PRACTICE / "시험", "각 폴더의 결과물,", PRACTICE / "기간리포트")
