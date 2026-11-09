"""논문·포스터용 Neo4j 그래프 그림 (Neo4j Browser의 SVG/PNG 내보내기 + 2배 해상도 화면 캡처).

준비: Neo4j(7474/7687) 실행, 저장소 루트 .env 에 NEO4J_USER / NEO4J_PASSWORD.
실행: .venv/Scripts/python.exe scripts/capture_neo4j.py [출력 폴더] [--live]   (기본: board_build/captures)
      --live 는 기업 노드에 실제 기업명을 표시해 board_build/captures/live/ 에 저장 (논문·포스터용 아님)

캡처 전용 빈 프로필에 접속 정보·스타일(밝은 테마, 결과 노드 자동 연결 끔, 기업명 숨김)을 넣고 쿼리마다
neo4j_<이름>.svg / .png(Neo4j 내보내기)와 neo4j_<이름>_screen.png(그래프 영역 2배 캡처)를 저장한다.
"""

import asyncio
import base64
import json
import sys
import urllib.parse
from pathlib import Path

from capture_screens import CDP, LIVE, ROOT, connect, out_dir, with_chrome

BROWSER = "http://localhost:7474/browser/"

GRASS = {
    "node": {"diameter": "50px", "color": "#A5ABB6", "border-color": "#9AA1AC", "border-width": "2px",
             "text-color-internal": "#FFFFFF", "font-size": "12px"},
    "relationship": {"color": "#A5ABB6", "shaft-width": "1.5px", "font-size": "9px", "padding": "3px",
                     "text-color-external": "#000000", "text-color-internal": "#FFFFFF", "caption": "<type>"},
    "node.Job": {"color": "#4C8EDA", "border-color": "#2870c2", "text-color-internal": "#FFFFFF",
                 "diameter": "60px", "caption": "{category}"},
    "node.Skill": {"color": "#57C7A4", "border-color": "#2fa883", "text-color-internal": "#1f2d3d",
                   "diameter": "72px", "caption": "{name}"},
    "node.Company": {"color": "#F79767", "border-color": "#f36924", "text-color-internal": "#FFFFFF",
                     "diameter": "55px", "caption": "<type>"},  # 국내 기업명 가림
    "node.Role": {"color": "#C990C0", "border-color": "#b261a5", "text-color-internal": "#FFFFFF",
                  "diameter": "70px", "caption": "{name}"},
}

JOBS4 = "['wanted:37473','wanted:369598','wanted:336499','wanted:364333']"  # 백엔드2·프론트·AI, 기술 일부 공유

QUERIES = {
    # 논문 그림 2: 관계 종류마다 1개
    "schema": "MATCH (c:Company)-[h:HIRES]->(j:Job {job_id:'wanted:373605'})-[hr:HAS_ROLE]->(ro:Role {name:'서버 개발자'})"
              "-[n:NEEDS]->(java:Skill {name:'Java'}) MATCH (j)-[r1:REQUIRES]->(java) "
              "MATCH (j)-[r2:PREFERS]->(kafka:Skill {name:'Kafka'}) MATCH (java)-[co:CO_OCCURS]-(sb:Skill {name:'Spring Boot'}) "
              "MATCH (java)-[pr:PREREQUISITE]->(sb) RETURN c, h, j, hr, ro, n, java, r1, r2, kafka, co, sb, pr LIMIT 1",
    # 공고 1건 중심
    "job": "MATCH (j:Job {job_id:'wanted:373605'}) OPTIONAL MATCH (c:Company)-[h:HIRES]->(j) "
           "OPTIONAL MATCH (j)-[r:REQUIRES|PREFERS]->(s:Skill) OPTIONAL MATCH (j)-[hr:HAS_ROLE]->(ro:Role) "
           "RETURN j, c, h, r, s, hr, ro",
    # 유기적 연결: 직군이 다른 공고 4건이 기업·직무·기술(동시출현·직무 요구 비율)로 얽힌 모습
    "connected": f"MATCH (j:Job) WHERE j.job_id IN {JOBS4} "
                 "OPTIONAL MATCH (c:Company)-[h:HIRES]->(j) OPTIONAL MATCH (j)-[hr:HAS_ROLE]->(r:Role) "
                 "MATCH (j)-[rq:REQUIRES]->(s:Skill) "
                 "WITH collect(DISTINCT j) AS js, collect(DISTINCT c) AS cs, collect(DISTINCT h) AS hs, "
                 "collect(DISTINCT r) AS rs, collect(DISTINCT hr) AS hrs, collect(DISTINCT s) AS ss, collect(DISTINCT rq) AS rqs "
                 "CALL { WITH ss MATCH (a:Skill)-[co:CO_OCCURS]->(b:Skill) WHERE a IN ss AND b IN ss "
                 "WITH co ORDER BY co.count DESC LIMIT 12 RETURN collect(co) AS cos } "
                 "CALL { WITH rs, ss MATCH (r:Role)-[n:NEEDS]->(s:Skill) WHERE r IN rs AND s IN ss AND n.relation = 'used' "
                 "WITH n ORDER BY n.share DESC LIMIT 10 RETURN collect(n) AS ns } "
                 "RETURN js, cs, hs, rs, hrs, ss, rqs, cos, ns",
}


def env():
    return dict(l.strip().split("=", 1) for l in (ROOT / ".env").read_text(encoding="utf-8").splitlines()
                if "=" in l and not l.lstrip().startswith("#"))


HOOK_JS = """(() => {
  window.__dl = null; window.__blob = null;
  if (!URL.__hooked) {  // 내보내기가 만든 Blob 자체를 잡아 둔다 (blob 주소는 곧바로 해제됨)
    const create = URL.createObjectURL;
    URL.createObjectURL = (b) => { window.__blob = b; return create(b); };
    URL.__hooked = true;
  }
  const grab = (a) => { if (a.download) { window.__dl = a.href; return true; } return false; };
  const P = HTMLAnchorElement.prototype;
  if (!P.__hooked) {
    const click = P.click, disp = P.dispatchEvent;
    P.click = function () { if (!grab(this)) return click.call(this); };
    P.dispatchEvent = function (e) { if (e.type === 'click' && grab(this)) return true; return disp.call(this, e); };
    P.__hooked = true;
  }
  return true;
})()"""


async def run(out: Path):
    e = env()
    conn = {"allConnectionIds": ["$$discovery"], "activeConnection": "$$discovery", "useDb": "neo4j",
            "connectionsById": {"$$discovery": {
                "id": "$$discovery", "name": "$$discovery", "type": "bolt", "db": "neo4j",
                "host": "neo4j://localhost:7687", "authenticationMethod": "NATIVE", "authEnabled": True,
                "username": e.get("NEO4J_USER", "neo4j"), "password": e["NEO4J_PASSWORD"]}}}
    settings = {"theme": "normal", "connectResultNodes": False, "initCmd": "", "playImplicitInitCommands": False,
                "showWheelZoomInfo": False, "allowUserStats": False, "allowCrashReports": False}
    async with await connect() as ws:
        c = CDP(ws)
        await c.send("Page.enable")
        await c.send("Emulation.setDeviceMetricsOverride", width=1600, height=1000, deviceScaleFactor=2, mobile=False)
        # 앱이 뜨기 전에 매번 넣는다 (Neo4j Browser는 페이지를 떠날 때 기본 설정을 다시 저장해 덮어씀)
        await c.send("Page.addScriptToEvaluateOnNewDocument", source=f"""if (location.port === '7474') {{
            localStorage.setItem('neo4j.connections', {json.dumps(json.dumps(conn))});
            localStorage.setItem('neo4j.grass', {json.dumps(json.dumps(GRASS))}); }}""")

        async def run_cmd(cmd, fix_settings=False):
            await c.send("Page.navigate", url=BROWSER + "?cmd=edit&arg=" + urllib.parse.quote(cmd))
            await c.wait("document.querySelector('[data-testid=editor-Run]') && document.body.innerText.includes('neo4j$')", 60)
            await asyncio.sleep(1.5)
            if fix_settings:
                # 저장된 값만으로는 다시 불러온 뒤 반영되지 않아, 실행 직전 설정 화면의 체크박스를 직접 끈다
                await c.js("document.querySelector('[data-testid=navigationSettings]').click()")
                await asyncio.sleep(0.8)
                await c.js("""(() => { const cb = [...document.querySelectorAll('input[type=checkbox]')]
                    .find((x) => (x.closest('div,label')?.innerText || '').includes('Connect result nodes'));
                    if (cb && cb.checked) cb.click(); })()""")
                await asyncio.sleep(0.3)
                await c.js("document.querySelector('[data-testid=navigationSettings]').click()")
                await asyncio.sleep(0.5)
            await c.js("document.querySelector('[data-testid=editor-Run]').click()")

        for k, v in settings.items():
            await run_cmd(f":config {k}: {json.dumps(v)}")
            await asyncio.sleep(1)

        for name, query in QUERIES.items():
            await run_cmd(query, fix_settings=True)
            await c.wait("document.querySelector('[data-testid=frame] svg .node')", 60)
            # 프레임 최대화 후 배치가 멈출 때까지 대기
            await c.js("""(() => { const f = document.querySelector('[data-testid=frame]');
                const b = [...f.querySelectorAll('button')].find((x) => /fullscreen/i.test(x.title || x.getAttribute('aria-label') || ''));
                if (b) b.click(); return !!b; })()""")
            await asyncio.sleep(5)
            print(name, "relationships drawn:", await c.js("document.querySelectorAll('svg.neod3viz .relationship').length"))
            for kind in ("SVG",):  # PNG 내보내기는 headless에서 빈 값 → 아래 화면 캡처(2배)로 대신
                # 내보내기는 <a download>를 눌러 저장하므로, 그 링크(blob)를 가로채 내용을 직접 받는다
                await c.js(HOOK_JS)
                await c.js("document.querySelector('[data-testid=frame-export-dropdown]').click()")
                await asyncio.sleep(0.5)
                await c.js(f"document.querySelector('[data-testid=export{kind}Button]').click()")
                await c.wait("window.__dl && window.__blob", 20)
                data = await c.js("""(async () => { try {
                    const u = new Uint8Array(await window.__blob.arrayBuffer());
                    let s = ''; for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode(...u.subarray(i, i + 0x8000));
                    return btoa(s); } catch (e) { return {error: String(e), url: String(window.__dl).slice(0, 60)}; } })()""")
                if not isinstance(data, str):
                    raise RuntimeError(f"내보내기 데이터 없음: {str(data)[:200]}")
                dst = out / f"neo4j_{name}.{kind.lower()}"
                dst.write_bytes(base64.b64decode(data))
                print("saved", dst.name)
            # PNG: Overview 패널·확대 버튼을 숨기고, 노드·관계가 그려진 영역만 잘라 2배 해상도로 저장
            rect = await c.js("""(() => {
                const st = document.createElement('style');
                st.textContent = '[data-testid=vizInspector], [class*=ZoomHolder], [class*=zoom] { display: none !important; }';
                document.head.appendChild(st);
                const els = document.querySelectorAll('svg.neod3viz .node, svg.neod3viz .relationship');
                let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
                els.forEach((e) => { const r = e.getBoundingClientRect();
                    x0 = Math.min(x0, r.left); y0 = Math.min(y0, r.top); x1 = Math.max(x1, r.right); y1 = Math.max(y1, r.bottom); });
                const p = 30;
                return {x: Math.max(0, x0 - p), y: Math.max(0, y0 - p), width: x1 - x0 + 2 * p, height: y1 - y0 + 2 * p};
            })()""")
            await asyncio.sleep(0.5)
            png = await c.send("Page.captureScreenshot", format="png", clip={**rect, "scale": 1})
            (out / f"neo4j_{name}.png").write_bytes(base64.b64decode(png["data"]))
            print("saved", f"neo4j_{name}.png", f"{int(rect['width'] * 2)}x{int(rect['height'] * 2)}")


def main():
    if LIVE:
        GRASS["node.Company"]["caption"] = "{name}"  # live: 실제 기업명 표시
    with_chrome(run, out_dir())


if __name__ == "__main__":
    main()
