"""跑一遍自动演示：每 8 秒截一张图，记录字幕和路由，检查是否卡住或报错。"""
import asyncio, pathlib, sys, time
from playwright.async_api import async_playwright

html, outdir = pathlib.Path(sys.argv[1]).resolve(), pathlib.Path(sys.argv[2])
outdir.mkdir(parents=True, exist_ok=True)

async def run():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 1920, "height": 1080})
        page = await ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.on("console", lambda m: errs.append(m.text) if m.type in ("error", "warning") else None)
        await page.goto(html.as_uri())
        await page.wait_for_timeout(1200)
        await page.click("#stage-play")
        t0 = time.time(); i = 0; last = None
        while True:
            await page.wait_for_timeout(8000)
            info = await page.evaluate("({run: Autoplay.running, cap: (document.querySelector('#stage-caption span')||{}).textContent, route: location.hash, flow: state.flow, ledger: state.ledger.length})")
            print(f"{time.time()-t0:6.1f}s", info["route"], info["flow"], info["ledger"], "|", info["cap"])
            await page.screenshot(path=str(outdir / f"ap-{i:02d}.png")); i += 1
            if not info["run"]:
                break
            if time.time() - t0 > 330:
                print("TIMEOUT"); break
        m = await page.evaluate("state.metrics")
        print("metrics", m)
        print("errors:", errs or "none")
        await b.close()

asyncio.run(run())
