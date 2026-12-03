import asyncio, sys
from playwright.async_api import async_playwright, expect

import os
BASE = os.environ.get("BASE_URL", "http://localhost:5173")
SLIDE = os.environ.get("SLIDE", "e2e/sample_slide.png")
OUT = os.environ.get("OUT", "e2e/screenshots")
os.makedirs(OUT, exist_ok=True)
CHROME = os.environ.get("CHROME_PATH")
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=CHROME,
                                    args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = await b.new_page(viewport={"width": 1400, "height": 900})
        errors = []
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(BASE)
        await page.get_by_label("Email").fill("admin@example.com")
        await page.get_by_label("Password", exact=True).fill("wrong-pass1")
        await page.get_by_role("button", name="Sign in").click()
        await expect(page.get_by_role("alert")).to_contain_text("Invalid email or password")
        await page.screenshot(path=OUT + "/01-login-error.png")
        await page.get_by_label("Password", exact=True).fill("Admin12345")
        await page.get_by_role("button", name="Sign in").click()
        await expect(page.get_by_role("heading", name="Screening dashboard")).to_be_visible()
        await page.screenshot(path=OUT + "/02-dashboard-empty.png")

        # New analysis wizard
        await page.get_by_role("link", name="New analysis").first.click()
        await page.get_by_role("button", name="Register new patient").click()
        await page.get_by_label("Full name *").fill("Asha Rao")
        await page.get_by_label("Date of birth").fill("1985-04-12")
        await page.get_by_label("HPV status").select_option("positive")
        await page.get_by_role("button", name="Register and continue").click()
        await page.get_by_label("Collected by").fill("Dr Kavya Menon")
        await page.screenshot(path=OUT + "/03-specimen.png")
        await page.get_by_role("button", name="Continue").click()
        await page.get_by_test_id("file-input").set_input_files(SLIDE)
        await page.get_by_role("button", name="Upload").click()
        await expect(page.get_by_text("Image quality:")).to_be_visible()
        await page.screenshot(path=OUT + "/04-upload.png", full_page=True)
        await page.get_by_role("button", name="Continue").click()
        await page.get_by_role("button", name="Run analysis").click()
        await expect(page.get_by_text("AI-assisted finding").first).to_be_visible(timeout=60000)
        await page.wait_for_timeout(1500)
        await page.screenshot(path=OUT + "/05-results.png", full_page=True)

        # select a cell via the table, heatmap on
        await page.get_by_role("button", name="#3").click()
        await page.locator(".viz-controls input[type=range]").nth(1).fill("0.5")
        await page.wait_for_timeout(500)
        await page.locator(".viewer").screenshot(path=OUT + "/06-viewer-2d.png")

        await page.get_by_role("tab", name="3D").click()
        await page.wait_for_selector(".canvas-3d canvas", timeout=30000)
        await page.wait_for_timeout(3500)
        await page.locator(".canvas-3d").focus()
        for _ in range(3): await page.keyboard.press("ArrowLeft")
        await page.wait_for_timeout(800)
        await page.locator(".viewer").screenshot(path=OUT + "/07-viewer-3d.png")

        # review
        await page.get_by_label("Needs follow-up").check()
        await page.get_by_label("Comments").fill("Repeat cytology in 6 months; HPV positive.")
        await page.get_by_role("button", name="Submit review").click()
        await expect(page.get_by_text("Needs follow-up by Administrator").first).to_be_visible()
        async with page.expect_download() as dl:
            await page.get_by_role("button", name="Generate PDF report").click()
        d = await dl.value
        await d.save_as(OUT + "/report.pdf")
        await page.get_by_role("tab", name="Audit history").click()
        await page.wait_for_timeout(500)
        await page.screenshot(path=OUT + "/08-reviewed.png", full_page=True)

        # risk prediction on the patient page
        await page.get_by_role("link", name="Asha Rao").first.click()
        await page.get_by_role("button", name="New risk assessment").click()
        await page.get_by_label("Number of pregnancies").fill("3")
        await page.get_by_label("Hormonal contraceptives", exact=True).select_option("1")
        await page.get_by_label("Years on hormonal contraceptives").fill("12")
        await page.get_by_label("History of sexually transmitted infections").select_option("1")
        await page.get_by_role("button", name="Calculate risk").click()
        await expect(page.get_by_text("Future risk (if current exposures continue)")).to_be_visible()
        await page.locator(".risk-panel").screenshot(path=OUT + "/08b-risk.png")

        for path, name in [("/dashboard", "09-dashboard"), ("/patients", "10-patients"), ("/reports", "11-reports"), ("/security", "12-security")]:
            await page.goto(BASE + path)
            await page.wait_for_timeout(800)
            await page.screenshot(path=f"{OUT}/{name}.png", full_page=True)

        # 2FA setup screen
        await page.get_by_role("button", name="Set up 2FA").click()
        await expect(page.get_by_alt_text("2FA QR code")).to_be_visible()
        await page.screenshot(path=OUT + "/13-2fa.png")

        # mobile
        await page.set_viewport_size({"width": 390, "height": 844})
        await page.goto(BASE + "/analyses/1")
        await page.wait_for_timeout(1500)
        await page.screenshot(path=OUT + "/14-mobile.png", full_page=False)
        print("CONSOLE ERRORS:", errors)
        await b.close()
asyncio.run(main())
