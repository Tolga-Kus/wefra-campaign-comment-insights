"""Browser verification for desktop, mobile, code explanations and human review."""
import argparse
import csv
import io
import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT=Path(__file__).resolve().parents[1]

def check_layout(page,width):
    """Exercise controls and verify the page fits its viewport."""
    page.locator("#all-rows .case-row").first.wait_for()
    expect(page.locator("#metrics .number").first).to_have_text("22")
    page.select_option("#product","prod01")
    assert int(page.locator("#metrics .number").first.inner_text())<22
    page.click("#reset")
    page.fill("#search","Herzrasen")
    expect(page.locator("#metrics .number").first).to_have_text("1")
    assert page.locator("#review-rows .case-row").count()==1
    page.click("#reset")
    expect(page.locator("#metrics .number").first).to_have_text("22")
    assert not page.evaluate("document.documentElement.scrollWidth > innerWidth"),width

def check_code(page):
    """Open a contextual explanation, jump to real code and inspect a line."""
    page.get_by_role("button",name="Laufhistorie erklären").click()
    page.get_by_role("heading",name="Was zeigt der Laufverlauf?").wait_for()
    page.get_by_role("button",name="Zugehörigen Code zeigen").click()
    page.get_by_role("heading",name="Code verstehen",exact=True).wait_for()
    assert page.locator("#code-info").get_by_text("traced_step",exact=True).is_visible()
    line=page.locator("#code-lines .code-line button").first
    line.click()
    assert "Zeile" in page.locator("#line-detail").inner_text()
    page.get_by_role("searchbox",name="Datei oder Funktion finden").fill("record_review")
    assert page.locator("#code-info").get_by_text("record_review",exact=True).is_visible()
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).not_to_be_visible()
    page.get_by_role("button", name="CSV-Vorprüfung erklären").click()
    page.get_by_role("heading", name="Wie prüfe ich die CSV-Lieferungen vor dem Import?").wait_for()
    page.get_by_role("button", name="Zugehörigen Code zeigen").click()
    expect(page.locator("#code-info").get_by_text("check_deliveries", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).not_to_be_visible()

def check_review(page):
    """Save a version-bound decision, reload and find it in the CSV export."""
    page.fill("#search","Herzrasen")
    page.get_by_role("button",name="Fall prüfen c001").click()
    assert "Herzrasen" in page.locator("#drawer-body blockquote").first.inner_text()
    page.get_by_text("Verlauf · 2 Analysen",exact=False).click()
    assert page.locator("#drawer-body").get_by_text("Version 1",exact=True).is_visible()
    page.get_by_label("Entscheidung").select_option("dismiss")
    page.get_by_label("Name oder Kürzel").fill("TK Test")
    page.get_by_label("Begründung",exact=True).fill("Synthetisches Beispiel im Browsertest geprüft.")
    page.get_by_role("button",name="Entscheidung speichern").click()
    page.get_by_text("Entscheidung gespeichert.",exact=False).wait_for()
    page.get_by_role("button",name="Schließen",exact=False).click()
    page.reload()
    page.select_option("#review-filter","closed")
    page.get_by_role("button",name="Fall prüfen c001").wait_for()
    with page.expect_download() as event:
        page.get_by_role("button",name="Prüfverlauf exportieren").click()
    download=event.value
    rows=list(csv.DictReader(io.StringIO(Path(download.path()).read_text(encoding="utf-8"))))
    assert any(row["comment_id"]=="c001" and row["decision"]=="dismiss" for row in rows)
    with page.expect_download() as event:
        page.get_by_role("button",name="Kampagnen als CSV").click()
    rollup=list(csv.DictReader(io.StringIO(Path(event.value.path()).read_text(encoding="utf-8"))))
    assert sum(int(row["comments"]) for row in rollup)==22

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report",nargs="?",default=str(ROOT/"output/demo/report.html"))
    parser.add_argument("--screenshot",type=Path)
    parser.add_argument("--browser",default=os.getenv("CAMPAIGN_CHROMIUM"),
                        help="Optional Chromium executable. Default: Playwright Chromium.")
    args=parser.parse_args()
    address=args.report if args.report.startswith("http://") else Path(args.report).resolve().as_uri()
    results=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,executable_path=args.browser)
        for width,height in [(1440,1000),(390,844),(320,700)]:
            page=browser.new_page(viewport={"width":width,"height":height},accept_downloads=True)
            errors=[]
            page.on("pageerror",lambda exc:errors.append(str(exc)))
            page.goto(address)
            check_layout(page,width)
            check_code(page)
            if args.screenshot and width==1440:
                page.screenshot(path=str(args.screenshot))
            if width==390:
                check_review(page)
            assert not errors,errors
            results.append({"width":width,"filters":"passed","explanations":"passed",
                            "saved_review":"passed" if width==390 else "not exercised",
                            "page_errors":errors})
            page.close()
        browser.close()
    print(json.dumps(results))

if __name__=="__main__":
    main()
