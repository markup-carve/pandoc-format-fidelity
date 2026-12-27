"""Shared configuration and AST comparison helpers for every lane."""
import json
import os
import pathlib

# Repo root, one level up from src/. The lanes are run from the root by the
# Makefile, but this has to hold whatever the working directory is.
ROOT = pathlib.Path(__file__).resolve().parent.parent
PANDOC = os.environ.get("PANDOC", "./vendor/pandoc/bin/pandoc")

# Without this, a writer that wraps at 72 columns turns a SoftBreak into a
# space and the probe reads as "cannot express" when the format expresses it
# fine. jgm pointed this out on the pandoc discussion; it moved 46 writers.
WRAP = ["--wrap=preserve"]

# The image probes reference i.png. If pandoc cannot resolve it, the media
# writers either fail outright or -- worse -- leave the src untouched, which
# round-trips to a FALSE exact: epub embeds a resolvable image and rewrites the
# src to media/file0.png, so "exact" is only correct when the file is found.
# Absolute, so no lane depends on the working directory.
RESOURCE = ["--resource-path=%s" % (ROOT / "fixtures")]

# Everything a writer invocation needs.
WRITE_OPTS = WRAP + RESOURCE

# Formats whose output is a zip or otherwise not text.
BINARY = {"docx", "odt", "pptx", "epub", "epub2", "epub3", "xlsx", "chunkedhtml"}

# Raw-format names that mean the same target.
RAW_ALIAS = {"tex": "latex", "html4": "html", "html5": "html"}

# Wrappers the container formats add around a whole document.
WRAPCLS = {"cell", "section"}

# Node types a fold must leave alone, for the probes whose feature is the very
# difference that fold erases.
KEEP = {"list_loose": {"Plain"}, "table_colwidth": {"ColWidth"}}


def zip_normalize(raw):
    """Compare a zip container by its members, minus the ones that carry a
    timestamp. Used by the writer lane and by the determinism control, so the
    two cannot drift apart."""
    import io
    import zipfile
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        return raw
    return b"".join(n.encode() + b"|" + z.read(n) for n in sorted(z.namelist())
                    if not n.endswith(("core.xml", "app.xml", "meta.xml")))


def plain_para(x, keep=()):
    """Fold Plain into Para. The minimum needed to compare at all: readers
    choose between them on grounds that have nothing to do with the probe,
    unless `keep` says the probe is about exactly that (see KEEP)."""
    if "Plain" in keep:
        return x
    if isinstance(x, list):
        return [plain_para(i) for i in x]
    if not isinstance(x, dict):
        return x
    d = dict(x)
    if d.get("t") == "Plain":
        d["t"] = "Para"
    if "c" in d:
        d["c"] = plain_para(d["c"])
    return d


def canonical(x, drop_header_ids=True, keep=()):
    """plain_para, plus the differences that are canonicalization by any
    reasonable reading. Everything folded here is listed in the README --
    the point of the lane is that the list is arguable, so it has to be visible.

      AlignLeft        == AlignDefault   (a default-aligned column renders left)
      ColWidth n       == ColWidthDefault (a measured width is the writer's
                                           arithmetic, not the source's data)
      raw `tex`        == raw `latex`     (alias for one target)
      Header id        dropped            (--auto_identifiers invents these)

    With ColWidth in `keep` the number is still folded, but not into the default:
    a restyled width is canonical and a dropped one is not.
    """
    if isinstance(x, list):
        return [canonical(i, drop_header_ids, keep) for i in x]
    if not isinstance(x, dict):
        return x
    d = dict(x)
    t = d.get("t")
    if t == "Plain" and "Plain" not in keep:
        d["t"] = "Para"
    if t == "AlignLeft":
        d["t"] = "AlignDefault"
    if t == "ColWidth":
        return {"t": "ColWidth" if "ColWidth" in keep else "ColWidthDefault"}
    if t in ("RawBlock", "RawInline"):
        fmt, s = d["c"]
        d["c"] = [RAW_ALIAS.get(fmt, fmt), s]
        return d
    if t == "Header" and drop_header_ids:
        lvl, a, inl = d["c"]
        d["c"] = [lvl, ["", a[1], a[2]], canonical(inl, drop_header_ids, keep)]
        return d
    if "c" in d:
        d["c"] = canonical(d["c"], drop_header_ids, keep)
    return d


def same(got, want):
    """Equality after canonical(), except that a code or raw block may have
    gained one final newline: some formats end the text with one, some do not."""
    if isinstance(want, dict) and isinstance(got, dict):
        if want.get("t") == got.get("t") and want.get("t") in ("CodeBlock", "RawBlock"):
            return got["c"][0] == want["c"][0] and got["c"][1] in (want["c"][1], want["c"][1] + "\n")
        return got.keys() == want.keys() and all(same(got[k], want[k]) for k in want)
    if isinstance(want, list) and isinstance(got, list):
        return len(got) == len(want) and all(map(same, got, want))
    return got == want


def unwrap(blocks):
    """Strip the container chrome ipynb/epub/fb2 add around a whole document."""
    changed = True
    while changed:
        changed = False
        out = []
        for b in blocks:
            if b.get("t") == "Header" and not b["c"][2]:
                changed = True
                continue
            if (b.get("t") == "Para" and len(b["c"]) == 1
                    and b["c"][0].get("t") == "Span" and not b["c"][0]["c"][1]):
                changed = True
                continue
            out.append(b)
        blocks = out
        if (len(blocks) == 1 and blocks[0].get("t") == "Div"
                and WRAPCLS & set(blocks[0]["c"][0][1])):
            blocks = blocks[0]["c"][1]
            changed = True
    return blocks


def cell_id(b):
    return b["c"][0][0] if b.get("t") == "Div" and "cell" in b["c"][0][1] else ""


def drop_cell_ids(blocks, written):
    """Blank the random id the ipynb writer stamps on every cell: it makes any
    two conversions differ, whatever the documents said. An id the `written`
    blocks gave a cell is content and stays."""
    authored = {cell_id(b) for b in written}
    return [{**b, "c": [["", *b["c"][0][1:]], b["c"][1]]}
            if cell_id(b) not in authored | {""} else b
            for b in blocks]


def key(x):
    return json.dumps(x, sort_keys=True)
