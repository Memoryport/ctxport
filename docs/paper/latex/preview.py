"""Local preview of main.tex without a TeX install: converts the subset of LaTeX the paper uses to HTML, then prints
it to PDF with a Chromium browser (Edge/Chrome) in headless mode. The real PDF should be built with pdflatex
(Overleaf / arXiv); this is only for checking content and layout.

    python preview.py            -> preview.html, preview.pdf
"""
import html
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SYM = {r"\ell": "ℓ", r"\gamma": "γ", r"\rho": "ρ", r"\beta": "β", r"\upsilon": "υ", r"\Delta": "Δ",
       r"\wedge": "∧", r"\neg": "¬", r"\le": "≤", r"\ge": "≥", r"\times": "×", r"\approx": "≈", r"\pm": "±",
       r"\sqsubseteq": "⊑", r"\subseteq": "⊆", r"\cup": "∪", r"\bigcup": "⋃", r"\infty": "∞", r"\Pr": "Pr",
       r"\dots": "…", r"\cdot": "·", r"\,": " ", r"\;": " ", r"\quad": "  "}


def math(m: str) -> str:
    m = re.sub(r"\\underbrace\{(.*?)\}_\{(.*?)\}", r"\1 [\2]", m)
    m = re.sub(r"\\(?:text|mathrm|operatorname)\{(.*?)\}", r"\1", m)
    m = re.sub(r"\\mathbf\{(.*?)\}", r"<b>\1</b>", m)
    for k in sorted(SYM, key=len, reverse=True):
        m = m.replace(k, SYM[k])
    m = re.sub(r"_\{(.*?)\}", r"<sub>\1</sub>", m)
    m = re.sub(r"\^\{(.*?)\}", r"<sup>\1</sup>", m)
    m = re.sub(r"_(\w)", r"<sub>\1</sub>", m)
    m = re.sub(r"\^(\S)", r"<sup>\1</sup>", m)
    m = m.replace("\\{", "{").replace("\\}", "}").replace("\\label", "")
    m = re.sub(r"\{([^{}]*)\}", r"\1", m)
    return f"<i class=m>{m}</i>"


def inline(t: str, labels: dict, cites: dict) -> str:
    t = re.sub(r"(?<!\\)%.*", "", t)
    t = t.replace("{,}", ",")
    t = re.sub(r"\$(.+?)\$", lambda x: "\0" + math(x.group(1)) + "\0", t)
    for _ in range(3):   # formatting may wrap math, so it is applied before splitting text from math
        t = re.sub(r"\\textbf\{([^{}]*)\}", r"<b>\1</b>", t)
        t = re.sub(r"\\emph\{([^{}]*)\}", r"<em>\1</em>", t)
    parts = t.split("\0")
    out = []
    for i, p in enumerate(parts):
        if i % 2:
            out.append(p)
            continue
        p = p.replace(r"\chmd{}", "CHMD").replace(r"\chmd", "CHMD").replace(r"\pp{}", " pp").replace(r"\pp", " pp")
        p = p.replace("~", " ").replace("``", "“").replace("''", "”").replace("---", "—").replace("--", "–")
        p = p.replace(r"\%", "%").replace(r"\&", "&amp;").replace(r"\_", "_").replace(r"\\", "<br>")
        p = re.sub(r"\\cite\{(.*?)\}", lambda x: "[" + ", ".join(str(cites.get(k.strip(), "?"))
                                                                  for k in x.group(1).split(",")) + "]", p)
        p = re.sub(r"\\ref\{(.*?)\}", lambda x: labels.get(x.group(1), "?"), p)
        p = re.sub(r"\\S", "§", p)
        for _ in range(3):
            p = re.sub(r"\\textbf\{([^{}]*)\}", r"<b>\1</b>", p)
            p = re.sub(r"\\emph\{([^{}]*)\}", r"<em>\1</em>", p)
            p = re.sub(r"\\texttt\{([^{}]*)\}", r"<code>\1</code>", p)
            p = re.sub(r"\\textsc\{([^{}]*)\}", r"<span class=sc>\1</span>", p)
            p = re.sub(r"\\footnotesize ", "", p)
        p = re.sub(r"\\(small|centering|setlength\{.*?\}\{.*?\}|label\{.*?\})", "", p)
        out.append(p)
    return "".join(out)


def table(body: str, labels, cites) -> str:
    body = re.sub(r"\\begin\{tabular\}\{.*?\}|\\end\{tabular\}", "", body)
    rows = []
    for raw in re.split(r"\\\\", body):
        r = raw.strip()
        cls = ""
        for rule in (r"\toprule", r"\midrule", r"\bottomrule"):
            if rule in r:
                cls = "rule"
                r = r.replace(rule, "").strip()
        if not r:
            if cls and rows:
                rows[-1] = rows[-1].replace("<tr>", "<tr class=below>", 1)
            continue
        cells = []
        for c in r.split("&"):
            mc = re.match(r"\s*\\multicolumn\{(\d+)\}\{.*?\}\{(.*)\}\s*$", c, re.S)
            if mc:
                cells.append(f"<td colspan={mc.group(1)}>{inline(mc.group(2), labels, cites)}</td>")
            else:
                cells.append(f"<td>{inline(c.strip(), labels, cites)}</td>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return "<table>" + "".join(rows) + "</table>"


def convert(tex: str) -> str:
    body = tex.split(r"\begin{document}", 1)[1].split(r"\end{document}", 1)[0]
    title = re.search(r"\\title\{(.*?)\}\n\\author", tex, re.S).group(1)
    author = re.search(r"\\author\{(.*?)\}", tex).group(1)
    date = re.search(r"\\date\{(.*?)\}", tex).group(1)
    cites = {k: i + 1 for i, k in enumerate(re.findall(r"\\bibitem\{(.*?)\}", body))}
    labels, sec, sub, tab = {}, 0, 0, 0
    for m in re.finditer(r"\\(section|subsection)\{.*?\}(\\label\{(.*?)\})?|\\begin\{table\}.*?\\label\{(.*?)\}"
                         r"|\\label\{(eq:.*?)\}", body, re.S):
        if m.group(1) == "section":
            sec, sub = sec + 1, 0
            if m.group(3):
                labels[m.group(3)] = str(sec)
        elif m.group(1) == "subsection":
            sub += 1
            if m.group(3):
                labels[m.group(3)] = f"{sec}.{sub}"
        elif m.group(4):
            tab += 1
            labels[m.group(4)] = str(tab)
        elif m.group(5):
            labels[m.group(5)] = "1"
    out = [f"<h1>{inline(title, labels, cites)}</h1><p class=au>{inline(author, labels, cites)}<br>{date}</p>"]
    body = body.replace(r"\maketitle", "")
    sec = sub = tab = 0
    pos = 0
    pat = re.compile(r"\\begin\{abstract\}(.*?)\\end\{abstract\}|\\section\{(.*?)\}(?:\\label\{.*?\})?"
                     r"|\\subsection\{(.*?)\}(?:\\label\{.*?\})?|\\paragraph\{(.*?)\}"
                     r"|\\begin\{(enumerate|itemize)\}(.*?)\\end\{\5\}|\\begin\{table\}.*?\\caption\{(.*?)\}\s*"
                     r"\\label\{.*?\}(.*?)\\end\{table\}|\\begin\{equation\}(.*?)\\end\{equation\}"
                     r"|\\begin\{thebibliography\}\{.*?\}(.*?)\\end\{thebibliography\}", re.S)

    def paras(t):
        return "".join(f"<p>{inline(x, labels, cites)}</p>" for x in re.split(r"\n\s*\n", t) if x.strip())
    for m in pat.finditer(body):
        out.append(paras(body[pos:m.start()]))
        pos = m.end()
        if m.group(1):
            out.append(f"<div class=abs><b>Abstract.</b> {inline(m.group(1), labels, cites)}</div>")
        elif m.group(2):
            sec, sub = sec + 1, 0
            out.append(f"<h2>{sec}&nbsp; {inline(m.group(2), labels, cites)}</h2>")
        elif m.group(3):
            sub += 1
            out.append(f"<h3>{sec}.{sub}&nbsp; {inline(m.group(3), labels, cites)}</h3>")
        elif m.group(4):
            out.append(f"<span class=para>{inline(m.group(4), labels, cites)}</span>")
        elif m.group(5):
            tag = "ol" if m.group(5) == "enumerate" else "ul"
            items = [i for i in re.split(r"\\item", m.group(6)) if i.strip()]
            out.append(f"<{tag}>" + "".join(f"<li>{inline(i, labels, cites)}</li>" for i in items) + f"</{tag}>")
        elif m.group(7) is not None:
            tab += 1
            out.append(f"<figure><figcaption><b>Table {tab}.</b> {inline(m.group(7), labels, cites)}</figcaption>"
                       f"{table(m.group(8), labels, cites)}</figure>")
        elif m.group(9):
            out.append(f"<div class=eq>{math(m.group(9))}<span>(1)</span></div>")
        elif m.group(10):
            items = re.split(r"\\bibitem\{.*?\}", m.group(10))[1:]
            out.append("<h2>References</h2><ol class=bib>" +
                       "".join(f"<li>{inline(i, labels, cites)}</li>" for i in items) + "</ol>")
    out.append(paras(body[pos:]))
    css = """@page{size:letter;margin:0.9in}body{font-family:'Latin Modern Roman','CMU Serif','Times New Roman',serif;
font-size:10.5pt;line-height:1.38;color:#111}h1{font-size:16pt;text-align:center;margin:0 0 8px;line-height:1.25}
.au{text-align:center;margin:0 0 18px}h2{font-size:12.5pt;margin:18px 0 6px}h3{font-size:11pt;margin:14px 0 4px}
.abs{margin:0 0.45in 14px;font-size:9.8pt;text-align:justify}p{margin:0 0 7px;text-align:justify}.para{font-weight:bold;
margin-right:6px}code{font-family:'Courier New',monospace;font-size:9.3pt}.sc{font-variant:small-caps}
figure{margin:12px 0;break-inside:avoid}figcaption{font-size:9.3pt;margin-bottom:5px}
table{border-collapse:collapse;margin:0 auto;font-size:8.6pt}td{padding:1.5px 6px;white-space:nowrap}
tr:first-child{border-top:1.4px solid #000}tr:last-child{border-bottom:1.4px solid #000}tr.below{border-bottom:.7px solid #000}
.eq{display:flex;justify-content:center;gap:40px;margin:8px 0}.m{font-style:italic}ol.bib{font-size:9pt;padding-left:20px}"""
    return f"<!doctype html><meta charset=utf-8><title>preview</title><style>{css}</style>" + "".join(out)


def main():
    tex = (HERE / "main.tex").read_text(encoding="utf-8")
    h = HERE / "preview.html"
    h.write_text(convert(tex), encoding="utf-8")
    browser = next((b for b in ["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"] if Path(b).exists()), None)
    if browser is None:
        sys.exit("no Chromium browser found; open preview.html instead")
    subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={HERE / 'preview.pdf'}", h.as_uri()], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    print(HERE / "preview.pdf")


if __name__ == "__main__":
    main()
