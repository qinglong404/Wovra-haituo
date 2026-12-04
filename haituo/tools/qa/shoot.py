"""冒烟测试 + 截图：python3 shoot.py <html> <输出目录> <场景...>"""
import asyncio
import pathlib
import sys

from playwright.async_api import async_playwright

html, outdir = pathlib.Path(sys.argv[1]).resolve(), pathlib.Path(sys.argv[2])
scenes = sys.argv[3:] or ["stage", "phone"]
outdir.mkdir(parents=True, exist_ok=True)


async def run():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        errors = []

        async def page_for(w, h, query=""):
            ctx = await browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
            page = await ctx.new_page()
            page.on("console", lambda m: errors.append(f"[{m.type}] {m.text}") if m.type in ("error", "warning") else None)
            page.on("pageerror", lambda e: errors.append(f"[pageerror] {e}"))
            await page.goto(html.as_uri() + query)
            await page.wait_for_timeout(600)
            return page

        if "stage" in scenes:
            page = await page_for(1920, 1080)
            await page.screenshot(path=str(outdir / "stage-0-home.png"))
            await page.click('[data-action="stage-jump"][data-step="reply"]')
            await page.wait_for_timeout(2600)
            await page.screenshot(path=str(outdir / "stage-1-banner.png"))
            await page.click(".notif-banner")
            await page.wait_for_timeout(900)
            await page.screenshot(path=str(outdir / "stage-2-reply.png"))
            await page.click('[data-action="ev"][data-ev="i0"]')
            await page.wait_for_timeout(1100)
            await page.screenshot(path=str(outdir / "stage-3-evidence.png"))
            await page.click('[data-action="start-schedule"]')
            await page.wait_for_timeout(6000)
            await page.screenshot(path=str(outdir / "stage-4-brief.png"))
            await page.click('[data-action="send-invite"]')
            await page.wait_for_timeout(3600)
            await page.click('.action-dock a[href="#/travel-plans"]')
            await page.wait_for_timeout(900)
            await page.screenshot(path=str(outdir / "stage-5-travel.png"))
            await page.click('[data-action="confirm-booking"]')
            await page.wait_for_timeout(6500)
            await page.screenshot(path=str(outdir / "stage-6-orch.png"))
            await page.evaluate("simulateReschedule()")
            await page.wait_for_timeout(1200)
            await page.click(".notif-banner")
            await page.wait_for_timeout(1000)
            await page.screenshot(path=str(outdir / "stage-7-resched.png"))
            await page.click('[data-action="confirm-replan"]')
            await page.wait_for_timeout(5600)
            await page.screenshot(path=str(outdir / "stage-8-replan.png"))
            await page.goto(html.as_uri() + "#/trip")
            await page.wait_for_timeout(900)
            await page.screenshot(path=str(outdir / "stage-9-trip.png"))
            for r in ["#/agent", "#/ledger", "#/oa/detail", "#/calendar", "#/messages/group", "#/finance/detail", "#/car", "#/meeting"]:
                await page.goto(html.as_uri() + r)
                await page.wait_for_timeout(500)
                await page.screenshot(path=str(outdir / ("stage-r-" + r.strip("#/").replace("/", "-") + ".png")))
            await page.context.close()

        if "phone" in scenes:
            page = await page_for(390, 844, "?view=phone")
            await page.wait_for_timeout(2600)
            await page.screenshot(path=str(outdir / "phone-0-home.png"))
            for r in ["#/reply", "#/agent", "#/ledger", "#/work"]:
                await page.goto(html.as_uri() + "?view=phone" + r)
                await page.wait_for_timeout(500)
                await page.screenshot(path=str(outdir / ("phone-" + r.strip("#/").replace("/", "-") + ".png")), full_page=False)
            await page.context.close()

        await browser.close()
        print("\n".join(errors) if errors else "no console errors")


asyncio.run(run())
