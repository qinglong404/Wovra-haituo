"""跳步兜底检查：中途点「跨系统协同」再点「改期自愈」"""
import asyncio, pathlib, sys
from playwright.async_api import async_playwright

html = pathlib.Path(sys.argv[1]).resolve()
out = pathlib.Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)

async def run():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 1920, "height": 1080})
        page = await ctx.new_page()
        errs = []
        page.on("console", lambda m: errs.append(f"[{m.type}] {m.text}") if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: errs.append(f"[pageerror] {e}"))
        await page.goto(html.as_uri())
        await page.wait_for_timeout(600)
        await page.click('[data-action="stage-jump"][data-step="reply"]')
        await page.wait_for_timeout(2600)
        await page.click(".notif-banner")
        await page.wait_for_timeout(800)
        await page.click('[data-action="stage-jump"][data-step="replan"]')
        await page.wait_for_timeout(700)
        toast = await page.evaluate("(document.querySelector('.toast')||{}).textContent||''")
        print("toast when not done:", toast.strip())
        await page.click('[data-action="stage-jump"][data-step="sync"]')
        await page.wait_for_timeout(900)
        await page.click('[data-action="stage-jump"][data-step="replan"]')
        await page.wait_for_timeout(1400)
        await page.screenshot(path=str(out / "jump-1.png"))
        await page.click(".notif-banner")
        await page.wait_for_timeout(1200)
        await page.screenshot(path=str(out / "jump-2.png"))
        await page.click('[data-action="confirm-replan"]')
        await page.wait_for_timeout(6000)
        await page.screenshot(path=str(out / "jump-3.png"))
        st = await page.evaluate("({flow: state.flow, resched: state.resched.stage, applied: state.resched.applied, decisions: state.metrics.decisions, human: state.metrics.humanMin, manual: state.metrics.manualMin})")
        print("state:", st)
        print("errors:", errs or "none")
        await b.close()

asyncio.run(run())
