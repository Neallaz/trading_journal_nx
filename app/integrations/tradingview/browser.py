from playwright.async_api import async_playwright
from app.config import PROFILE_DIR, HEADLESS, CHART_WIDTH, CHART_HEIGHT, BROWSER_CHANNEL

async def launch():
    pw = await async_playwright().start()
    kwargs = dict(user_data_dir=str(PROFILE_DIR), headless=HEADLESS, viewport={"width": CHART_WIDTH, "height": CHART_HEIGHT}, locale="en-US")
    if BROWSER_CHANNEL in ("chrome", "msedge"):
        kwargs["channel"] = BROWSER_CHANNEL
    ctx = await pw.chromium.launch_persistent_context(**kwargs)
    page = ctx.pages[0] if ctx.pages else await ctx.new_page()
    return pw, ctx, page
