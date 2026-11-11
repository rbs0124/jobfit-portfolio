"""개인 시연 녹화용 자동 조작 (가림 없음). 화면에 보이는 Chrome 창을 최대화해 전 기능을 천천히 보여 준다.

준비: Docker(Neo4j·Postgres), 백엔드(8001), 프론트(5173) 실행. 녹화는 OBS로 따로 한다.
실행: .venv/Scripts/python.exe scripts/demo_walkthrough.py [시작 전 대기 초, 기본 8]
순서: 회원가입 → 로그인 → 공고 매칭(추천 근거·그래프·부족 스킬·더 보기·직군 필터·프리셋) → 커리어 멘토
      → 기업 분석(목록·검색·맞춤 로드맵) → 마이페이지(직군·스킬 저장) → 로그아웃
시연 계정(demo_시각@example.com)이 새로 생긴다. 끝나면 출력되는 이메일로 지우면 된다.
"""

import asyncio
import json
import random
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websockets

sys.path.insert(0, str(Path(__file__).resolve().parent))
from capture_screens import CDP, CHROME, FRONT  # noqa: E402  (브라우저 제어 재사용)

PORT = 9334   # 그림 캡처(9333)와 따로
START_DELAY = float(sys.argv[1]) if len(sys.argv) > 1 else 8

# 클릭 위치를 보여 주는 파란 원 (OS 마우스는 움직이지 않으므로)
CURSOR_JS = r"""
(() => {
  const init = () => {
    if (document.getElementById('__cur') || !document.body) return;
    const c = document.createElement('div'); c.id = '__cur';
    c.style.cssText = 'position:fixed;left:50%;top:40%;width:26px;height:26px;margin:-13px 0 0 -13px;border-radius:50%;' +
      'background:rgba(43,89,217,.28);border:2px solid #2b59d9;z-index:2147483647;pointer-events:none;' +
      'transition:left .8s ease,top .8s ease,transform .18s ease';
    document.body.appendChild(c);
  };
  window.__moveTo = (el) => { init(); const r = el.getBoundingClientRect(), c = document.getElementById('__cur');
    c.style.left = (r.left + Math.min(r.width / 2, 120)) + 'px'; c.style.top = (r.top + r.height / 2) + 'px'; };
  window.__pulse = () => { const c = document.getElementById('__cur'); c.style.transform = 'scale(.55)';
    setTimeout(() => (c.style.transform = 'scale(1)'), 180); };
  document.addEventListener('DOMContentLoaded', init); if (document.body) init();
})();
"""

# 선택자 + (선택) 정확한 글자로 요소 하나를 찾아 window.__el 에 둔다
FIND = """((sel, text, idx, has) => {{ const all = [...document.querySelectorAll(sel)].filter((x) => {{
  const t = x.textContent.trim(); return text === null || (has ? t.includes(text) : t === text || t.startsWith(text)); }});
  window.__el = all[idx]; return !!window.__el; }})({sel}, {text}, {idx}, {has})"""


class Demo(CDP):
    async def find(self, sel, text=None, idx=0, timeout=30, has=False):
        expr = FIND.format(sel=json.dumps(sel), text=json.dumps(text), idx=idx, has=json.dumps(has))
        await self.wait(expr, timeout)

    async def show(self, sel, text=None, idx=0, pause=2.5, block="center", has=False):
        """요소가 화면 가운데 오도록 천천히 스크롤."""
        await self.find(sel, text, idx, has=has)
        await self.js(f"window.__el.scrollIntoView({{behavior: 'smooth', block: '{block}'}})")
        await asyncio.sleep(pause)

    async def click(self, sel, text=None, idx=0, pause=2.0, has=False):
        await self.show(sel, text, idx, pause=0.9, has=has)
        await self.js("window.__moveTo(window.__el)")
        await asyncio.sleep(1.0)
        await self.js("window.__pulse(); window.__el.click()")
        await asyncio.sleep(pause)

    async def type(self, sel, text, enter=False, pause=1.2):
        await self.click(sel, pause=0.5)
        await self.js("window.__el.focus()")
        for ch in text:
            await self.send("Input.insertText", text=ch)
            await asyncio.sleep(0.09)
        if enter:
            await self.key("Enter")
        await asyncio.sleep(pause)

    async def key(self, name):
        code = {"Enter": 13, "Escape": 27}[name]
        for t in ("keyDown", "keyUp"):
            await self.send("Input.dispatchKeyEvent", type=t, key=name, code=name, windowsVirtualKeyCode=code)
        await asyncio.sleep(0.4)

    async def select(self, sel, value, pause=2.0):
        await self.show(sel, pause=0.8)
        await self.js("window.__moveTo(window.__el)")
        await asyncio.sleep(1.0)
        await self.js(f"""(() => {{ const s = window.__el; window.__pulse();
            Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(s, {json.dumps(value)});
            s.dispatchEvent(new Event('change', {{bubbles: true}})); }})()""")
        await asyncio.sleep(pause)

    async def has(self, text):
        return await self.js(f"document.body.innerText.includes({json.dumps(text)})")

    async def scroll(self, dy, pause=4.0):
        """본문(main)이 스크롤 영역이다 (창 전체가 아님)."""
        await self.js(f"document.querySelector('main').scrollBy({{top: {dy}, behavior: 'smooth'}})")
        await asyncio.sleep(pause)

    async def wait_text(self, text, timeout=90):
        await self.wait(f"document.body.innerText.includes({json.dumps(text)})", timeout)


async def run(email, password):
    ws_url = next(t["webSocketDebuggerUrl"] for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json"))
                  if t["type"] == "page")
    async with websockets.connect(ws_url, max_size=None) as ws:
        d = Demo(ws)
        await d.send("Page.enable")
        await d.send("Page.addScriptToEvaluateOnNewDocument", source=CURSOR_JS)
        await d.send("Page.navigate", url=FRONT + "/login")
        await d.wait("document.readyState === 'complete' && document.querySelector('#email')")
        print(f"{START_DELAY:.0f}초 뒤 시작", flush=True)
        await asyncio.sleep(START_DELAY)

        # 1. 회원가입 → 로그인
        await d.click("a", "회원가입", pause=2.5)
        await d.type("#reg-name", "시연 사용자")
        await d.type("#reg-email", email)
        await d.type("#reg-password", password)
        await d.select("#reg-category", "Backend")
        for s in ["파이썬", "Django", "PostgreSQL", "Docker", "AWS"]:   # '파이썬'은 저장 시 Python 으로 정규화
            await d.type("#reg-skills", s, enter=True, pause=0.6)
        await asyncio.sleep(1.5)
        await d.click("button[type=submit]", "회원가입", pause=3)
        await d.wait("document.querySelector('#email')")
        await d.type("#email", email)
        await d.type("#password", password)
        await d.click("button[type=submit]", "로그인", pause=3.5)

        # 2. 공고 매칭
        await d.wait("document.querySelector('#match-skills')")
        await asyncio.sleep(2.5)                                  # 프로필 스킬(파이썬→Python)이 채워진 것 보여 주기
        await d.click("button", "공고 찾기", pause=4)
        await d.wait_text("그래프 크게 보기", 60)
        await d.show("section[aria-label='추천 공고 목록']", block="start", pause=4)
        await d.show("aside[aria-label='선택한 공고 상세']", block="start", pause=4)
        await d.show("aside dl", pause=5)                         # 추천 점수·기술 유사도·직무 적합도
        await d.click("button", "그래프 크게 보기", pause=7)        # 추천 근거 그래프
        await d.key("Escape")
        await asyncio.sleep(2)
        await d.click("[role=tab]", "부족 스킬 (Gap)", pause=5)
        await d.click("section[aria-label='추천 공고 목록'] button", idx=1, pause=4)   # 다른 공고 선택
        await d.click("[role=tab]", "추천 근거", pause=4)
        await d.click("button", "5개 더 보기", pause=4)
        await d.select("#match-category", "DevOps", pause=1.5)    # 직군 필터
        await d.click("button", "공고 찾기", pause=5)
        await d.show("section[aria-label='추천 공고 목록']", block="start", pause=4)
        await d.select("#match-category", "Backend", pause=1.5)
        await d.click("button", "현재 세트 저장", pause=1.5)       # 스킬 프리셋
        await d.type("#preset-name", "백엔드 지원용", pause=1)
        await d.click("button", "저장", pause=3)

        # 3. 커리어 멘토
        await d.click("a[href='/mentor']", pause=3)
        await d.click("button", "분석 시작", pause=2)
        await d.wait_text("STEP 1", 120)
        for sec in ["sum", "peer", "market", "cmp", "trend", "road", "act"]:
            await d.show(f"#{sec}", block="start", pause=5)
        await d.show("#road", block="start", pause=3)
        await d.scroll(600, pause=5)                               # 로드맵 STEP 카드

        # 4. 기업 분석
        await d.click("a[href='/company']", pause=3)
        await d.click("button[type=submit]", "검색", pause=4)       # 빈 검색 → 공고 많은 순 목록
        await d.click("main button", "공고 ", idx=3, pause=3, has=True)   # 목록 4번째 기업
        await d.wait_text("스킬 커버리지")
        await d.show("section[aria-label='스킬 커버리지']", pause=5)
        await d.wait("!document.body.innerText.includes('생성 중')", 90)
        await d.show("section[aria-label='맞춤 로드맵']", block="start", pause=6)
        await d.scroll(500, pause=5)
        await d.type("input[type=search]", "컬리", pause=1)            # 기업명 검색
        await d.click("button[type=submit]", "검색", pause=3)
        await d.click("main button", "컬리", pause=4)
        await d.wait_text("스킬 커버리지")
        await asyncio.sleep(3)

        # 5. 마이페이지
        await d.click("a[href='/me']", pause=3)
        await d.click("button", "DevOps", pause=2)
        await d.type("#me-skills", "k8s", enter=True, pause=1.5)    # 저장하면 Kubernetes 로 정규화
        await d.click("button[type=submit]", "프로필 저장", pause=4)
        await d.show("#me-skills", pause=4)

        # 6. 로그아웃
        await d.click("button", "로그아웃", pause=4)
        print("시연 끝", flush=True)


def main():
    email = f"demo_{time.strftime('%m%d%H%M%S')}@example.com"
    password = f"Demo!{random.randint(100000, 999999)}"
    with tempfile.TemporaryDirectory() as profile:
        chrome = subprocess.Popen([CHROME, f"--remote-debugging-port={PORT}", f"--user-data-dir={profile}",
                                   "--start-maximized", "--no-first-run", "--no-default-browser-check",
                                   "--disable-features=Translate", f"--app={FRONT}/login"])
        try:
            for _ in range(50):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version")
                    break
                except OSError:
                    time.sleep(0.2)
            asyncio.run(run(email, password))
            time.sleep(3)
        finally:
            chrome.terminate()
            chrome.wait(timeout=10)
            print("시연 계정:", email)


if __name__ == "__main__":
    main()
