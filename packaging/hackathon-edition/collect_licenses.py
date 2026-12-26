"""Collects third-party licence texts from the assembled package into LICENSES/.

usage: collect_licenses.py <package_dir> <out_dir>
"""
import json
import sys
from email.parser import Parser
from pathlib import Path

pkg, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
rows, texts = [], []

def lic_files(d: Path):
    return sorted(p for p in d.rglob("*") if p.is_file() and p.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS")))

# Python packages
for dist in sorted(pkg.glob("runtime/python/**/site-packages/*.dist-info")):
    meta = Parser().parsestr((dist / "METADATA").read_text(encoding="utf-8", errors="replace"), headersonly=True)
    lic = meta.get("License-Expression") or (meta.get("License") or "").splitlines()[0:1]
    lic = lic if isinstance(lic, str) else (lic[0] if lic else "")
    if not lic:
        lic = "; ".join(c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::")) or "see text"
    rows.append(("python", meta["Name"], meta["Version"], lic[:80]))
    for f in lic_files(dist):
        texts.append((f"{meta['Name']} {meta['Version']} ({f.name})", f.read_text(encoding="utf-8", errors="replace")))

# Node packages bundled with the web interface
seen = set()
for pj in sorted(pkg.glob("app/frontend/node_modules/**/package.json")):
    d = pj.parent
    try:
        data = json.loads(pj.read_text(encoding="utf-8"))
    except ValueError:
        continue
    if not data.get("name") or not data.get("version") or (data["name"], data["version"]) in seen:
        continue
    if d.parent.name != "node_modules" and not d.parent.name.startswith("@"):
        continue  # nested helper package.json files
    seen.add((data["name"], data["version"]))
    lic = data.get("license") or data.get("licenses") or "see text"
    rows.append(("node", data["name"], data["version"], str(lic)[:80]))
    for f in [p for p in d.iterdir() if p.is_file() and p.name.upper().startswith(("LICENSE", "LICENCE", "NOTICE"))]:
        texts.append((f"{data['name']} {data['version']} ({f.name})", f.read_text(encoding="utf-8", errors="replace")))

# Runtimes
for label, f in (("Python runtime (CPython)", pkg / "runtime/python/LICENSE.txt"), ("Node.js runtime", pkg / "runtime/node/LICENSE")):
    if f.exists():
        (out / f"{label.split()[0]}-runtime-LICENSE.txt").write_text(f.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
        rows.append(("runtime", label, "", f"see {label.split()[0]}-runtime-LICENSE.txt"))

with open(out / "THIRD-PARTY-NOTICES.txt", "w", encoding="utf-8") as fh:
    fh.write("M2E Hackathon Edition bundles the following open-source software, unmodified.\n"
             "Each component remains under its own licence; full texts follow the table.\n\n")
    for kind, name, ver, lic in sorted(rows):
        fh.write(f"{kind:8} {name:40} {ver:14} {lic}\n")
    for title, text in texts:
        fh.write("\n\n" + "=" * 78 + f"\n{title}\n" + "=" * 78 + "\n" + text)
print(f"licences: {len(rows)} components, {len(texts)} licence texts")
