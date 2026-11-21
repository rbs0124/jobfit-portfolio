"""논문 그림 3~6 / 포스터용 화면 캡처 (2배 해상도 PNG, 국내 기업명·공고 제목 가림).

준비: 백엔드(8001)·프론트(5173) 실행, 저장소 루트에 .env.capture.local (CAPTURE_EMAIL, CAPTURE_PASSWORD).
실행: .venv/Scripts/python.exe scripts/capture_screens.py [출력 폴더] [--live]   (기본: board_build/captures)
      --live 는 가림 없이 실제 화면 그대로 board_build/captures/live/ 에 저장 (논문·포스터용 아님)

Chrome을 headless + 원격 디버깅으로 띄우고 CDP로 조작한다(추가 패키지 없음, websockets는 uvicorn[standard]에 포함).
가림: API 응답(JSON.parse)의 company/title 값을 "기업 A", "채용 공고 1"로 바꾸고, 기업 목록의 이름도 같은 표로 화면에서 바꾼다.
요청에 쓰는 값(job_id, 기업 목록 name)은 바꾸지 않으므로 기능은 그대로 동작한다.
"""

import asyncio
import base64
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parents[1]
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
FRONT, API, PORT = "http://localhost:5173", "http://127.0.0.1:8001", 9333
W, H, DPR = 1440, 900, 2
# --live: 가림 없이 실제 화면 그대로 (board_build/captures/live/). 국내 공고 제목·기업명이 보이므로 논문·포스터에는 쓰지 않는다
LIVE = "--live" in sys.argv

MASK_JS = r"""
(() => {
  const map = new Map(); let nc = 0, nt = 0;
  const label = (v, kind) => {
    if (!map.has(v)) map.set(v, kind === 'c' ? '기업 ' + String.fromCharCode(65 + (nc++ % 26)) + (nc > 26 ? nc : '') : '채용 공고 ' + (++nt));
    return map.get(v);
  };
  const walk = (o, d) => {
    if (!o || typeof o !== 'object' || d > 8) return;
    if (Array.isArray(o)) { o.forEach((x) => walk(x, d + 1)); return; }
    for (const k of Object.keys(o)) {
      const v = o[k];
      if (typeof v === 'string' && v) {
        if (k === 'company') o[k] = label(v, 'c');
        else if (k === 'title' || k === 'job_title') o[k] = label(v, 't');
        else if (k === 'label' && o.type === 'job') o[k] = label(v, 't');  // 추천 근거 그래프의 공고 노드(캔버스)
        else if (k === 'name' && 'job_count' in o) label(v, 'c');  // 기업 목록: 요청에 쓰므로 값은 두고 화면만 바꿈
      } else walk(v, d + 1);
    }
  };
  const parse = JSON.parse;
  JSON.parse = function (t, r) { const v = parse.call(this, t, r); try { walk(v, 0); } catch (e) {} return v; };
  const fix = (root) => {
    const it = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = it.nextNode(); n; n = it.nextNode()) {
      const t = n.nodeValue.trim();
      if (map.has(t)) n.nodeValue = n.nodeValue.replace(t, map.get(t));
    }
  };
  new MutationObserver(() => document.body && fix(document.body))
    .observe(document, { childList: true, subtree: true, characterData: true });
})();
"""


class CDP:
    def __init__(self, ws):
        self.ws, self.i = ws, 0

    async def send(self, method, **params):
        self.i += 1
        my = self.i
        await self.ws.send(json.dumps({"id": my, "method": method, "params": params}))
        while True:
            msg = json.loads(await self.ws.recv())
            if msg.get("id") == my:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    async def js(self, expr):
        r = await self.send("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        return r.get("result", {}).get("value")

    async def wait(self, expr, timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            if await self.js(f"!!({expr})"):
                return
            await asyncio.sleep(0.3)
        raise TimeoutError(expr)

    async def goto(self, path, ready="document.querySelector('main')"):
        await self.send("Page.navigate", url=FRONT + path)
        await self.wait(f"document.readyState === 'complete' && {ready}")
        await asyncio.sleep(1)

    async def click_text(self, text, sel="button"):
        ok = await self.js(f"""(() => {{ const e = [...document.querySelectorAll({json.dumps(sel)})]
            .find((x) => x.textContent.trim() === {json.dumps(text)}); if (e) e.click(); return !!e; }})()""")
        if not ok:
            raise RuntimeError(f"버튼 없음: {text}")

    async def shot(self, out, name, selector="main", full=True):
        """selector 요소를 잘라 저장 (쉼표로 여러 개면 모두 감싸는 영역). full=True면 main 스크롤 높이만큼 뷰포트를 늘려 한 장에 담는다."""
        height = H
        if full:
            height = max(H, int(await self.js("document.querySelector('main').scrollHeight")) + 80)
        await self.send("Emulation.setDeviceMetricsOverride", width=W, height=height, deviceScaleFactor=DPR, mobile=False)
        await asyncio.sleep(1.2)
        rect = await self.js(f"""(() => {{ const rs = [...document.querySelectorAll({json.dumps(selector)})].map((e) => e.getBoundingClientRect());
            const x = Math.min(...rs.map((r) => r.left)), y = Math.min(...rs.map((r) => r.top));
            return {{x, y, width: Math.max(...rs.map((r) => r.right)) - x, height: Math.max(...rs.map((r) => r.bottom)) - y}}; }})()""")
        data = await self.send("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                               clip={**rect, "scale": 1})
        path = out / f"{name}.png"
        path.write_bytes(base64.b64decode(data["data"]))
        await self.send("Emulation.setDeviceMetricsOverride", width=W, height=H, deviceScaleFactor=DPR, mobile=False)
        print("saved", path.name, f"{int(rect['width'] * DPR)}x{int(rect['height'] * DPR)}")


def login_token():
    env = dict(l.strip().split("=", 1) for l in (ROOT / ".env.capture.local").read_text(encoding="utf-8").splitlines()
               if "=" in l and not l.startswith("#"))
    body = json.dumps({"email": env["CAPTURE_EMAIL"], "password": env["CAPTURE_PASSWORD"]}).encode()
    req = urllib.request.Request(API + "/auth/login", data=body, headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req))["access_token"]


async def connect():
    ws_url = next(t["webSocketDebuggerUrl"] for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json"))
                  if t["type"] == "page")
    return websockets.connect(ws_url, max_size=None)


def with_chrome(run_fn, out):
    """headless Chrome(빈 프로필)을 띄워 run_fn(out)을 실행하고 닫는다."""
    with tempfile.TemporaryDirectory() as profile:
        chrome = subprocess.Popen([CHROME, "--headless=new", f"--remote-debugging-port={PORT}",
                                   f"--user-data-dir={profile}", f"--window-size={W},{H}", "about:blank"])
        try:
            for _ in range(50):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version")
                    break
                except OSError:
                    time.sleep(0.2)
            asyncio.run(run_fn(out))
        finally:
            chrome.terminate()
            chrome.wait(timeout=10)


async def run(out):
    async with await connect() as ws:
        c = CDP(ws)
        await c.send("Page.enable")
        await c.send("Emulation.setDeviceMetricsOverride", width=W, height=H, deviceScaleFactor=DPR, mobile=False)
        if not LIVE:
            await c.send("Page.addScriptToEvaluateOnNewDocument", source=MASK_JS)
        await c.goto("/login", ready="true")
        await c.js(f"localStorage.setItem('token', {json.dumps(login_token())})")

        # 그림 3: 공고 매칭 + 부족 기술
        await c.goto("/match")
        await c.click_text("공고 찾기")
        await c.wait("document.body.innerText.includes('그래프 크게 보기')")
        await asyncio.sleep(1.5)
        await c.shot(out, "fig3a_match_reason")
        await c.click_text("부족 스킬 (Gap)")
        await asyncio.sleep(1)
        await c.shot(out, "fig3b_match_gap")

        # 그림 4: 추천 근거 그래프
        await c.click_text("추천 근거")
        await asyncio.sleep(0.5)
        await c.click_text("그래프 크게 보기", "button,a")
        await c.wait("document.querySelector('[role=dialog] canvas')")
        await asyncio.sleep(4)  # 물리 배치가 멈출 때까지
        await c.shot(out, "fig4_graph_modal", "[role=dialog]", full=False)

        # 그림 5: 커리어 멘토 (a)(b)(c) + 전체
        await c.goto("/mentor")
        await c.click_text("분석 시작")
        await c.wait("document.body.innerText.includes('왜 이 순서인가')", timeout=90)  # 로드맵 설명까지 (2026-11-21 단계 번호 없앰)
        await asyncio.sleep(1.5)
        for sec, name in [("peer", "fig5a_mentor_market"), ("trend", "fig5b_mentor_trend"), ("road", "fig5c_mentor_roadmap")]:
            await c.shot(out, name, f"#{sec}")
        await c.shot(out, "fig5_mentor_full")

        # 그림 6: 희망 기업 분석 (유모스원 — 부족 기술이 Kubernetes·Kafka·Java 등 백엔드 성격. 2026-11-12 묶음 이름 제외로 5번째→4번째)
        await c.goto("/company")
        await c.click_text("검색")
        await c.wait("document.body.innerText.includes('검색 결과')")
        await asyncio.sleep(1)
        await c.js("[...document.querySelectorAll('main button')].filter((b) => b.innerText.includes('공고 '))[3].click()")
        # 2026-11-21: 기업을 고르면 공고 목록 → 첫 공고(희망 직군 공고가 앞) 기준으로 분석
        await c.wait("document.querySelector('[aria-label=\"공고 선택\"] button')")
        await c.js("document.querySelector('[aria-label=\"공고 선택\"] button').click()")
        await c.wait("document.body.innerText.includes('스킬 커버리지')")
        await c.wait("!document.body.innerText.includes('생성 중')", timeout=90)  # 기업 맞춤 로드맵 완료까지
        await asyncio.sleep(1.5)
        # 2026-11-21: 주요 부분만 — 공고 고르기 + 분석 결과 (검색·기업 목록, 로드맵(그림 5(c)와 같은 화면)은 뺌)
        await c.shot(out, "fig6_company",
                     '[aria-label="공고 선택"], [aria-label="스킬 커버리지"], [aria-label="더 배우면 좋은 스킬"]')


def out_dir() -> Path:
    """출력 폴더: 인자로 준 폴더, 없으면 board_build/captures (--live 면 그 아래 live/)."""
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = Path(args[0]) if args else ROOT / "board_build" / "captures" / ("live" if LIVE else "")
    out.mkdir(parents=True, exist_ok=True)
    return out


def main():
    with_chrome(run, out_dir())


if __name__ == "__main__":
    main()
