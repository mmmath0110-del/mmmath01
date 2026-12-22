# -*- coding: utf-8 -*-
"""더블엠수학전문학원 학생 개인 리포트 생성기

사용법 (학생리포트 폴더 기준)
  python 도구/report.py check  시험/<시험폴더>       채점 확인표 출력
  python 도구/report.py make   시험/<시험폴더>       학생별 리포트(PDF·PNG) 생성 + 점수기록.xlsx 저장
  python 도구/report.py stats  <시작일> <끝일> [학년]  기간 통계(JSON) 출력 → 코멘트 작성용
  python 도구/report.py period <시작일> <끝일> [학년]  기간(주간·월간) 리포트 생성

시험 폴더에는 exam.json(시험 정보)과 results.json(학생 결과·코멘트)이 있어야 한다.
형식은 도구/형식안내.md 참고.
"""
import base64, json, os, pathlib, re, sys
from collections import OrderedDict

TOOL = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("REPORT_ROOT") or TOOL.parent).resolve()  # 연습할 때만 REPORT_ROOT 로 다른 폴더 지정
RECORD = ROOT / "점수기록.xlsx"
ACADEMY = "더블엠수학전문학원"
PHONE = "053-352-1117"
LOGO = base64.b64encode((TOOL / "logo.png").read_bytes()).decode()
LEVEL_ORDER = ["기본", "응용", "심화", "최상"]

# ───────────────────────── 공통 도우미 ─────────────────────────

def load(p):
    return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))


def call_name(name, override=None):
    if override:
        return override
    given = name[1:] if len(name) == 3 else (name[2:] if len(name) == 4 else name)
    last = given[-1]
    has_batchim = 0xAC00 <= ord(last) <= 0xD7A3 and (ord(last) - 0xAC00) % 28 != 0
    return given + ("이" if has_batchim else "")


def fmt(x):
    return str(int(x)) if float(x).is_integer() else f"{x:.1f}"


class Exam:
    def __init__(self, folder):
        self.folder = pathlib.Path(folder).resolve()
        e = load(self.folder / "exam.json")
        self.raw = e
        self.id = e.get("id") or self.folder.name
        self.title, self.date, self.grade = e["title"], e["date"], e["grade"]
        self.type = e.get("type", "daily")
        self.units = OrderedDict(e.get("units", {}))
        each = e.get("points_each", 1)
        self.qs = []
        for q in e["questions"]:
            q = dict(q); q["no"] = str(q["no"]); q.setdefault("points", each)
            self.units.setdefault(q["unit"], q["unit"][:4])
            self.qs.append(q)
        self.max = sum(q["points"] for q in self.qs)
        self.awards = e.get("awards")  # 예: [[90,"금상"],[80,"은상"],[70,"동상"]]
        self.levels = [l for l in LEVEL_ORDER if any(q.get("level") == l for q in self.qs)]
        self.levels += [l for l in dict.fromkeys(q.get("level") for q in self.qs) if l and l not in self.levels]
        r = load(self.folder / "results.json")
        self.students = [s for s in r["students"] if not s.get("absent")]
        for s in self.students:
            s["wrong"] = {str(k): v for k, v in s.get("wrong", {}).items()}
            s["partial"] = {str(k): v for k, v in s.get("partial", {}).items()}
            bad = [k for k in list(s["wrong"]) + list(s["partial"]) if k not in {q["no"] for q in self.qs}]
            if bad:
                sys.exit(f"[오류] {s['name']}: 없는 문항 번호 {bad}")
        scores = [self.score(s) for s in self.students]
        self.avg = sum(scores) / len(scores) if scores else 0
        self.top = max(scores) if scores else 0
        self.n = len(scores)
        # (선택) 전체 응시생 통계: 결과를 일부 학생만 넣었을 때, 성적표의 전체 평균·최고점 등을 그대로 쓴다
        self.stats = e.get("stats")
        if self.stats:
            self.avg, self.top, self.n = self.stats["avg"], self.stats["top"], self.stats["n"]
        self.cmp_label = (self.stats or {}).get("label", "반")

    def earned(self, s, q):
        if q["no"] in s["partial"]:
            return float(s["partial"][q["no"]])
        return 0.0 if q["no"] in s["wrong"] else float(q["points"])

    def score(self, s):
        return sum(self.earned(s, q) for q in self.qs)

    def mark(self, s, q):
        e = self.earned(s, q)
        return "ok" if e >= q["points"] else ("part" if e > 0 else "no")

    def award(self, score):
        for cut, name in (self.awards or []):
            if score >= cut:
                return name
        return ""

    def unit_rows(self, s):
        rows = []
        for u in self.units:
            qs = [q for q in self.qs if q["unit"] == u]
            if not qs:
                continue
            got, tot = sum(self.earned(s, q) for q in qs), sum(q["points"] for q in qs)
            ok = sum(self.mark(s, q) == "ok" for q in qs)
            rows.append(dict(unit=u, short=self.units[u], n=len(qs), ok=ok, got=got, tot=tot, p=got / tot,
                             part=any(self.mark(s, q) == "part" for q in qs),
                             mixed=len({q["points"] for q in qs}) > 1))  # 배점이 섞이면 문항 수 대신 점수로 표시
        return rows

    def level_rows(self, s):
        rows = []
        for l in self.levels:
            qs = [q for q in self.qs if q.get("level") == l]
            nos = [int(q["no"]) for q in qs if q["no"].isdigit()]
            sub = f"{min(nos)}~{max(nos)}번" if nos and max(nos) - min(nos) + 1 == len(nos) else f"{len(qs)}문항"
            got, tot = sum(self.earned(s, q) for q in qs), sum(q["points"] for q in qs)
            rows.append(dict(unit=l, sub=sub, ok=sum(self.mark(s, q) == "ok" for q in qs), n=len(qs), got=got, tot=tot, p=got / tot,
                             part=any(self.mark(s, q) == "part" for q in qs), mixed=len({q["points"] for q in qs}) > 1))
        return rows


# ───────────────────────── 화면 조각 ─────────────────────────

CSS = (TOOL / "style.css").read_text(encoding="utf-8")


def page(head, body, foot, cls=""):
    return f'<div class="page {cls}">{head}{body}{foot}</div>'


PAGE_NO = '<span class="pn"></span> / <span class="pt"></span>쪽'


def flow(head, blocks, foot):
    """여러 쪽짜리 리포트: 블록을 위에서부터 채우고, 쪽이 차면 다음 쪽으로 넘긴다(브라우저에서 PACK_JS가 처리).
    내용이 적으면 쪽 수가 줄고, 카드 사이가 억지로 벌어지지 않는다."""
    blk = "".join(f'<div class="blk">{b}</div>' for b in blocks if b and b.strip())
    return f'<div class="flow"><template class="hd">{head}</template><template class="ft">{foot}</template>{blk}</div>'


PACK_JS = """() => {
  for (const fl of [...document.querySelectorAll('.flow')]) {
    const hd = fl.querySelector('template.hd').innerHTML, ft = fl.querySelector('template.ft').innerHTML;
    const blocks = [...fl.querySelectorAll(':scope > .blk')];
    const pages = [];
    const newPage = () => { const p = document.createElement('div'); p.className = 'page flowp';
      p.innerHTML = hd + '<div class="body"></div>' + ft; fl.before(p); pages.push(p); return p; };
    const over = p => p.scrollHeight > p.clientHeight + 1 ||
      p.querySelector('.foot').getBoundingClientRect().bottom > p.getBoundingClientRect().bottom + 1;
    let pg = newPage();
    for (const b of blocks) {
      const body = pg.querySelector('.body'); body.appendChild(b);
      if (over(pg) && body.children.length > 1) { pg = newPage(); pg.querySelector('.body').appendChild(b); }
    }
    // 마지막 쪽에 카드 하나만 외롭게 남으면, 앞 쪽의 마지막 카드를 데리고 간다
    if (pages.length > 1) {
      const last = pages[pages.length - 1].querySelector('.body'), prev = pages[pages.length - 2].querySelector('.body');
      if (last.children.length === 1 && prev.children.length >= 3) last.prepend(prev.lastElementChild);
    }
    pages.forEach((p, i) => { p.querySelectorAll('.pn').forEach(e => e.textContent = i + 1);
      p.querySelectorAll('.pt').forEach(e => e.textContent = pages.length); });
    fl.remove();
  }
}"""


def header(title_top, title_main, right_big, right_small):
    return (f'<div class="head"><img src="data:image/png;base64,{LOGO}"><div><div class="t1">{title_top}</div>'
            f'<div class="t2">{title_main}</div></div><div class="right"><b>{right_big}</b><br>{right_small}</div></div>')


def footer(text):
    return f'<div class="foot"><span>{text}</span><span><b>{ACADEMY}</b> · {PHONE}</span></div>'


def ring(p, num, unit):
    r = 15.9; c = 2 * 3.14159 * r
    return (f'<div class="ring"><svg viewBox="0 0 36 36"><circle cx="18" cy="18" r="{r}" fill="none" stroke="#edf0f5" stroke-width="3.4"/>'
            f'<circle cx="18" cy="18" r="{r}" fill="none" stroke="#1c3a6b" stroke-width="3.4" stroke-linecap="round" '
            f'stroke-dasharray="{c*max(p,0.001):.2f} {c:.2f}"/></svg><div class="c"><div class="num">{num}</div><div class="unit">{unit}</div></div></div>')


def bars(rows, lw, sub_key="sub"):
    if not rows:
        return ""
    best = max(r["p"] for r in rows)
    out = []
    for r in rows:
        sub = r[sub_key] if sub_key in r else (f'{r["n"]}문항' if "n" in r else "")
        right = f'({fmt(r["got"])}/{fmt(r["tot"])}점)' if r.get("part") or r.get("mixed") or not r.get("n") else f'({r["ok"]}/{r["n"]})'
        out.append(f'<div class="bar"><div class="lb">{r["unit"]}<small>{sub}</small></div>'
                   f'<div class="tr"><div class="{"fl top" if r["p"] == best else "fl"}" style="width:{max(r["p"]*100,1.5):.1f}%"></div></div>'
                   f'<div class="vl">{round(r["p"]*100)}% <small>{right}</small></div></div>')
    return f'<div style="--lw:{lw}">{"".join(out)}</div>'


def compare(score, avg, top, mx, label="반"):
    rows = [("내 점수", score, "me"), (f"{label} 평균", avg, ""), (f"{label} 최고점", top, "")]
    return "".join(f'<div class="cmp"><span>{lb}</span><div class="tr"><div class="fl {c}" style="width:{max(v/mx*100,1.5):.1f}%"></div></div>'
                   f'<b>{fmt(round(v,1))}점</b></div>' for lb, v, c in rows)


def qgrid(ex, s):
    cols = 10 if len(ex.qs) > 12 else len(ex.qs)
    sym = {"ok": "○", "no": "✕", "part": "△"}
    cells = "".join(f'<div class="q {ex.mark(s, q)}"><div class="n">{q["no"]}</div><div class="m">{sym[ex.mark(s, q)]}</div>'
                    f'<div class="a">{ex.units[q["unit"]]}</div></div>' for q in ex.qs)
    part = '<span class="p">△ 부분 점수</span>' if any(ex.mark(s, q) == "part" for q in ex.qs) else ""
    return (f'<div class="grid" style="grid-template-columns:repeat({cols},1fr)">{cells}</div>'
            f'<div class="legend"><span class="o">○ 맞힘</span><span class="x">✕ 틀림</span>{part}<span>칸 아래 글자는 단원입니다</span></div>')


def detail_table(ex, s):
    qmap = {q["no"]: q for q in ex.qs}
    rows = ""
    def first_no(item):
        t = str(item[0]).replace(",", "~").split("~")[0].strip()
        return int(t) if t.isdigit() else 9999
    for item in sorted(s.get("detail", []), key=first_no):  # 적은 순서와 관계없이 문항 번호순
        q, why = str(item[0]), item[1]
        nx = item[2] if len(item) > 2 else ""
        if "~" in q or "," in q:
            nos = [str(x) for x in range(int(q.split("~")[0]), int(q.split("~")[1]) + 1)] if "~" in q else [x.strip() for x in q.split(",")]
            unit = "·".join(dict.fromkeys(ex.units[qmap[n]["unit"]] for n in nos))
            ans = "·".join(dict.fromkeys(str(s["wrong"].get(n, "부분")) for n in nos))
        else:
            unit = ex.units[qmap[q]["unit"]]
            ans = str(s["wrong"].get(q, "부분 점수" if q in s["partial"] else ""))
        rows += f'<tr><td class="qn">{q}번</td><td class="ar">{unit}</td><td class="sa">{ans}</td><td>{why}</td><td class="nx">{nx}</td></tr>'
    if not rows:
        return ""
    return ('<table class="det"><tr><th style="width:11mm">문항</th><th style="width:13mm">단원</th><th style="width:14mm">학생 답</th>'
            f'<th>어디서 놓쳤을까요?</th><th style="width:37mm">이렇게 지도합니다</th></tr>{rows}</table>')


def tags(xs):
    return "".join(f'<span class="tag">{x}</span>' for x in xs)


def li(xs):
    return "".join(f"<li>{x}</li>" for x in xs)


def score_card(ex, s, show_compare):
    sc = ex.score(s)
    n_ok = sum(ex.mark(s, q) == "ok" for q in ex.qs)
    aw = ex.award(sc)
    award = f'<div class="award">{aw}</div>' if aw else ""
    note = ""
    if ex.awards:
        note = "<div class='note'>" + " · ".join(f"{n} {c}점" for c, n in ex.awards) + f" (만점 {fmt(ex.max)}점)</div>"
    cmp_html = f'<div class="cmpbox">{compare(sc, ex.avg, ex.top, ex.max, ex.cmp_label)}</div>' if show_compare else ""
    return (f'<div class="card"><h3>종합 결과</h3><div class="score">{ring(sc/ex.max, fmt(sc), f"점 / {fmt(ex.max)}점")}'
            f'<div class="stats">맞힌 문항 <b>{n_ok}</b> / {len(ex.qs)}<br>정답률 <b>{round(sc/ex.max*100)}%</b><br>{award}</div>'
            f'{cmp_html}</div>{note}</div>')


def info_card(s, ex, rows):
    dl = "".join(f"<dt>{a}</dt><dd>{b}</dd>" for a, b in rows if b)
    return f'<div class="card"><h3>학생 정보</h3><dl class="who"><dt>이름</dt><dd class="name">{s["name"]}</dd>{dl}</dl></div>'


def stats_card(ex, s):
    """전체 응시생(과 같은 반)과 비교. exam.json 의 stats, results.json 학생의 rank·group 을 쓴다. 다른 학생 정보는 넣지 않는다."""
    st = ex.stats
    if not st:
        return ""
    sc = ex.score(s)
    def diff(a, b):
        d = round(a - b, 1)
        cls = "up" if d > 0 else ("dn" if d < 0 else "")
        return f'<span class="df {cls}">{"+" if d > 0 else ""}{d:.1f}</span>'
    rows = ""
    for sec in st.get("sections", []):
        mine = sum(ex.earned(s, q) for q in ex.qs if q.get("section") == sec["name"])
        rows += (f'<tr><td>{sec["name"]}</td><td class="r"><b>{fmt(mine)}</b> / {fmt(sec["max"])}</td>'
                 f'<td class="r">{sec["avg"]:.1f}</td><td class="r">{diff(mine, sec["avg"])}</td></tr>')
    rows += (f'<tr class="sum"><td>총점</td><td class="r"><b>{fmt(sc)}</b> / {fmt(ex.max)}</td>'
             f'<td class="r">{st["avg"]:.1f}</td><td class="r">{diff(sc, st["avg"])}</td></tr>')
    chips = [f'응시 <b>{st["n"]}</b>명', f'최고 <b>{fmt(st["top"])}</b>점']
    if "low" in st:
        chips.append(f'최저 <b>{fmt(st["low"])}</b>점')
    if s.get("rank"):
        chips.append(f'순위 <b>{s["rank"]}</b>등 / {st["n"]}명' + (" (공동)" if s.get("rank_tie") else ""))
    g = s.get("group")
    gline = ""
    if g:
        gline = (f'<div class="grp">같은 반 <b>{g["name"]}</b> ({g["n"]}명) · 평균 <b>{g["avg"]:.1f}</b>점 · 최고 <b>{fmt(g["top"])}</b>점'
                 f' · 내 점수와 반 평균 차이 {diff(sc, g["avg"])}점</div>')
    return (f'<div class="card"><h3>{st.get("label", "전체")} 응시생과 비교<small>{st.get("note", "")}</small></h3>'
            f'<table class="tl cmpt"><tr><th>구분</th><th class="r">내 점수</th><th class="r">{st.get("label", "전체")} 평균</th><th class="r">차이</th></tr>{rows}</table>'
            f'<div class="chips">{"".join(f"<span>{c}</span>" for c in chips)}</div>{gline}</div>')


# ───────────────────────── 데일리 (1장) ─────────────────────────

def build_daily(ex, s):
    cmp_ok = ex.n >= 3
    head = header(f"{ex.grade} · {ex.date}", f'{s["name"]} 학생 {ex.title} 리포트', ex.grade, "데일리 리포트")
    foot = footer(f"{ex.title} · 학원에서 채점·분석한 자료입니다.")
    nxt = s.get("next", [])
    body = f"""
  <div class="top">{info_card(s, ex, [("학교", s.get("school")), ("시험", ex.title), ("날짜", ex.date)])}{score_card(ex, s, cmp_ok)}</div>
  {f'<div class="card oneline"><b>한 줄 진단</b> &nbsp;{s["summary"]}</div>' if s.get("summary") else ""}
  <div class="charts2"><div class="card"><h3>단원별 정답률</h3>{bars(ex.unit_rows(s), "36mm")}</div>
    <div class="card"><h3>문항별 결과</h3>{qgrid(ex, s)}</div></div>
  {f'<div class="card"><h3>틀린 문제 살펴보기</h3>{detail_table(ex, s)}</div>' if s.get("detail") else ""}
  <div class="duo">
    <div class="card tc"><h3>선생님 한마디</h3><p>{s.get("teacher_comment", "")}</p></div>
    {f'<div class="card nextc"><h3>다음 수업에서</h3><ul>{li(nxt)}</ul></div>' if nxt else ""}
  </div>"""
    return page(head, body, foot, "auto")


# ───────────────────────── 정기·자체시험 (3장) ─────────────────────────

def build_exam(ex, s):
    c = call_name(s["name"], s.get("call"))
    head = header(ex.title, f'{s["name"]} 학생 개인별 성적 분석 리포트', ex.grade, PAGE_NO)
    foot = footer(f"{ex.title} · {ex.date} · 학원에서 채점·분석한 자료입니다.")
    letter = s.get("letter") or [
        f"안녕하세요, {ACADEMY}입니다. 이번 {ex.title} 결과를 보내 드립니다.",
        f"점수만 보내 드리기보다, {c}가 시험지에 남긴 풀이 과정을 한 문제씩 살펴 어디에서 잘했고 어디에서 막혔는지 이 리포트에 정리했습니다."]
    letter = "".join(f"<p>{x}</p>" for x in ([letter] if isinstance(letter, str) else letter))
    cmp_ok = ex.n >= 3
    lv = ex.level_rows(s)
    right_chart = (f'<div class="card"><h3>단계별 정답률</h3>{bars(lv, "24mm")}<div class="note">뒤 번호로 갈수록 어려워지는 구성 기준입니다.</div></div>'
                   if lv else "")
    hls = "".join(f'<div><b>{q}번</b>{t}</div>' for q, t in s.get("highlights", []))
    acs = ""
    for r in ex.unit_rows(s):
        b = ("s", "강점") if r["p"] >= 0.75 else (("m", "보통") if r["p"] >= 0.5 else ("w", "집중 보완"))
        acs += (f'<div class="ac"><div class="t"><b>{r["unit"]}<span class="badge {b[0]}">{b[1]}</span></b><span class="pct">{round(r["p"]*100)}%</span></div>'
                f'<div class="mini"><div style="width:{max(r["p"]*100,2):.0f}%"></div></div><p>{s.get("area_comment", {}).get(r["unit"], "")}</p></div>')
    improve = s.get("improve", [])
    diag_card = ""
    if improve:  # 단원별 진단 + 개선 방향을 한 카드로 (4주 계획 대신)
        chips = ""
        for r in ex.unit_rows(s):
            b = ("s", "강점") if r["p"] >= 0.75 else (("m", "보통") if r["p"] >= 0.5 else ("w", "보완"))
            chips += (f'<div class="uc"><div class="ut">{r["unit"]}</div><div class="mini"><div style="width:{max(r["p"]*100,2):.0f}%"></div></div>'
                      f'<div class="ub"><b>{round(r["p"]*100)}%</b><span class="badge {b[0]}">{b[1]}</span></div></div>')
        items = ""
        for i, it in enumerate(improve, 1):
            ev = f'<span class="ev">근거 {it["evidence"]}</span>' if it.get("evidence") else ""
            items += (f'<div class="ii"><span class="no">{i}</span><div><div class="it"><b>{it["title"]}</b>{ev}</div>'
                      f'<p>{it.get("diag", "")}</p><p class="how"><b>이렇게 개선해요</b> {it.get("how", "")}</p></div></div>')
        keep = f'<div class="keep"><b>지금처럼 지켜 갈 강점</b> {s["keep"]}</div>' if s.get("keep") else ""
        diag_card = (f'<div class="card diag"><h3>종합 진단 · {c}가 이렇게 개선하면 좋아요<small>시험지 풀이와 단원별 결과를 함께 보고 정리했습니다</small></h3>'
                     f'<div class="ucs" style="grid-template-columns:repeat({len(ex.unit_rows(s))},1fr)">{chips}</div>{items}{keep}</div>')
    wks = "".join(f'<div class="wk"><span class="w">{w}</span><div class="h">{h}</div><p>{t}</p></div>' for w, h, t in s.get("plan", []))
    home = "".join(f'<li><span>{i}</span>{t}</li>' for i, t in enumerate(s.get("home", []), 1))
    good, focus = s.get("tags_good", []), s.get("tags_focus", [])
    blocks = [
        f'<div class="card letter"><div class="hi">{c} 학부모님께</div>{letter}<div class="sign">{ACADEMY} 드림</div></div>',
        f'<div class="top">{info_card(s, ex, [("학교", s.get("school")), ("학년", ex.grade), ("시험", ex.title), ("날짜", ex.date)])}{score_card(ex, s, cmp_ok)}</div>',
        stats_card(ex, s),
        f'<div class="card oneline"><b>한 줄 진단</b> &nbsp;{s["summary"]}</div>' if s.get("summary") else "",
        (f'<div class="tags"><div class="tagbox g"><div class="tt">✓ 이런 점이 좋아요</div>{tags(good)}</div>'
         f'<div class="tagbox f"><div class="tt">! 이런 점을 함께 키워요</div>{tags(focus)}</div></div>') if good or focus else "",
        f'<div class="{"charts" if lv else ""}"><div class="card"><h3>단원별 정답률</h3>{bars(ex.unit_rows(s), "40mm")}</div>{right_chart}</div>',
        f'<div class="card"><h3>문항별 결과</h3>{qgrid(ex, s)}</div>',
        f'<div class="card"><h3>틀린 문제 하나하나 살펴보기<small>{c}의 시험지 풀이를 보고 정리했습니다</small></h3>{detail_table(ex, s)}</div>' if s.get("detail") else "",
        f'<div class="card"><h3>이 문제는 특히 잘 풀었어요</h3><div class="hl">{hls}</div></div>' if hls else "",
        diag_card or f'<div class="card"><h3>단원별 진단</h3><div class="areas">{acs}</div></div>',
        "" if improve else f'<div class="card"><h3>{c}를 위한 맞춤 학습 계획</h3><div class="weeks" style="grid-template-columns:repeat({max(len(s.get("plan", [])),1)},1fr)">{wks}</div></div>' if wks else "",
        f'<div class="card home"><h3>가정에서 이렇게 도와주세요</h3><ul>{home}</ul></div>' if home else "",
        f'<div class="closing"><div class="t">마무리 말씀</div>{s.get("closing", "")}<div class="sign">{ACADEMY} 드림</div></div>' if s.get("closing") else "",
    ]
    return flow(head, blocks, foot)


# ───────────────────────── 렌더링 ─────────────────────────

def html_doc(pages):
    return f'<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><style>{CSS}</style></head><body>{pages}</body></html>'


def render(jobs, outdir):
    """jobs: [(파일이름, html)]"""
    from playwright.sync_api import sync_playwright
    outdir.mkdir(parents=True, exist_ok=True)
    problems = []
    with sync_playwright() as p:
        b = None
        for ch in ("msedge", "chrome", None):  # 엣지 → 크롬 → 기본 크로미움 순서로 시도
            try:
                b = p.chromium.launch(channel=ch) if ch else p.chromium.launch(executable_path=os.environ.get("REPORT_BROWSER") or None)
                break
            except Exception:
                continue
        if b is None:
            sys.exit("[오류] 브라우저(엣지·크롬)를 찾지 못했습니다.")
        pg = b.new_page(viewport={"width": 794, "height": 1123}, device_scale_factor=3)
        for name, html in jobs:
            tmp = outdir / f"_{name}.html"
            tmp.write_text(html, encoding="utf-8")
            pg.goto(tmp.as_uri()); pg.wait_for_timeout(400)
            pg.evaluate(PACK_JS); pg.wait_for_timeout(100)
            over = pg.evaluate("""[...document.querySelectorAll('.page')].map(p=>{const f=p.querySelector('.foot');
                 return Math.round(p.getBoundingClientRect().bottom - f.getBoundingClientRect().bottom)})""")
            pages = pg.query_selector_all(".page")
            for old in [*outdir.glob(f"{name}_*쪽.png"), outdir / f"{name}.png"]:  # 쪽 수가 줄었을 때 예전 쪽 사진이 남지 않게
                old.unlink(missing_ok=True)
            for i, el in enumerate(pages, 1):
                el.screenshot(path=str(outdir / (f"{name}_{i}쪽.png" if len(pages) > 1 else f"{name}.png")))
            pg.pdf(path=str(outdir / f"{name}.pdf"), format="A4", print_background=True)
            tmp.unlink()
            heights = pg.evaluate("[...document.querySelectorAll('.page')].map(p=>p.getBoundingClientRect().height)")
            bad = [i + 1 for i, v in enumerate(over) if v < 20 or heights[i] > 1124]
            if bad:
                problems.append(f"{name}: {bad}쪽 내용이 넘칩니다 (글을 줄이세요)")
            print("  만듦:", name, f"({len(pages)}쪽)")
        b.close()
    for x in problems:
        print("[경고]", x)
    return not problems


# ───────────────────────── 점수 기록 ─────────────────────────

def save_record(ex):
    from openpyxl import Workbook, load_workbook
    if RECORD.exists():
        wb = load_workbook(RECORD)
    else:
        wb = Workbook(); wb.active.title = "시험기록"
        wb.active.append(["날짜", "시험ID", "시험명", "종류", "학년", "학생", "학교", "점수", "만점", "백분율", "반평균", "반평균백분율", "응시인원"])
        u = wb.create_sheet("단원기록"); u.append(["날짜", "시험ID", "학년", "학생", "단원", "얻은점수", "배점"])
    for name in ("시험기록", "단원기록"):
        ws = wb[name]
        keep = [r for r in ws.iter_rows(min_row=2, values_only=True) if r[1] != ex.id]
        ws.delete_rows(2, ws.max_row)
        for r in keep:
            ws.append(list(r))
    kind = "데일리" if ex.type == "daily" else "자체시험"
    for s in ex.students:
        sc = ex.score(s)
        wb["시험기록"].append([ex.date, ex.id, ex.title, kind, ex.grade, s["name"], s.get("school", ""), sc, ex.max,
                             round(sc / ex.max * 100, 1), round(ex.avg, 1), round(ex.avg / ex.max * 100, 1), ex.n])
        for r in ex.unit_rows(s):
            wb["단원기록"].append([ex.date, ex.id, ex.grade, s["name"], r["unit"], r["got"], r["tot"]])
    for ws in wb.worksheets:
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = max(9, min(28, max(len(str(c.value or "")) for c in col) * 1.8))
    wb.save(RECORD)
    print("  점수기록.xlsx 저장 완료")


def read_records(start, end, grade=None):
    from openpyxl import load_workbook
    wb = load_workbook(RECORD, read_only=True)
    tests = [dict(zip(["날짜", "시험ID", "시험명", "종류", "학년", "학생", "학교", "점수", "만점", "백분율", "반평균", "반평균백분율", "응시인원"], r))
             for r in wb["시험기록"].iter_rows(min_row=2, values_only=True)]
    units = [dict(zip(["날짜", "시험ID", "학년", "학생", "단원", "얻은점수", "배점"], r)) for r in wb["단원기록"].iter_rows(min_row=2, values_only=True)]
    ok = lambda r: start <= str(r["날짜"]) <= end and (not grade or r["학년"] == grade)
    return [r for r in tests if ok(r)], [r for r in units if ok(r)]


def period_stats(start, end, grade=None):
    tests, units = read_records(start, end, grade)
    out = OrderedDict()
    for r in sorted(tests, key=lambda r: (r["날짜"], r["시험ID"])):
        st = out.setdefault(r["학생"], dict(name=r["학생"], grade=r["학년"], school=r["학교"], tests=[], units=OrderedDict()))
        st["tests"].append(dict(date=str(r["날짜"]), title=r["시험명"], kind=r["종류"], score=r["점수"], max=r["만점"],
                                pct=r["백분율"], avg_pct=r["반평균백분율"]))
    for r in units:
        if r["학생"] in out:
            u = out[r["학생"]]["units"].setdefault(r["단원"], [0, 0])
            u[0] += r["얻은점수"]; u[1] += r["배점"]
    for st in out.values():
        p = [t["pct"] for t in st["tests"]]
        st["summary"] = dict(count=len(p), avg=round(sum(p) / len(p), 1), best=max(p), first=p[0], last=p[-1],
                             class_avg=round(sum(t["avg_pct"] for t in st["tests"]) / len(p), 1))
        st["units"] = OrderedDict((k, dict(got=v[0], tot=v[1], pct=round(v[0] / v[1] * 100, 1))) for k, v in st["units"].items())
    return out


# ───────────────────────── 기간 리포트 (2장) ─────────────────────────

def line_chart(tests):
    W, H, L, R, T, B = 680, 230, 40, 14, 14, 44
    n = len(tests)
    xs = [L + (W - L - R) * (i / (n - 1) if n > 1 else 0.5) for i in range(n)]
    y = lambda v: T + (H - T - B) * (1 - v / 100)
    grid = "".join(f'<line x1="{L}" x2="{W-R}" y1="{y(v)}" y2="{y(v)}" stroke="#e6e9f0" stroke-width="1"/>'
                   f'<text x="{L-6}" y="{y(v)+4}" text-anchor="end" font-size="11" fill="#7a8396">{v}</text>' for v in (0, 25, 50, 75, 100))
    def path(key):
        return " ".join(f"{'M' if i == 0 else 'L'}{xs[i]:.1f},{y(t[key]):.1f}" for i, t in enumerate(tests))
    avg = f'<path d="{path("avg_pct")}" fill="none" stroke="#9aa3b5" stroke-width="2" stroke-dasharray="5 4"/>'
    me = f'<path d="{path("pct")}" fill="none" stroke="#1c3a6b" stroke-width="2.4"/>'
    dots = "".join(f'<circle cx="{xs[i]:.1f}" cy="{y(t["pct"]):.1f}" r="4.5" fill="#1c3a6b" stroke="#fff" stroke-width="2"/>' for i, t in enumerate(tests))
    step = max(1, (n + 7) // 8)
    labels = "".join(f'<text x="{xs[i]:.1f}" y="{H-B+18}" text-anchor="middle" font-size="10.5" fill="#5a6478">{t["date"][5:].replace("-", "/")}</text>'
                     for i, t in enumerate(tests) if i % step == 0 or i == n - 1)
    lastv = (f'<text x="{xs[-1]:.1f}" y="{y(tests[-1]["pct"])-10:.1f}" text-anchor="middle" font-size="12" font-weight="700" fill="#1c3a6b">'
             f'{fmt(round(tests[-1]["pct"]))}</text>')
    return f'<svg viewBox="0 0 {W} {H}" style="width:100%">{grid}{avg}{me}{dots}{labels}{lastv}</svg>'


def build_period(st, c, label, start, end):
    S = st["summary"]
    call = call_name(st["name"], c.get("call"))
    diff = S["last"] - S["first"]
    head = header(f"{label} · {start} ~ {end}", f'{st["name"]} 학생 {label}', st["grade"], PAGE_NO)
    foot = footer(f"{start} ~ {end} 학원 시험 기록을 모아 정리한 자료입니다.")
    tiles = [("응시한 시험", f'{S["count"]}<small>회</small>'), ("평균 점수", f'{fmt(round(S["avg"]))}<small>점</small>'),
             ("최고 점수", f'{fmt(round(S["best"]))}<small>점</small>'),
             ("처음 → 마지막", f'{"+" if diff > 0 else ""}{fmt(round(diff))}<small>점</small>')]
    tiles_html = "".join(f'<div class="tile"><div class="k">{k}</div><div class="v">{v}</div></div>' for k, v in tiles)
    rows = "".join(f'<tr><td>{t["date"][5:].replace("-", "/")}</td><td>{t["title"]}</td><td>{t["kind"]}</td>'
                   f'<td class="r"><b>{fmt(t["score"])}</b> / {fmt(t["max"])}</td><td class="r">{fmt(round(t["pct"]))}점</td>'
                   f'<td class="r g">{fmt(round(t["avg_pct"]))}점</td></tr>' for t in st["tests"][-14:])
    urows = [dict(unit=u, sub="", ok=0, n=0, part=True, got=v["got"], tot=v["tot"], p=v["got"] / v["tot"]) for u, v in st["units"].items()]
    urows.sort(key=lambda r: -r["p"])
    letter = c.get("letter") or (f"안녕하세요, {ACADEMY}입니다. {int(start[5:7])}월 {int(start[8:])}일부터 {int(end[5:7])}월 {int(end[8:])}일까지 "
                                 f"{call}가 학원에서 본 시험 {S['count']}번의 결과를 모아 정리했습니다. "
                                 "점수의 변화와 단원별로 잘하는 부분, 더 다져야 할 부분을 함께 보실 수 있습니다.")
    good, focus, plan = c.get("good", []), c.get("focus", []), c.get("plan", [])
    fb = ""
    if good or focus:
        fb = ('<div class="fb">' + (f'<div class="card good"><h3>잘하고 있어요</h3><ul>{li(good)}</ul></div>' if good else "")
              + (f'<div class="card imp"><h3>함께 키워요</h3><ul>{li(focus)}</ul></div>' if focus else "") + '</div>')
    blocks = [
        f'<div class="card letter"><div class="hi">{call} 학부모님께</div><p>{letter}</p></div>',
        f'<div class="tiles">{tiles_html}</div>',
        (f'<div class="card"><h3>점수 변화<small>100점으로 환산한 점수입니다</small></h3>{line_chart(st["tests"])}'
         f'<div class="legend2"><span><i class="me"></i>{st["name"]}</span><span><i class="avg"></i>반 평균</span></div></div>'),
        (f'<div class="card"><h3>시험별 결과</h3><table class="tl"><tr><th>날짜</th><th>시험</th><th>종류</th><th class="r">점수</th>'
         f'<th class="r">100점 환산</th><th class="r">반 평균</th></tr>{rows}</table></div>'),
        f'<div class="card"><h3>단원별 누적 정답률<small>이 기간 동안 본 모든 시험을 합쳤습니다</small></h3>{bars(urows, "44mm")}</div>' if urows else "",
        fb,
        f'<div class="card plan"><h3>다음 기간 학습 계획</h3><ol>{li(plan)}</ol></div>' if plan else "",
        f'<div class="closing"><div class="t">선생님 말씀</div>{c.get("closing", "")}<div class="sign">{ACADEMY} 드림</div></div>' if c.get("closing") else "",
    ]
    return flow(head, blocks, foot)


# ───────────────────────── 글·숫자 맞는지 확인 ─────────────────────────

def unit_keys(unit, short=""):
    """글 속에서 단원을 알아볼 말: 단원 이름, 짧은 이름, '과/와'로 나눈 앞뒤 말(3글자 이상)."""
    keys = {unit}
    if short and len(short) >= 2:
        keys.add(short)
    for part in re.split(r"(?:과|와) ", unit):
        if len(part.replace(" ", "")) >= 3:
            keys.add(part.strip())
    return keys


def mention_warnings(who, good, focus, rates, shorts=None):
    """칭찬(good)에 낮은 단원, 보완(focus)에 높은 단원을 적었으면 알려 준다. rates: {단원: 0~1}"""
    if len(rates) < 2:
        return []
    out, lo, hi = [], min(rates.values()), max(rates.values())
    for unit, p in rates.items():
        keys = unit_keys(unit, (shorts or {}).get(unit, ""))
        hit = lambda texts: [t for t in texts if any(k in t for k in keys)]
        for t in hit(good):
            if p == lo or p < 0.7:
                out.append(f"{who}: '잘한 점'에 {unit}({round(p*100)}%)이 있는데, 이 학생에게 낮은 단원입니다 → \"{t}\"")
        for t in hit(focus):
            if p == hi or p >= 0.9:
                out.append(f"{who}: '보완할 점'에 {unit}({round(p*100)}%)이 있는데, 이 학생에게 높은 단원입니다 → \"{t}\"")
    return out


def detail_warnings(ex, s):
    """틀린 문항과 '틀린 문제 살펴보기' 표가 서로 맞는지."""
    if not s.get("detail"):
        return []
    covered = set()
    for item in s["detail"]:
        q = str(item[0])
        if "~" in q:
            a, b = q.split("~"); covered |= {str(x) for x in range(int(a), int(b) + 1)}
        else:
            covered |= {x.strip() for x in q.split(",")}
    lost = set(s["wrong"]) | set(s["partial"])
    out = []
    extra = sorted(covered - lost - {q["no"] for q in ex.qs if ex.mark(s, q) != "ok"}, key=lambda k: int(k) if k.isdigit() else 0)
    if extra:
        out.append(f"{s['name']}: 맞힌 문항 {','.join(extra)}번이 '틀린 문제 살펴보기'에 들어 있습니다")
    miss = sorted(lost - covered, key=lambda k: int(k) if k.isdigit() else 0)
    if miss and ex.type != "daily":
        out.append(f"{s['name']}: 틀린 {','.join(miss)}번 설명이 '틀린 문제 살펴보기'에 없습니다")
    return out


def exam_warnings(ex):
    out = []
    for s in ex.students:
        rates = {r["unit"]: r["p"] for r in ex.unit_rows(s)}
        out += mention_warnings(s["name"], s.get("tags_good", []) + [t for _, t in s.get("highlights", [])],
                                s.get("tags_focus", []), rates, ex.units)
        out += detail_warnings(ex, s)
    return out


def show_warnings(ws):
    for w in ws:
        print("[내용 확인]", w)
    if ws:
        print("  → 위 문장을 고치거나, 맞는 내용이면 그대로 두셔도 됩니다.")


# ───────────────────────── 명령 ─────────────────────────

def cmd_check(folder):
    ex = Exam(folder)
    print(f"[{ex.title}] {ex.grade} · {ex.date} · {len(ex.qs)}문항 · 만점 {fmt(ex.max)}점 · 응시 {len(ex.students)}명 · 반평균 {fmt(round(ex.avg,1))}")
    print("단원:", ", ".join(f"{u}({sum(q['unit']==u for q in ex.qs)})" for u in ex.units))
    for s in ex.students:
        sc = ex.score(s)
        part = f" 부분점수 {s['partial']}" if s["partial"] else ""
        aw = ex.award(sc)
        print(f"  {s['name']:<5} {fmt(sc):>5}점{(' ' + aw) if aw else ''}  틀림 {','.join(sorted(s['wrong'], key=lambda k: int(k) if k.isdigit() else 9999)) or '-'}{part}")
    show_warnings(exam_warnings(ex))


def cmd_make(folder):
    ex = Exam(folder)
    jobs = []
    for s in ex.students:
        html = html_doc(build_daily(ex, s) if ex.type == "daily" else build_exam(ex, s))
        jobs.append((f'{s["name"]}_{ex.title}', html))
    render(jobs, ex.folder / "결과물")
    save_record(ex)


def cmd_stats(start, end, grade=None):
    print(json.dumps(period_stats(start, end, grade), ensure_ascii=False, indent=1))


def cmd_period(start, end, grade=None):
    stats = period_stats(start, end, grade)
    outdir = ROOT / "기간리포트" / f"{start}_{end}{'_' + grade if grade else ''}"
    cpath = outdir / "comments.json"
    if not cpath.exists():
        sys.exit(f"[중단] 코멘트 파일이 없습니다: {cpath}")
    comments = load(cpath)
    label = comments.get("label", "학습 리포트")
    jobs = []
    for name, st in stats.items():
        c = comments.get("students", {}).get(name)
        if not c:
            print("  코멘트 없음, 건너뜀:", name); continue
        show_warnings(mention_warnings(name, c.get("good", []), c.get("focus", []),
                                       {u: v["got"] / v["tot"] for u, v in st["units"].items() if v["tot"]}))
        jobs.append((f"{name}_{label}", html_doc(build_period(st, c, label, start, end))))
    render(jobs, outdir)


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__); sys.exit()
    {"check": cmd_check, "make": cmd_make, "stats": cmd_stats, "period": cmd_period}[a[0]](*a[1:])
