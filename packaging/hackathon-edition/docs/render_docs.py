"""Inline the screenshots into HOW-TO-USE.html (single self-contained file). usage: render_docs.py <src.html> <out.html>"""
import base64, re, sys
from pathlib import Path
src, out = Path(sys.argv[1]), Path(sys.argv[2])
html = src.read_text(encoding="utf-8")
html = re.sub(r"\{\{img:([\w-]+)\}\}", lambda m: "data:image/jpeg;base64," + base64.b64encode((src.parent / "img" / f"{m.group(1)}.jpg").read_bytes()).decode(), html)
assert "{{" not in html
out.write_text(html, encoding="utf-8")
