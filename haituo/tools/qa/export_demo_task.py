"""跑完一遍自动演示，把应用里的 Wovra 任务导出成 tasks/<id>/task.json 与 report.md。

用法：python export_demo_task.py <海拓AI2.0.html> <输出 tasks 根目录>
"""
import asyncio, json, pathlib, sys, time
from playwright.async_api import async_playwright

html = pathlib.Path(sys.argv[1]).resolve()
root = pathlib.Path(sys.argv[2])

async def run():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        page = await b.new_page(viewport={"width": 1920, "height": 1080})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(html.as_uri())
        await page.wait_for_timeout(800)
        await page.evaluate("Autoplay.start()")
        t0 = time.time()
        while await page.evaluate("Autoplay.running"):
            await page.wait_for_timeout(500)
            if time.time() - t0 > 300:
                raise SystemExit("autoplay timeout")
        data = await page.evaluate("({id: state.task.id, json: Wovra.toTaskJSON(state.task), report: Wovra.renderReport(state.task)})")
        d = root / data["id"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "task.json").write_text(data["json"], encoding="utf-8")
        (d / "report.md").write_text(data["report"], encoding="utf-8")
        print("exported", d, "errors:", errors or "none")
        await b.close()

asyncio.run(run())
