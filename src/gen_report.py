import json
import re
from html import escape
from probes import PROBES
import scoreboard
from gen_dashboard import table_carve_rt

W = json.load(open("results/matrix.json"))
RT = json.load(open("results/roundtrip.json"))
EX = json.load(open("results/exact.json"))
MT = json.load(open("results/meta.json"))
try:
    CV = json.load(open("results/carve.json"))
except FileNotFoundError:      # the Carve lane is opt-in; the grid works without it
    CV = None

# Carve enters the matrix as two lanes of the pandoc-carve bridge.
CARVE = scoreboard.carve_lanes(CV) if CV else {}
for fmt, lanes in CARVE.items():
    W[fmt], RT[fmt], EX[fmt], MT[fmt] = (lanes[k] for k in ("matrix", "roundtrip", "exact", "meta"))

GROUPS = ["inline", "block", "list", "table", "attrs", "raw"]
BY = {}
for n, p in PROBES.items():
    BY.setdefault(p["group"], []).append(n)
TOT = {g: len(BY[g]) for g in GROUPS}
N = len(PROBES)
MKEYS = ["title", "subtitle", "author", "date", "abstract", "keywords",
         "lang", "custom", "nested", "flag"]

def wscore(f):
    return sum(1 for n in PROBES if W[f].get(n) == "diff")

def gscore(f, g):
    return sum(1 for n in BY[g] if W[f].get(n) == "diff")

def escore(f):
    return sum(1 for n in PROBES if EX.get(f, {}).get(n) == "exact")


def cscore(f):
    """kept the content but restyled it - see the canonical-equivalence list"""
    return sum(1 for n in PROBES if EX.get(f, {}).get(n) == "canonical")

def rscore(f):
    return sum(1 for n in PROBES if RT.get(f, {}).get(n) == "diff")

def mscore(f):
    v = MT.get(f)
    if not v or "_err" in v:
        return None
    return sum(1 for k in MKEYS if v[k] == "exact") + 0.5 * sum(1 for k in MKEYS if v[k] == "partial")

def bar(v, mx, cls="ok"):
    pct = 0 if not mx else round(100 * v / mx)
    txt = ("%g" % v) if isinstance(v, float) else str(v)
    return ('<span class="cell-bar %s" style="--p:%d%%"><i></i>'
            '<b>%s</b></span>' % (cls, pct, txt))

def table1():
    rows = sorted(W, key=lambda f: (-wscore(f), f))
    out = ['<table class="grid"><thead><tr><th class="l">writer</th>'
           '<th>total<span>/%d</span></th>' % N]
    for g in GROUPS:
        out.append('<th>%s<span>/%d</span></th>' % (g, TOT[g]))
    out.append('<th class="l">reader?</th></tr></thead><tbody>')
    for f in rows:
        rd = "yes" if f in RT else "-"
        tr = '<tr class="hi">' if f in CARVE else "<tr>"
        out.append('%s<td class="l fmt">%s</td><td>%s</td>' % (tr, f, bar(wscore(f), N)))
        for g in GROUPS:
            v = gscore(f, g)
            cls = "ok" if v == TOT[g] else ("mid" if v >= TOT[g] / 2 else "low")
            out.append('<td>%s</td>' % bar(v, TOT[g], cls))
        out.append('<td class="l dim">%s</td></tr>' % rd)
    out.append("</tbody></table>")
    return "".join(out)

def table2():
    fs = sorted(EX, key=lambda f: -escore(f))
    out = ['<table class="grid"><thead><tr><th class="l">format</th>'
           '<th>writer<span>/%d</span></th><th>round&#8209;trip<span>/%d</span></th>'
           '<th>exact<span>/%d</span></th><th>canon.<span>/%d</span></th>'
           '<th>metadata<span>/10</span></th>'
           '<th class="l">reader drops</th></tr></thead><tbody>' % (N, N, N, N)]
    for f in fs:
        m = mscore(f)
        mc = "-" if m is None else bar(m, 10, "ok" if m >= 8 else ("mid" if m >= 3 else "low"))
        lost = [n for n in PROBES if W[f].get(n) == "diff" and RT[f].get(n) == "same"]
        e = escore(f)
        tr = '<tr class="hi">' if f in CARVE else "<tr>"
        c = cscore(f)
        out.append('%s<td class="l fmt">%s</td><td>%s</td><td>%s</td><td>%s</td>'
                   '<td>%s</td><td>%s</td><td class="l dim small">%s</td></tr>'
                   % (tr, f, bar(wscore(f), N), bar(rscore(f), N, "mid"),
                      bar(e, N, "ok" if e > 35 else ("mid" if e > 20 else "low")),
                      bar(c, N, "mid") if c else '<span class="dim">-</span>',
                      mc, ", ".join(lost) if lost else "-"))
    out.append("</tbody></table>")
    return "".join(out)

DOT = {"exact": '<b class="dot ok" title="exact"></b>',
       "diff": '<b class="dot mid" title="expressed, but not recovered exactly"></b>',
       "same": '<b class="dot low" title="cannot be expressed"></b>',
       "err": '<span class="small dim" title="the conversion failed">err</span>'}

def table3():
    wf = [f for f in W if f not in ("json", "xml", "native") and f not in CARVE]
    ef = [f for f in EX if f != "native" and f not in CARVE]
    rows = []
    for n, p in PROBES.items():
        a = sum(1 for f in wf if W[f].get(n) == "diff")
        b = sum(1 for f in ef if EX[f].get(n) == "exact")
        rows.append((b, a, n, p["group"]))
    rows.sort()
    out = ['<table class="grid"><thead><tr><th class="l">element / feature</th>'
           '<th class="l">group</th><th>writers<span>/%d</span></th>'
           '<th>exact round&#8209;trip<span>/%d</span></th>%s</tr></thead><tbody>'
           % (len(wf), len(ef),
              '<th>carve</th><th>carve&#8209;ast</th>' if CV else "")]
    for b, a, n, g in rows:
        cls = "low" if b <= 5 else ("mid" if b <= 15 else "ok")
        out.append('<tr><td class="l fmt">%s</td><td class="l dim">%s</td>'
                   '<td>%s</td><td>%s</td>%s</tr>'
                   % (n, g, bar(a, len(wf), "mid"), bar(b, len(ef), cls),
                      "<td>%s</td><td>%s</td>" % (DOT[CV["source"][n]], DOT[CV["ast"][n]])
                      if CV else ""))
    out.append("</tbody></table>")
    return "".join(out)

def tcarve():
    if not CV:
        return ""
    fs = ["carve-ast", "carve", "html", "markdown", "commonmark_x", "djot", "gfm"]
    out = ['<table class="grid"><thead><tr><th class="l">format</th>'
           '<th>expressed<span>/%d</span></th><th>exact<span>/%d</span></th>'
           '<th>meta<span>/10</span></th>' % (N, N)]
    for g in GROUPS:
        out.append('<th>%s<span>/%d</span></th>' % (g, TOT[g]))
    out.append("</tr></thead><tbody>")
    for f in fs:
        m = mscore(f)
        e = escore(f) if f in EX else 0
        tr = '<tr class="hi">' if f in CARVE else "<tr>"
        out.append('%s<td class="l fmt">%s</td><td>%s</td><td>%s</td><td>%s</td>'
                   % (tr, f, bar(wscore(f), N),
                      bar(e, N, "ok" if e > 45 else "mid"),
                      "-" if m is None else bar(m, 10, "ok" if m >= 8 else "mid")))
        for g in GROUPS:
            v = gscore(f, g)
            cls = "ok" if v == TOT[g] else ("mid" if v >= TOT[g] / 2 else "low")
            out.append("<td>%s</td>" % bar(v, TOT[g], cls))
        out.append("</tr>")
    out.append("</tbody></table>")
    if CV.get("bridgeRevision"):
        out.append('<p class="small dim">Bridge: development build %s, not a release.</p>'
                   % escape(CV["bridgeRevision"][:12]))
    if CV.get("renderer"):
        revision = (" (revision " + escape(CV["rendererRevision"][:12]) + ")"
                    if CV.get("rendererRevision") else "")
        out.append('<p class="small dim">Renderer %s%s; measured %s.</p>'
                   % (escape(CV["renderer"]), revision,
                      escape(CV.get("generated", "unreported"))))
    return "".join(out)

def carve_losses():
    """Every probe a bridge lane does not return exactly, with the reason the
    bridge gave for it."""
    out = []
    for lane, label in (("source", "Carve source"), ("ast", "The exchange AST")):
        for verdict, claim in (("diff", "expresses these but does not return them exactly"),
                               ("same", "cannot express these"),
                               ("err", "could not be measured on these")):
            names = [n for n in PROBES if CV[lane][n] == verdict]
            if names:
                out.append("<li><b>%s %s:</b> %s.</li>" % (label, claim, codes(names)))
        canon = CV.get("canonical", {}).get(lane, [])
        if canon:
            out.append("<li><b>%s keeps the content of these</b> and differs only in the canonical folds or the bridge's additions: %s.</li>"
                       % (label, codes(canon)))
    reasons = {}
    for n in PROBES:
        if CV["source"][n] != "exact":
            for w in CV.get("warnings", {}).get(n, []):
                reasons.setdefault(w, []).append(n)
    for w, names in reasons.items():
        out.append("<li>The bridge on %s through source: %s.</li>" % (codes(names), escape(w)))
    return "".join(out)

def codes(names):
    return ", ".join("<code>%s</code>" % n for n in names)

def lost(f):
    """Probes a writer cannot express. One it failed on (`err`) proves nothing."""
    return [n for n in PROBES if W[f].get(n) == "same"]

def unmeasured(f):
    failed = [n for n in PROBES if W[f].get(n) == "err"]
    return " (%s could not be measured)" % codes(failed) if failed else ""

def misses(f, verb="misses"):
    failed = unmeasured(f)
    none = "none of the measured others" if failed else "none of the others"
    return "%s %s%s" % (verb, codes(lost(f)) or none, failed)

def beside_html(f):
    """What a writer misses, told as an addition only where HTML misses the rest."""
    own, shared = lost(f), lost("html")
    if not shared or not set(shared) <= set(own):
        return misses(f)
    more = [n for n in own if n not in shared]
    failed = unmeasured(f)
    none = "misses nothing else that was measured" if failed else "misses nothing else"
    return ("also misses " + codes(more) if more else none) + failed

def full(g):
    """The document writers that express every probe of a group."""
    return codes(f for f in sorted(W) if f not in CARVE
                 and f not in ("json", "xml", "native") and gscore(f, g) == TOT[g])

def readers(n):
    return str(sum(1 for f in EX if f != "native" and f not in CARVE
                   and EX[f].get(n) == "exact"))

def table4():
    out = ['<table class="grid"><thead><tr><th class="l">meta key</th>']
    fs = [f for f in MT if mscore(f) is not None]
    fs.sort(key=lambda f: -mscore(f))
    for f in fs:
        out.append('<th class="vert"><span>%s</span></th>' % f)
    out.append("</tr></thead><tbody>")
    sym = {"exact": ('<b class="dot ok" title="exact"></b>'),
           "partial": ('<b class="dot mid" title="partial"></b>'),
           "lost": ('<b class="dot low" title="lost"></b>')}
    for k in MKEYS:
        out.append('<tr><td class="l fmt">%s</td>' % k)
        for f in fs:
            out.append("<td>%s</td>" % sym[MT[f][k]])
        out.append("</tr>")
    out.append("</tbody></table>")
    return "".join(out)

try:
    CARVE_RT = json.load(open("results/carve-rt.json"))
except FileNotFoundError:
    CARVE_RT = None

html = open("resources/template.html", encoding="utf-8").read()
# Text that only holds with the opt-in Carve lane measured, and its replacement.
html = re.sub(r"<!--if carve-->(.*?)(?:<!--else-->(.*?))?<!--endif-->",
              lambda m: (m[1] if CV else m[2]) or "", html, flags=re.S)
for key, fn in [("T1", table1), ("T2", table2), ("T3", table3), ("T4", table4),
                ("TCARVE", tcarve), ("TCARVERT", lambda: table_carve_rt(CARVE_RT))]:
    html = html.replace("{{%s}}" % key, fn())
# The Carve lanes were added to W and EX above, so they come back out: these are
# counts of pandoc's own writers and readers. Every count quoted in the prose goes
# through here - a hand-typed one drifts silently on the next rerun.
FMT = json.load(open("results/formats.json"))
# Which pandoc, measured when. Read from the stamp the lanes leave, never typed
# into the page: the version in the heading used to be a literal, so a rerun
# against a different build published the old number over the new figures.
RUN = json.load(open("results/run.json"))
stats = {
    "PANDOCV": RUN["pandoc"]["version"] or "unknown",
    "RUNDATE": RUN["date"][:10],
    "PLATFORM": RUN["platform"].replace("_", "-"),
    "STYLE": open("resources/theme.css", encoding="utf-8").read(),
    "NWRITE": str(len(W) - len(CARVE)),
    "NREAD": str(len(FMT["inputs"])),
    "NPROBE": str(N),
    "NBOTH": str(len(EX) - len(CARVE)),
    # The AST serializations: every probe expressed, lossless by construction.
    "NLOSSLESS": str(sum(1 for f in W if f not in CARVE
                         and all(W[f].get(n) == "diff" for n in PROBES))),
    # A writer that failed on every probe emitted nothing to compare.
    "NCHECKABLE": str(sum(1 for f in W if f not in CARVE
                          and any(W[f].get(n) != "err" for n in PROBES))),
    "NCOMPARED": str(len(EX) - len(CARVE) - 1),
    "HTML_PEERS": codes(f for f in sorted(W) if f not in CARVE
                        and all(W[f].get(n) == W["html"].get(n) for n in PROBES)),
    "HTML_MISSES": misses("html", "miss"),
    "TABLE_FULL": full("table"),
    "RAW_FULL": full("raw"),
    "RTF_DROPPED": codes(n for n in PROBES
                         if W["rtf"].get(n) == "diff" and RT["rtf"].get(n) == "same"),
    "NOWRITER": codes(sorted(set(FMT["inputs"]) - set(FMT["outputs"]))),
    "NNOWRITER": str(len(set(FMT["inputs"]) - set(FMT["outputs"]))),
    "EMPH_READERS": readers("emph"),
    "BULLET_READERS": readers("bulletlist"),
    "EXAMPLE_READERS": readers("ol_example"),
    "CELL_ALIGN_READERS": readers("table_cell_align"),
    "CITE_READERS": readers("cite"),
}
stats["EPUB_MISSES"] = beside_html("epub")
stats["CHUNKEDHTML_MISSES"] = beside_html("chunkedhtml")
if CV:
    stats["CARVE_LOSSES"] = carve_losses()
for fmt in ["beamer", "context", "docbook", "tei", "chunkedhtml", "asciidoc", "markua",
            "org", "latex", "typst", "docx", "odt", "djot", "rtf", "pptx", "opml"]:
    if fmt not in W:
        raise SystemExit(f"missing measurements for report narrative: {fmt}")
    stats[fmt.upper() + "_EXPRESSED"] = str(wscore(fmt))
    stats[fmt.upper() + "_TABLE"] = str(gscore(fmt, "table"))
    stats[fmt.upper() + "_RAW"] = str(gscore(fmt, "raw"))
    stats[fmt.upper() + "_ROUNDTRIP"] = str(rscore(fmt))
    stats[fmt.upper() + "_EXACT"] = str(escore(fmt))
for label, fmt in {
    **({"CARVE_SOURCE": "carve", "CARVE_AST": "carve-ast"} if CV else {}),
    "MARKDOWN": "markdown",
    "HTML": "html", "COMMONMARK_X": "commonmark_x", "EPUB": "epub",
    "DJOT": "djot", "GFM": "gfm", "ODT": "odt", "DOCX": "docx",
    "JATS": "jats", "LATEX": "latex", "TYPST": "typst",
}.items():
    if fmt not in W or fmt not in EX:
        raise SystemExit(f"missing measurements for report narrative: {fmt}")
    stats[label + "_EXPRESSED"] = str(wscore(fmt))
    stats[label + "_EXACT"] = str(escore(fmt))
    stats[label + "_CANONICAL"] = str(cscore(fmt))
    metadata = mscore(fmt)
    stats[label + "_META"] = "%g" % metadata if metadata is not None else "not measured"
    stats[label + "_ATTRS"] = str(gscore(fmt, "attrs"))
for group in GROUPS:
    stats["N" + ("ATTR" if group == "attrs" else group.upper())] = str(TOT[group])
    if CV:
        stats["CARVE_SOURCE_" + group.upper() + "_EXACT"] = str(sum(
            EX["carve"].get(name) == "exact" for name in BY[group]))
for k, v in stats.items():
    html = html.replace("{{%s}}" % k, v)
left = re.findall(r"\{\{(\w+)\}\}", html)
if left:
    raise SystemExit("unsubstituted placeholders: %s" % ", ".join(left))
open("docs/index.html", "w", encoding="utf-8").write(html)
print("wrote docs/index.html", len(html), "bytes")
