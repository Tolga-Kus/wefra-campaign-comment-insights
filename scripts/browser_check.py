"""Development-only UI checks. Requires Playwright; the delivered app does not."""
import json
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]

def main():
    results=[]
    report_path=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else ROOT/"output/demo/report.html"
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=["--no-sandbox"])
        for width,height in [(1440,1000),(390,844),(320,700)]:
            page=browser.new_page(viewport={"width":width,"height":height})
            errors=[];page.on("pageerror",lambda exc:errors.append(str(exc)))
            page.goto(report_path.as_uri())
            page.wait_for_selector("#allRows tr")
            initial=page.locator("#metrics .number").first.inner_text()
            assert initial=="22",initial
            page.select_option("#product","prod01")
            assert int(page.locator("#metrics .number").first.inner_text())<22
            page.locator("#reset").click()
            page.fill("#search","Herzrasen")
            assert page.locator("#metrics .number").first.inner_text()=="1"
            assert page.locator("#reviewRows tr").count()==1
            page.locator("#reset").click()
            assert page.locator("#metrics .number").first.inner_text()=="22"
            overflow=page.evaluate("document.documentElement.scrollWidth>innerWidth")
            assert not overflow,(width,"horizontal page overflow")
            assert not errors,errors
            page.screenshot(path=f"/vercel/ui-{width}.png",full_page=True)
            results.append({"width":width,"comments":22,"filter_search_reset":"passed","page_errors":errors,"horizontal_overflow":overflow})
            page.close()
        # Actively execute an adversarial data fixture in a fresh report document.
        page=browser.new_page()
        source=report_path.read_text()
        injected=source.replace("Jetzt habe ich nach der Einnahme Herzrasen.",r"\\u003c/script\\u003e\\u003cscript\\u003eglobalThis.compromised=true\\u003c/script\\u003e")
        page.set_content(injected)
        assert page.evaluate("globalThis.compromised===undefined")
        browser.close()
    print(json.dumps(results))
if __name__=="__main__":main()
