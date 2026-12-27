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

/**
 * Remove what the bridge added. For the converted side only, so nothing the
 * input carried can be folded away: `carve-` attributes, the `carve-paragraph`
 * Div around a lone image or formula. same() handles the final newline Carve
 * keeps in code and raw blocks.
 */
export function withoutBridgeNotes(x) {
    if (Array.isArray(x)) return isAttr(x) ? unmark(x) : x.map(withoutBridgeNotes);
    if (!x || typeof x !== 'object' || !('c' in x)) return x;
    if (x.t === 'Div') {
        const [id, classes, pairs] = unmark(x.c[0]);
        if (!id && !pairs.length && isLone(x.c[1]) && classes.length === 1 && classes[0] === 'carve-paragraph') {
            return withoutBridgeNotes(x.c[1][0]);
        }
    }
    return { ...x, c: withoutBridgeNotes(x.c) };
}

/** Structural equality; a code or raw block may have gained one final newline. */
function same(got, want) {
    if (!got || !want || typeof got !== 'object' || typeof want !== 'object') return got === want;
    if (['CodeBlock', 'RawBlock'].includes(want.t) && got.t === want.t) {
        return same(got.c[0], want.c[0]) && [want.c[1], `${want.c[1]}\n`].includes(got.c[1]);
    }
    const keys = Object.keys(want);
    return Array.isArray(got) === Array.isArray(want) && Object.keys(got).length === keys.length
        && keys.every((k) => k in got && same(got[k], want[k]));
}

const headerIds = (x) => (Array.isArray(x) ? x.flatMap(headerIds)
    : x?.t === 'Header' ? [x.c[1][0]].filter(Boolean) : x?.c ? headerIds(x.c) : []);

/** canonical() drops every heading id; one the input set has to be there still. */
export const isCanonical = (name, got, want) =>
    headerIds(want).every((id) => headerIds(got).includes(id))
    && same(canonical(withoutBridgeNotes(got), KEEP[name]), canonical(want, KEEP[name]));
