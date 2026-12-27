// The canonical verdict for the Carve lanes: common.canonical() from the
// pandoc side, plus what the pandoc-carve bridge adds so that a document can
// return to Carve unchanged. tests/test_carve_canonical.py holds the two
// copies of canonical() together.
const RAW_ALIAS = { tex: 'latex', html4: 'html', html5: 'html' };
export const KEEP = { list_loose: 'Plain', table_colwidth: 'ColWidth' };

export function canonical(x, keep) {
    if (Array.isArray(x)) return x.map((i) => canonical(i, keep));
    if (!x || typeof x !== 'object') return x;
    const d = { ...x };
    if (x.t === 'Plain' && keep !== 'Plain') d.t = 'Para';
    if (x.t === 'AlignLeft') d.t = 'AlignDefault';
    if (x.t === 'ColWidth') return { t: keep === 'ColWidth' ? 'ColWidth' : 'ColWidthDefault' };
    if (x.t === 'RawBlock' || x.t === 'RawInline') {
        d.c = [RAW_ALIAS[x.c[0]] ?? x.c[0], x.c[1]];
        return d;
    }
    if (x.t === 'Header') {
        const [level, attr, inlines] = x.c;
        d.c = [level, ['', attr[1], attr[2]], canonical(inlines, keep)];
        return d;
    }
    if ('c' in d) d.c = canonical(d.c, keep);
    return d;
}

const strings = (x) => Array.isArray(x) && x.every((i) => typeof i === 'string');
const isAttr = (x) => x.length === 3 && typeof x[0] === 'string' && strings(x[1])
    && Array.isArray(x[2]) && x[2].every((kv) => strings(kv) && kv.length === 2);
const unmark = ([id, classes, pairs]) => [id, classes, pairs.filter(([k]) => !k.startsWith('carve-'))];

const isLone = (blocks) => blocks.length === 1 && ['Para', 'Plain'].includes(blocks[0].t)
    && blocks[0].c.length === 1 && ['Image', 'Math'].includes(blocks[0].c[0].t);

// Like common.key(): object keys in any order compare equal.
const key = (x) => JSON.stringify(x, (_, v) => (v && typeof v === 'object' && !Array.isArray(v)
    ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => (a < b ? -1 : 1))) : v));

/**
 * Remove what the bridge added. For the converted side only, so nothing the
 * input carried can be folded away: `carve-` attributes, the `carve-paragraph`
 * Div around a lone image or formula, and the final newline Carve keeps in code
 * and raw blocks.
 */
export function withoutBridgeNotes(x, newline = /\n$/) {
    const strip = (i) => withoutBridgeNotes(i, newline);
    if (Array.isArray(x)) return isAttr(x) ? unmark(x) : x.map(strip);
    if (!x || typeof x !== 'object' || !('c' in x)) return x;
    if (x.t === 'CodeBlock') return { ...x, c: [unmark(x.c[0]), x.c[1].replace(newline, '')] };
    if (x.t === 'RawBlock') return { ...x, c: [x.c[0], x.c[1].replace(newline, '')] };
    if (x.t === 'Div') {
        const [id, classes, pairs] = unmark(x.c[0]);
        if (!id && !pairs.length && isLone(x.c[1]) && classes.length === 1 && classes[0] === 'carve-paragraph') {
            return strip(x.c[1][0]);
        }
    }
    return { ...x, c: strip(x.c) };
}

/** The second pattern matches nothing: a final newline the input had stays. */
export const isCanonical = (name, got, want) => [/\n$/, /(?!)/].some((newline) =>
    key(canonical(withoutBridgeNotes(got, newline), KEEP[name])) === key(canonical(want, KEEP[name])));
