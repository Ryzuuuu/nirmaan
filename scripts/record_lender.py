"""Records the lender side of the demo with human looking mouse movement and typing.

Run only against a LOCAL server (it signs in with the local test key from .env):
    python scripts/record_lender.py part1 http://localhost:8094 out_dir
    python scripts/record_lender.py part2 http://localhost:8094 out_dir CASE_ID

part1 creates the loan and the borrower link (printed at the end). part2 reviews the decided visit.
The cursor is a plain system style arrow. Paths curve, speed varies, and typing has uneven gaps.
"""
from __future__ import annotations

import json
import math
import random
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

PART, BASE, OUT = sys.argv[1], sys.argv[2], Path(sys.argv[3])
CASE_ID = sys.argv[4] if len(sys.argv) > 4 else ""
KEY = "demo-lender-key"
OUT.mkdir(parents=True, exist_ok=True)
rng = random.Random(11)

CURSOR_JS = """
(() => {
  if (window.__cursor) return;
  window.__cursor = true;
  const svg = '<svg width="22" height="30" viewBox="0 0 22 30" xmlns="http://www.w3.org/2000/svg">' +
    '<path d="M1.5 1.5 L1.5 23 L6.6 18.2 L10.2 26.6 L13.6 25.2 L10.1 17 L17 17 Z" fill="#fff" stroke="#000" ' +
    'stroke-width="1.4" stroke-linejoin="round"/></svg>';
  let c = null, x = -40, y = -40;
  const place = () => {
    if (!c || !c.isConnected) {
      c = document.createElement('div');
      c.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;' +
        'filter:drop-shadow(0 1px 1px rgba(0,0,0,.35))';
      c.innerHTML = svg;
      document.documentElement.appendChild(c);
    }
    c.style.transform = `translate(${x - 1}px, ${y - 1}px)`;
  };
  document.addEventListener('mousemove', e => { x = e.clientX; y = e.clientY; place(); }, true);
  new MutationObserver(() => { if (c && !c.isConnected) place(); }).observe(document.documentElement, {childList: true});
})();
"""


class Human:
    def __init__(self, page: Page):
        self.page = page
        self.x, self.y = 760.0, 430.0

    def _path(self, tx: float, ty: float) -> None:
        sx, sy = self.x, self.y
        dist = math.hypot(tx - sx, ty - sy)
        if dist < 2:
            return
        # a gentle curve: one control point pushed sideways, more for longer moves
        nx, ny = -(ty - sy) / dist, (tx - sx) / dist
        bend = rng.uniform(-0.18, 0.18) * dist
        cx, cy = (sx + tx) / 2 + nx * bend, (sy + ty) / 2 + ny * bend
        steps = int(min(70, max(14, dist / rng.uniform(9, 15))))
        for i in range(1, steps + 1):
            t = i / steps
            e = t * t * (3 - 2 * t)  # slow start, quick middle, slow landing
            px = (1 - e) ** 2 * sx + 2 * (1 - e) * e * cx + e * e * tx
            py = (1 - e) ** 2 * sy + 2 * (1 - e) * e * cy + e * e * ty
            self.page.mouse.move(px + rng.uniform(-0.6, 0.6), py + rng.uniform(-0.6, 0.6))
            time.sleep(rng.uniform(0.006, 0.016))
        self.x, self.y = tx, ty

    def move_to(self, locator, settle: tuple[float, float] = (0.12, 0.35)) -> None:
        try:
            locator.scroll_into_view_if_needed(timeout=2500)
        except Exception:
            pass
        b = locator.bounding_box()
        # aim somewhere natural inside the element, not its exact centre
        tx = b["x"] + b["width"] * rng.uniform(0.3, 0.7)
        ty = b["y"] + b["height"] * rng.uniform(0.35, 0.65)
        if math.hypot(tx - self.x, ty - self.y) > 220 and rng.random() < 0.35:
            # overshoot a little, then correct, like a real hand
            ox, oy = tx + rng.uniform(-14, 14), ty + rng.uniform(6, 14)
            self._path(ox, oy)
            time.sleep(rng.uniform(0.05, 0.12))
        self._path(tx, ty)
        time.sleep(rng.uniform(*settle))

    def click(self, locator, after: float = 0.6) -> None:
        self.move_to(locator)
        self.page.mouse.down()
        time.sleep(rng.uniform(0.06, 0.12))
        self.page.mouse.up()
        time.sleep(after * rng.uniform(0.8, 1.25))

    def type(self, locator, text: str, typo: bool = False) -> None:
        self.click(locator, after=0.25)
        typo_at = rng.randint(3, max(4, len(text) - 3)) if typo and len(text) > 8 else -1
        for i, ch in enumerate(text):
            if i == typo_at:
                wrong = rng.choice("asdfghjkl")
                self.page.keyboard.type(wrong)
                time.sleep(rng.uniform(0.25, 0.45))
                self.page.keyboard.press("Backspace")
                time.sleep(rng.uniform(0.15, 0.3))
            self.page.keyboard.type(ch)
            gap = max(0.045, rng.gauss(0.13, 0.05))
            if ch in " ,./":
                gap += rng.uniform(0.05, 0.22)
            if rng.random() < 0.04:
                gap += rng.uniform(0.3, 0.7)  # a short think
            time.sleep(gap)
        time.sleep(rng.uniform(0.3, 0.6))

    def select(self, locator, value: str) -> None:
        self.click(locator, after=0.4)
        locator.select_option(value)
        time.sleep(rng.uniform(0.5, 0.8))

    def scroll(self, dy: int, pause: float = 0.9) -> None:
        done = 0
        while abs(done) < abs(dy):
            step = math.copysign(rng.uniform(60, 130), dy)
            self.page.mouse.wheel(0, step)
            done += step
            time.sleep(rng.uniform(0.02, 0.07))
        time.sleep(pause * rng.uniform(0.85, 1.2))

    def wander(self) -> None:
        """A small idle drift while reading."""
        self._path(self.x + rng.uniform(-60, 60), self.y + rng.uniform(-40, 40))
        time.sleep(rng.uniform(0.4, 0.9))


def sign_in(page: Page, h: Human) -> None:
    page.goto(f"{BASE}/dashboard")
    page.wait_for_selector("#key")
    time.sleep(1.5)
    h.type(page.locator("#key"), KEY)
    h.click(page.get_by_role("button", name="Sign in"), after=2.2)
    h.wander()


def part1(page: Page, h: Human) -> dict:
    sign_in(page, h)
    h.click(page.locator("#new-case"), after=1.0)
    f = page.locator("#f")
    h.type(f.locator("[name=borrower_name]"), "Neelabja Mukhopadhyay", typo=True)
    h.type(f.locator("[name=loan_ref]"), "HL-KOL-2701")
    h.type(f.locator("[name=address]"), "56/C Rakhal Ghosh Lane, Kolkata 700085", typo=True)
    h.type(f.locator("[name=plot_lat]"), "22.570261")
    h.type(f.locator("[name=plot_lng]"), "88.384424")
    h.type(f.locator("[name=sanctioned_amount]"), "1800000")
    h.select(f.locator("[name=language]"), "bn")
    h.move_to(f.get_by_role("button", name="Create loan"), settle=(0.5, 0.8))
    h.click(f.get_by_role("button", name="Create loan"), after=2.2)
    case_id = page.evaluate("location.hash.split('/')[2]")
    h.wander()
    h.scroll(420, pause=1.4)
    h.wander()
    h.scroll(-420, pause=0.9)
    h.click(page.locator("#new-visit"), after=1.0)
    f = page.locator("#f")
    h.select(f.locator("[name=required_stage]"), "S5")
    h.type(f.locator("[name=note]"), "Ceiling plastered, fans and lights in. Next instalment requested.")
    h.click(f.get_by_role("button", name="Create link"), after=1.8)
    link = page.locator(".linkbox input").first
    capture_url = link.input_value()
    h.move_to(link, settle=(1.2, 1.6))
    h.move_to(page.get_by_role("link", name="Send on WhatsApp"), settle=(0.8, 1.1))
    h.click(page.get_by_role("button", name="Done"), after=1.6)
    h.wander()
    return {"case_id": case_id, "capture_url": capture_url}


def part2(page: Page, h: Human) -> dict:
    sign_in(page, h)
    row = page.locator(f'tr.link[data-id="{CASE_ID}"]')
    h.click(row, after=2.2)
    page.wait_for_selector(".verdict", timeout=60_000)
    h.scroll(480, pause=1.8)
    h.move_to(page.locator(".verdict").first, settle=(1.4, 1.8))
    h.scroll(380, pause=1.2)
    h.move_to(page.locator(".evidence figure").first, settle=(1.5, 2.0))
    if page.locator(".evidence figure").count() > 1:
        h.move_to(page.locator(".evidence figure").nth(1), settle=(1.2, 1.6))
    h.move_to(page.locator(".checks").first, settle=(0.8, 1.2))
    h.scroll(360, pause=1.4)
    h.scroll(380, pause=1.2)
    form = page.locator("form.review").first
    h.type(form.locator("[name=reviewer]"), "Er. Arindam Roy")
    h.type(form.locator("[name=note]"), "Ceiling plastered, wiring and fans in. Stage confirmed.", typo=True)
    anchor = form.locator("[name=set_anchor]")
    if anchor.is_checked():
        h.move_to(anchor, settle=(0.7, 1.0))
    else:
        h.click(anchor)
    h.click(form.get_by_role("button", name="Release"), after=2.4)
    page.wait_for_selector("text=Reviewed by", timeout=120_000)
    page.mouse.wheel(0, -4000)
    time.sleep(1.8)
    h.move_to(page.locator(".card").nth(1), settle=(1.8, 2.2))
    h.scroll(700, pause=0.8)
    btn = page.get_by_role("button", name="Audit report").first
    h.move_to(btn, settle=(0.4, 0.6))
    page.mouse.down()
    time.sleep(0.08)
    page.mouse.up()
    vid = btn.get_attribute("data-report")
    url = page.evaluate("""async ([v, k]) => (await (await fetch(`/api/visits/${v}/report-link`, {method: 'POST',
        headers: {'X-Lender-Key': k}})).json()).url""", [vid, KEY])
    time.sleep(0.6)
    for p2 in page.context.pages[1:]:
        p2.close()
    page.goto(url if url.startswith("http") else BASE + url)
    time.sleep(2.2)
    h.scroll(560, pause=1.5)
    h.scroll(560, pause=1.5)
    page.go_back()
    page.wait_for_selector(".verdict", timeout=30_000)
    time.sleep(1.0)
    h.click(page.locator("[data-nav=ask]"), after=1.0)
    h.type(page.locator("#q"), "Which visits still need an engineer?")
    h.click(page.get_by_role("button", name="Ask"), after=0.5)
    page.wait_for_function("document.querySelectorAll('#msgs > *').length >= 2 && "
                           "!document.querySelector('#msgs').innerText.includes('Thinking')", timeout=90_000)
    time.sleep(3.5)
    h.click(page.locator("[data-nav=analytics]"), after=3.0)
    h.click(page.locator("[data-nav=home]"), after=2.5)
    return {}


def part3(page: Page, h: Human) -> dict:
    """Copilot and analytics only (used when part2's Copilot call is slow)."""
    sign_in(page, h)
    page.wait_for_selector("tr.link", timeout=60_000)
    time.sleep(1.0)
    h.click(page.locator("[data-nav=ask]"), after=1.0)
    h.type(page.locator("#q"), "Which visits still need an engineer?")
    h.click(page.get_by_role("button", name="Ask"), after=0.5)
    page.wait_for_function("document.querySelectorAll('#msgs > *').length >= 2 && "
                           "!document.querySelector('#msgs').innerText.includes('Thinking')", timeout=180_000)
    h.wander()
    time.sleep(4.0)
    h.click(page.locator("[data-nav=analytics]"), after=3.0)
    h.scroll(400, pause=2.0)
    h.scroll(-400, pause=1.0)
    return {}


def main() -> None:
    t0 = time.time()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, record_video_dir=str(OUT / "lender"),
                                  record_video_size={"width": 1440, "height": 900}, locale="en-IN")
        ctx.add_init_script(CURSOR_JS)
        page = ctx.new_page()
        h = Human(page)
        result = {}
        try:
            result = {"part1": part1, "part2": part2, "part3": part3}[PART](page, h)
        except Exception as ex:  # keep the footage recorded so far
            result = {"error": repr(ex)[:300]}
        finally:
            result["video"] = str(page.video.path()) if page.video else ""
            result["seconds"] = round(time.time() - t0, 1)
            ctx.close()
            browser.close()
    (OUT / "result.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
