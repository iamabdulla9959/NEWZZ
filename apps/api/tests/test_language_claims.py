from pathlib import Path


def test_all_shipped_html_copies_disclose_unvalidated_translation():
    root = Path(__file__).resolve().parents[3]
    copies = [root / "index.html", root / "NEWZZ_App.html", root / "apps/api/app/static/index.html"]
    contents = [path.read_bytes() for path in copies]
    assert contents[0] == contents[1] == contents[2]
    html = contents[0].decode("utf-8")
    assert "Experimental translation; quality not validated; original available" in html
    assert "Server-translated with factual verification" not in html
    assert "<h1>${esc(tr('introTitlePre'))}<br>${esc(tr('introTitleSub'))}</h1>" in html
    assert "60-Word Vertical Reels" not in html
