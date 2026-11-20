"""Records the Nirmaan demo video: lender creates a loan, borrower submits a walkaround, lender reviews.

Run against a LOCAL server only (it signs in with the local test key from .env):
    python scripts/record_demo.py http://localhost:8092 out_dir path/to/walkaround.mp4

It writes raw Playwright videos plus timeline.json, which scripts/edit_demo.py turns into one MP4.
A visible cursor moves to every field and button, and text is typed slowly, so a viewer can follow along.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import Page, sync_playwright

BASE, OUT, VIDEO = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
# Optional live mode: a fake camera file (.y4m) and fake microphone file (.wav) drive the real Gemini Live guide
CAMERA = sys.argv[4] if len(sys.argv) > 4 else None
MIC = sys.argv[5] if len(sys.argv) > 5 else None
LIVE_SECONDS = 72
BORROWER_ONLY = bool(os.environ.get("NIRMAAN_REC_BORROWER_ONLY"))
KEY = "demo-lender-key"
DB = Path(r"D:\nirmaan-buildathon\data_demo\nirmaan.db")
TIU = {"latitude": 22.5758, "longitude": 88.4272}  # Techno India University, Salt Lake Sector V, Kolkata
OUT.mkdir(parents=True, exist_ok=True)
T0 = time.time()
timeline: dict[str, float] = {"t0_epoch": T0}


def mark(name: str) -> None:
    timeline[name] = round(time.time() - T0, 2)
    print(f"{timeline[name]:7.1f}s  {name}", flush=True)


CURSOR_JS = """
(() => {
  if (window.__cursor) return;
  window.__cursor = true;
  const touch = %s;
  const make = () => {
    const c = document.createElement('div');
    c.id = '__demo_cursor';
    c.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;transition:transform .05s linear;';
    c.innerHTML = touch
      ? '<div style="width:34px;height:34px;margin:-17px 0 0 -17px;border-radius:50%%;background:rgba(255,255,255,.55);border:2px solid rgba(14,26,43,.55);box-shadow:0 2px 8px rgba(0,0,0,.35)"></div>'
      : '<svg width="26" height="26" viewBox="0 0 24 24"><path d="M3 2l7.5 19 2.4-7.6L20.5 11z" fill="#111" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    document.documentElement.appendChild(c);
    return c;
  };
  let c = null;
  const pos = {x: -50, y: -50};
  const place = () => { if (!c || !c.isConnected) c = make(); c.style.transform = `translate(${pos.x}px, ${pos.y}px)`; };
  document.addEventListener('mousemove', e => { pos.x = e.clientX; pos.y = e.clientY; place(); }, true);
  document.addEventListener('mousedown', () => {
    place();
    const r = document.createElement('div');
    r.style.cssText = `position:fixed;left:${pos.x - 18}px;top:${pos.y - 18}px;width:36px;height:36px;border-radius:50%%;border:3px solid #d4541f;z-index:2147483646;pointer-events:none;opacity:.9;transition:all .45s ease-out`;
    document.documentElement.appendChild(r);
    requestAnimationFrame(() => { r.style.transform = 'scale(1.8)'; r.style.opacity = '0'; });
    setTimeout(() => r.remove(), 500);
  }, true);
  new MutationObserver(() => { if (c && !c.isConnected) place(); }).observe(document.documentElement, {childList: true});
})();
"""


class Actor:
    def __init__(self, page: Page):
        self.page = page
        self.x, self.y = 700, 450

    def move_to(self, locator, pause: float = 0.25) -> None:
        try:
            locator.scroll_into_view_if_needed(timeout=2500)
        except Exception:
            pass  # an animated button is never "stable", its box is still fine to aim at
        b = locator.bounding_box()
        tx, ty = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        dist = ((tx - self.x) ** 2 + (ty - self.y) ** 2) ** 0.5
        self.page.mouse.move(tx, ty, steps=max(12, int(dist / 14)))
        self.x, self.y = tx, ty
        time.sleep(pause)

    def click(self, locator, pause: float = 0.6) -> None:
        self.move_to(locator)
        self.page.mouse.down()
        time.sleep(0.08)
        self.page.mouse.up()
        time.sleep(pause)

    def type(self, locator, text: str, delay: int = 75) -> None:
        self.click(locator, pause=0.2)
        locator.press_sequentially(text, delay=delay)
        time.sleep(0.35)

    def select(self, locator, value: str) -> None:
        self.click(locator, pause=0.3)
        locator.select_option(value)
        time.sleep(0.5)

    def scroll(self, dy: int, steps: int = 12, pause: float = 0.9) -> None:
        for _ in range(steps):
            self.page.mouse.wheel(0, dy / steps)
            time.sleep(0.03)
        time.sleep(pause)


def seed_background_loans() -> None:
    """Two other loans so the portfolio does not look empty. Links only, so no model is called."""
    h = {"X-Lender-Key": KEY}
    with httpx.Client(base_url=BASE, timeout=30, headers=h) as c:
        if any(x["loan_ref"] == "HL-KOL-2604" for x in c.get("/api/cases").json()):
            return
        for body, stage in (
            ({"borrower_name": "Sunita Devi", "loan_ref": "HL-KOL-2604", "address": "Ward 9, Barasat",
              "language": "bn", "sanctioned_amount": 1800000}, "S2"),
            ({"borrower_name": "Asha Kumari", "loan_ref": "HL-KOL-2607", "address": "Sector 4, Salt Lake",
              "language": "hi", "sanctioned_amount": 3100000}, "S1"),
        ):
            case = c.post("/api/cases", json=body).json()
            c.post(f"/api/cases/{case['id']}/visits", json={"required_stage": stage, "instalment": 1})


def set_code_for_footage(capture_url: str, code: str = "417") -> None:
    """The pre recorded walkaround shows this code on paper, so the demo visit asks for the same code."""
    token = capture_url.rsplit("/", 1)[1]
    with sqlite3.connect(DB) as con:
        n = con.execute("UPDATE visits SET data = json_set(data, '$.challenge_code', ?) WHERE token = ?",
                        (code, token)).rowcount
    assert n == 1, "visit not found for the capture link"


def api_visit() -> str:
    """Borrower only takes: the same loan as the lender scenes, created through the API."""
    with httpx.Client(base_url=BASE, timeout=30, headers={"X-Lender-Key": KEY}) as c:
        case = c.post("/api/cases", json={
            "borrower_name": "Rina Das", "loan_ref": "HL-KOL-2611", "borrower_phone": "9830012345",
            "address": "Techno India University, EM 4, Sector V, Salt Lake, Kolkata", "plot_lat": 22.5758,
            "plot_lng": 88.4272, "sanctioned_amount": 2500000, "language": "hi"}).raise_for_status().json()
        visit = c.post(f"/api/cases/{case['id']}/visits", json={"required_stage": "S6", "instalment": 1,
                       "note": "Final instalment, finished building"}).raise_for_status().json()
    return visit["capture_url"]


def main() -> None:
    seed_background_loans()
    with sync_playwright() as p:
        args = []
        if CAMERA:
            args = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                    f"--use-file-for-fake-video-capture={CAMERA}", "--autoplay-policy=no-user-gesture-required"]
            if MIC:
                args.append(f"--use-file-for-fake-audio-capture={MIC}")
        browser = p.chromium.launch(headless=True, args=args)
        if BORROWER_ONLY:
            capture_url = api_visit()
            set_code_for_footage(capture_url)
        else:
            lender_ctx = browser.new_context(
                viewport={"width": 1440, "height": 900}, record_video_dir=str(OUT / "lender"),
                record_video_size={"width": 1440, "height": 900}, locale="en-IN",
            )
            lender_ctx.add_init_script(CURSOR_JS % "false")
            lp = lender_ctx.new_page()
            mark("lender_start")
            L = Actor(lp)
            lp.goto(f"{BASE}/dashboard")
            lp.wait_for_selector("#key")
            time.sleep(1.2)
            L.type(lp.locator("#key"), KEY, delay=60)
            L.click(lp.get_by_role("button", name="Sign in"), pause=1.8)

            # New loan for a site at Techno India University
            L.click(lp.locator("#new-case"), pause=0.9)
            f = lp.locator("#f")
            L.type(f.locator("[name=borrower_name]"), "Rina Das")
            L.type(f.locator("[name=loan_ref]"), "HL-KOL-2611")
            L.type(f.locator("[name=borrower_phone]"), "9830012345", delay=60)
            L.type(f.locator("[name=address]"), "Techno India University, EM 4, Sector V, Salt Lake, Kolkata", delay=45)
            L.type(f.locator("[name=plot_lat]"), "22.5758", delay=90)
            L.type(f.locator("[name=plot_lng]"), "88.4272", delay=90)
            L.type(f.locator("[name=sanctioned_amount]"), "2500000", delay=90)
            L.select(f.locator("[name=language]"), "hi")
            L.click(f.get_by_role("button", name="Create loan"), pause=2.0)

            # Request the site visit for the finished stage
            L.scroll(500, pause=0.8)
            L.scroll(-500, pause=0.6)
            L.click(lp.locator("#new-visit"), pause=0.9)
            f = lp.locator("#f")
            L.select(f.locator("[name=required_stage]"), "S6")
            L.type(f.locator("[name=note]"), "Final instalment, finished building", delay=55)
            L.click(f.get_by_role("button", name="Create link"), pause=1.6)
            capture_url = lp.locator(".linkbox input").first.input_value()
            L.move_to(lp.locator(".linkbox input").first, pause=1.2)
            set_code_for_footage(capture_url)
            L.click(lp.get_by_role("button", name="Done"), pause=1.0)
            mark("lender_link_ready")

        # Borrower on a phone
        phone_ctx = browser.new_context(
            viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True,
            record_video_dir=str(OUT / "borrower"), record_video_size={"width": 390, "height": 844},
            geolocation=TIU, permissions=["geolocation", "camera", "microphone"], locale="hi-IN",
        )
        phone_ctx.add_init_script(CURSOR_JS % "true")
        bp = phone_ctx.new_page()
        mark("borrower_start")
        B = Actor(bp)
        B.x, B.y = 195, 600
        bp.goto(capture_url)
        bp.wait_for_selector("#s-welcome:not([hidden])")
        time.sleep(2.5)
        B.click(bp.locator("#consent"), pause=0.9)
        if CAMERA:
            B.click(bp.locator("#btn-start"), pause=0.5)
            bp.wait_for_selector("#s-live:not([hidden])", timeout=30_000)
            mark("borrower_live")
            start = time.time()
            B.move_to(bp.locator("#code-chip"), pause=0.5)
            while time.time() - start < LIVE_SECONDS:
                if bp.locator("#btn-finish.pulse").count():
                    break
                time.sleep(1)
            ticks = bp.locator("#views li.ok").count()
            print("views ticked by the guide:", ticks, flush=True)
            bp.wait_for_function("!document.getElementById('btn-finish').disabled", timeout=60_000)
            B.click(bp.locator("#btn-finish"), pause=0.2)
        else:
            B.click(bp.locator("#btn-file"), pause=1.5)
            bp.wait_for_selector("#s-manual:not([hidden])")
            time.sleep(2.5)
            B.move_to(bp.locator("#manual-code"), pause=1.5)
            with bp.expect_file_chooser() as fc:
                B.click(bp.locator("#btn-pick"), pause=0.2)
            fc.value.set_files(str(VIDEO))
        mark("borrower_uploading")
        bp.wait_for_selector("#s-done:not([hidden])", timeout=180_000)
        mark("borrower_waiting")
        bp.wait_for_function(
            "document.getElementById('done-icon').textContent === '✓'", timeout=300_000, polling=1000
        )
        mark("borrower_result")
        time.sleep(4)
        mark("borrower_end")
        phone_ctx.close()
        if BORROWER_ONLY:
            browser.close()
            (OUT / "timeline.json").write_text(json.dumps(timeline, indent=2))
            print("borrower video in", OUT)
            return

        # Lender reviews the decision
        mark("lender_review_start")
        lp.reload()
        lp.wait_for_selector(".verdict", timeout=60_000)
        time.sleep(2.0)
        L.scroll(520, pause=1.6)
        L.move_to(lp.locator(".verdict").first, pause=1.4)
        L.scroll(420, pause=1.6)
        L.move_to(lp.locator(".evidence figure").first, pause=1.6)
        L.scroll(380, pause=1.4)
        L.move_to(lp.locator(".checks").first, pause=1.0)
        L.scroll(420, pause=1.4)
        form = lp.locator("form.review").first
        L.type(form.locator("[name=reviewer]"), "Er. Arindam Roy", delay=65)
        L.type(form.locator("[name=note]"), "Finished building verified on the video", delay=45)
        anchor = form.locator("[name=set_anchor]")
        if not anchor.is_checked():
            L.click(anchor)
        else:
            L.move_to(anchor, pause=0.8)
        L.click(form.get_by_role("button", name="Release"), pause=2.2)
        lp.wait_for_selector("text=Reviewed by", timeout=30_000)
        lp.mouse.wheel(0, -3000)
        time.sleep(1.8)
        L.move_to(lp.locator(".card").nth(1), pause=1.8)  # ledger after release
        mark("lender_released")

        # Audit report, opened in this tab so the recording keeps one view
        L.scroll(700, pause=0.8)
        with lender_ctx.expect_page() as pop:
            L.click(lp.get_by_role("button", name="Audit report").first, pause=0.3)
        report_url = pop.value.url
        pop.value.close()
        lp.goto(report_url)
        time.sleep(2.2)
        L.scroll(600, pause=1.4)
        L.scroll(600, pause=1.4)
        lp.go_back()
        lp.wait_for_selector(".verdict", timeout=30_000)
        mark("lender_report_done")

        # Copilot and analytics
        L.click(lp.locator("[data-nav=copilot]"), pause=1.0)
        L.type(lp.locator("#q"), "Which loans need my attention today?", delay=55)
        L.click(lp.get_by_role("button", name="Ask"), pause=0.5)
        lp.wait_for_function("document.querySelectorAll('#msgs > *').length >= 2 && "
                             "!document.querySelector('#msgs').innerText.includes('Thinking')", timeout=90_000)
        time.sleep(3.5)
        L.click(lp.locator("[data-nav=analytics]"), pause=3.0)
        L.click(lp.locator("[data-nav=home]"), pause=2.5)
        mark("lender_end")
        lender_ctx.close()
        browser.close()

    (OUT / "timeline.json").write_text(json.dumps(timeline, indent=2))
    print("videos in", OUT)


if __name__ == "__main__":
    main()
