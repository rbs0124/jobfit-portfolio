"""사람 판정 도구(웹): data/validation/wrong_label_check.csv 를 브라우저에서 한 건씩 판정하고, 누를 때마다 바로 저장한다.
로컬 전용(127.0.0.1). 정답 키(wrong_label_key.csv)는 읽지 않는다(블라인드). 공고 제목이 있으므로 외부에 띄우지 않는다.
저장소 루트에서: python scripts/label_validation.py [시트 경로] [포트]  → http://127.0.0.1:8765
  판정자 1: 기본 시트(data/validation/wrong_label_check.csv)
  추가 판정자: python scripts/label_validation.py data/validation/wrong_label_check_judge2.csv
               (파일이 없으면 기본 시트에서 판정·메모를 지운 빈 시트를 만든다)
단축키: 1 = 완전히 틀림, 0 = 관련 있음, ←/→ 이동"""
import csv, json, os, sys, webbrowser
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_SHEET = "data/validation/wrong_label_check.csv"
PATH = sys.argv[1] if len(sys.argv) > 1 and __name__ == "__main__" else BASE_SHEET
with open(PATH if os.path.exists(PATH) else BASE_SHEET, encoding="utf-8-sig", newline="") as f:
    rows = list(csv.reader(f))
head, body = rows[0], rows[1:]
LBL, MEMO = len(head) - 2, len(head) - 1
if not os.path.exists(PATH):   # 새 판정자: 판정자 1의 답이 보이지 않게 비운다
    for r in body:
        r[LBL] = r[MEMO] = ""


def read(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


# 공고 상세: 시트 id → (질의 공고, 추천 공고). 질의는 test, 추천 후보는 base 세트.
MAP = {r["id"]: (r["query_job_id"], r["job_id"]) for r in read("data/validation/wrong_label_map.csv")}


def load_set(name):
    d = f"data/sets/{name}/"
    comp = {c["company_id"]: c for c in read(d + "companies.csv")}
    rname = {r["role_id"]: r["name"] for r in read(d + "roles.csv")}
    roles, skills = defaultdict(list), defaultdict(lambda: defaultdict(list))
    for r in read(d + "job_role.csv"):
        roles[r["job_id"]].append(rname[r["role_id"]])
    for r in read(d + "job_skill.csv"):
        t, s = r["skill_id"].split(":", 1)
        skills[r["job_id"]][f"{t}_{r['relation']}"].append(s)
    out = {}
    for j in read(d + "jobs.csv"):
        c = comp.get(j["company_id"], {})
        yrs = lambda v: v and str(int(float(v)))  # noqa: E731
        lo, hi = yrs(j["career_min"]), yrs(j["career_max"])
        out[j["job_id"]] = dict(title=j["title"], company=c.get("name", ""), industry=c.get("industry", ""),
                                career=(f"경력 {lo}~{hi}년" if lo and hi else f"경력 {lo}년 이상" if lo
                                        else f"경력 ~{hi}년" if hi else "경력 무관/미기재"),
                                location=j["location"], posted=j["posted_at"], url=j["url"],
                                roles=roles[j["job_id"]], skills=skills[j["job_id"]])
    return out


TEST, BASE = load_set("test"), load_set("base")


def save():
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([head] + body)
    os.replace(tmp, PATH)  # 중간에 끊겨도 원본이 깨지지 않게


PAGE = """<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Wrong@10 사람 판정</title>
<style>
body{font-family:system-ui,'Malgun Gothic',sans-serif;max-width:1200px;margin:0 auto;padding:16px;background:#fafafa;color:#222}
.bar{height:8px;background:#ddd;border-radius:4px;overflow:hidden}.bar i{display:block;height:100%;background:#3a7}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:12px 0}@media(max-width:800px){.cols{grid-template-columns:1fr}}
.card{background:#fff;border:1px solid #ddd;border-radius:8px;padding:16px}
h3{margin:0 0 8px;font-size:14px;color:#666}h4{margin:12px 0 4px;font-size:13px;color:#555}
.big{font-size:19px;font-weight:600}.big a{color:inherit}.meta{color:#666;font-size:13px;margin:4px 0}
.chips span{display:inline-block;background:#eef;border-radius:4px;padding:2px 7px;margin:2px;font-size:13px}.chips.pref span{background:#f3f3f3;color:#555}
.shown span{background:#ffe9a8;font-weight:600}
ul{margin:2px 0;padding-left:18px;font-size:14px;line-height:1.55}ul.pref{color:#555}
details{margin-top:10px;border-top:1px dashed #ccc;padding-top:6px}summary{cursor:pointer;color:#555;font-size:13px}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.act{position:sticky;bottom:0;background:#fafafa;padding:10px 0;border-top:1px solid #ddd}
button{font-size:16px;padding:10px 18px;border-radius:6px;border:1px solid #aaa;background:#fff;cursor:pointer}
button.on1{background:#d33;color:#fff;border-color:#d33}button.on0{background:#3a7;color:#fff;border-color:#3a7}
input[type=text]{flex:1;min-width:200px;font-size:15px;padding:9px}
#grid{display:flex;flex-wrap:wrap;gap:3px;margin-top:12px}#grid a{width:26px;height:22px;font-size:11px;display:flex;align-items:center;justify-content:center;border-radius:3px;background:#e4e4e4;cursor:pointer;color:#333;text-decoration:none}
#grid a.l1{background:#f2b8b8}#grid a.l0{background:#b8e2c8}#grid a.cur{outline:2px solid #333}
.muted{color:#888;font-size:13px}
</style>
<div class="row" style="justify-content:space-between"><b id="prog"></b><label class="muted"><input type="checkbox" id="hide"> 추천 공고 직무 라벨 숨기기</label></div>
<div class="bar"><i id="pbar"></i></div>
<div class="cols">
 <div class="card"><h3>질의 (구직자) — 이 직무·스킬을 가진 사람에게</h3><div class="big" id="qr"></div>
  <h4>보유 스킬 (모델 입력)</h4><div class="chips shown" id="qs"></div>
  <details id="qd"><summary>질의를 만든 원 공고 보기</summary><div id="qpost"></div></details></div>
 <div class="card"><h3>추천 공고 · <span id="rank"></span>위</h3><div id="jpost"></div></div>
</div>
<div class="act">
<div class="row"><button id="b1">1 · 완전히 틀림</button><button id="b0">0 · 관련 있음</button>
<input type="text" id="memo" placeholder="메모 (선택, Enter로 저장)"></div>
<div class="row" style="margin-top:8px"><button id="prev">← 이전</button><button id="next">다음 →</button><button id="skip">다음 미판정</button><span class="muted" id="st"></span></div>
</div>
<div id="grid"></div>
<script>
let D=[],i=0;const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const chips=(a,c='')=>a&&a.length?`<div class="chips ${c}">${a.map(x=>`<span>${esc(x)}</span>`).join('')}</div>`:'<div class="muted">없음</div>';
const list=(a,c='')=>a&&a.length?`<ul class="${c}">${a.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`:'<div class="muted">없음</div>';
function post(p,showRoles){const k=p.skills||{};
 return `<div class="big"><a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.title)} ↗</a></div>
 <div class="meta">${esc(p.company)}${p.industry?' · '+esc(p.industry):''} · ${esc(p.career)} · ${esc(p.location)} · 게시 ${esc(p.posted)}</div>
 ${showRoles?`<div class="meta">직무: ${esc((p.roles||[]).join(' / '))}</div>`:''}
 <h4>기술 스택 (필수)</h4>${chips(k.tech_used)}<h4>기술 스택 (우대)</h4>${chips(k.tech_preferred,'pref')}
 <h4>주요 업무·자격요건</h4>${list(k.experience_used)}<h4>우대사항</h4>${list(k.experience_preferred,'pref')}
 ${(k.domain_used||k.domain_preferred)?`<h4>도메인</h4>${chips([...(k.domain_used||[]),...(k.domain_preferred||[])])}`:''}`}
try{$('hide').checked=localStorage.getItem('hide')==='1'}catch(e){}
$('hide').onchange=()=>{try{localStorage.setItem('hide',$('hide').checked?'1':'0')}catch(e){};show()};
fetch('/data').then(r=>r.json()).then(d=>{D=d;const n=D.findIndex(x=>!x.label);i=n<0?0:n;show()});
function show(){const x=D[i],done=D.filter(x=>x.label).length;
 $('prog').textContent=`${done} / ${D.length} 완료 (남은 ${D.length-done})`;$('pbar').style.width=100*done/D.length+'%';
 $('qr').textContent=x.qr;$('qs').innerHTML=chips(x.qs.split(', '),'shown');$('qpost').innerHTML=post(x.q,true);
 $('rank').textContent=x.rank;$('jpost').innerHTML=post(x.j,!$('hide').checked);$('memo').value=x.memo;
 $('b1').className=x.label==='1'?'on1':'';$('b0').className=x.label==='0'?'on0':'';
 $('grid').innerHTML=D.map((y,k)=>`<a class="${y.label?'l'+y.label:''} ${k===i?'cur':''}" onclick="go(${k})">${k+1}</a>`).join('');}
function go(k){i=Math.max(0,Math.min(D.length-1,k));$('st').textContent='';show();scrollTo(0,0)}
function put(label,adv){const x=D[i];const memo=$('memo').value;
 fetch('/label',{method:'POST',body:JSON.stringify({id:x.id,label,memo})}).then(r=>{if(!r.ok)throw 0;
  x.label=label;x.memo=memo;
  if(adv){const n=D.findIndex((y,k)=>k>i&&!y.label);go(n<0?i+1:n)}else show();$('st').textContent='저장됨 ✓'}).catch(()=>$('st').textContent='⚠ 저장 실패 — 서버 확인')}
$('b1').onclick=()=>put('1',1);$('b0').onclick=()=>put('0',1);
$('prev').onclick=()=>go(i-1);$('next').onclick=()=>go(i+1);
$('skip').onclick=()=>{const n=D.findIndex((y,k)=>k>i&&!y.label);go(n<0?D.findIndex(y=>!y.label):n)};
$('memo').onkeydown=e=>{if(e.key==='Enter'&&D[i].label)put(D[i].label,0)};
document.onkeydown=e=>{if(e.target.tagName==='INPUT')return;
 if(e.key==='1')put('1',1);else if(e.key==='0')put('0',1);else if(e.key==='ArrowLeft')go(i-1);else if(e.key==='ArrowRight')go(i+1)};
</script></html>"""


class H(BaseHTTPRequestHandler):
    def _send(self, code, data, ctype):
        b = data.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/data":
            d = [dict(id=r[0], qr=r[1], qs=r[2], rank=r[3], q=TEST[MAP[r[0]][0]], j=BASE[MAP[r[0]][1]],
                      label=r[LBL].strip(), memo=r[MEMO]) for r in body]
            self._send(200, json.dumps(d, ensure_ascii=False), "application/json")
        else:
            self._send(200, PAGE, "text/html")

    def do_POST(self):
        try:
            m = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert m["label"] in ("0", "1")
            r = next(r for r in body if r[0] == str(m["id"]))
        except Exception:
            return self._send(400, "bad request", "text/plain")
        r[LBL], r[MEMO] = m["label"], str(m.get("memo", "")).strip()
        save()
        self._send(200, "ok", "text/plain")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8765
    url = f"http://127.0.0.1:{port}"
    print(f"시트: {PATH}\n{url} 에서 판정하세요. 끝내려면 Ctrl+C (판정은 누를 때마다 이미 저장됨)")
    webbrowser.open(url)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
