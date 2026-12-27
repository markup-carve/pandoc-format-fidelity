import { readFileSync, writeFileSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { pathToFileURL } from 'node:url';
import { createRequire } from 'node:module';
import { isCanonical } from './canonical.mjs';
import { checkoutRevision } from './checkout_revision.mjs';
import { scrubPaths } from './scrub_paths.mjs';

const bridge = process.env.CARVE_BRIDGE;
const clean = (text) => scrubPaths(text);
if (!bridge) {
    console.error('set CARVE_BRIDGE to a pandoc-carve dist/index.js to run this lane');
    process.exit(2);
}
// A relative CARVE_BRIDGE is relative to where make was run, not to this file
// in src/ - a bare import specifier would resolve against the module instead.
const {
    carveToPandoc, pandocToCarve, pandocToCarveAst, carveAstToPandoc,
    PANDOC_API_VERSION,
} = await import(pathToFileURL(resolve(bridge)).href);

const { probes, meta, metaBlocks } = JSON.parse(readFileSync('results/probes.json', 'utf8'));

const doc = (blocks, m = {}) => ({
    'pandoc-api-version': PANDOC_API_VERSION,
    meta: m,
    blocks,
});

/** Plain==Para normalization, same as the pandoc-side exact test. */
function norm(x) {
    if (Array.isArray(x)) return x.map(norm);
    if (x && typeof x === 'object') {
        const d = { ...x };
        if (d.t === 'Plain') d.t = 'Para';
        if ('c' in d) d.c = norm(d.c);
        return d;
    }
    return x;
}
const key = (x) => JSON.stringify(norm(x));
const raw = (x) => JSON.stringify(x);

/** pandoc -> carve SOURCE -> pandoc */
function viaSource(blocks) {
    const { carve, warnings } = pandocToCarve(doc(blocks));
    const back = carveToPandoc(carve);
    return { text: carve, blocks: back.doc.blocks, meta: back.doc.meta ?? {},
        warnings: [...warnings, ...(back.warnings ?? [])] };
}

/** pandoc -> carve AST -> pandoc (no source layer) */
function viaAst(blocks) {
    const { ast, warnings } = pandocToCarveAst(doc(blocks));
    const back = carveAstToPandoc(ast);
    return { text: JSON.stringify(ast), blocks: back.doc.blocks, meta: back.doc.meta ?? {},
        warnings: [...warnings, ...(back.warnings ?? [])] };
}

const res = {
    generated: new Date().toISOString().replace(/\.\d+Z$/, 'Z'),
    bridgeRevision: checkoutRevision(dirname(dirname(resolve(bridge)))),
    source: {}, ast: {}, canonical: { source: [], ast: [] }, warnings: {}, carveOut: {},
};
const rendererPackage = createRequire(pathToFileURL(resolve(bridge)))
    .resolve('@markup-carve/carve/package.json');
const renderer = JSON.parse(readFileSync(rendererPackage, 'utf8'));
res.renderer = `@markup-carve/carve ${renderer.version}`;
res.rendererRevision = checkoutRevision(dirname(rendererPackage));
res.rt = { source: {}, ast: {} };
res.errors = {};
for (const [name, p] of Object.entries(probes)) {
    for (const [lane, fn] of [['source', viaSource], ['ast', viaAst]]) {
        let rich, deg;
        try {
            rich = fn(p.rich);
            deg = fn(p.degraded);
        } catch (e) {
            res[lane][name] = res.rt[lane][name] = 'err';
            (res.errors[lane] ??= {})[name] = clean(e.message).slice(0, 800);
            continue;
        }
        const expressed = rich.text !== deg.text;
        // The one probe whose feature is Plain versus Para, as in common.KEEP.
        const same = name === 'list_loose' ? raw : key;
        const exact = same(rich.blocks) === same(p.rich);
        res[lane][name] = exact ? 'exact' : (expressed ? 'diff' : 'same');
        if (!exact && isCanonical(name, rich.blocks, p.rich)) res.canonical[lane].push(name);
        res.rt[lane][name] = raw(rich.blocks) !== raw(deg.blocks) ? 'diff' : 'same';
        if (lane === 'source') {
            res.warnings[name] = rich.warnings;
            res.carveOut[name] = rich.text;
        }
    }
}

// metadata: 10 keys through both lanes
res.meta = {};
for (const lane of ['source', 'ast']) {
    const fn = lane === 'source' ? viaSource : viaAst;
    let out;
    try {
        const { carve, ast } = lane === 'source'
            ? pandocToCarve(doc(metaBlocks, meta))
            : pandocToCarveAst(doc(metaBlocks, meta));
        const back = lane === 'source' ? carveToPandoc(carve) : carveAstToPandoc(ast);
        out = back.doc.meta ?? {};
        if (lane === 'source') res.carveMeta = carve;
    } catch (e) {
        res.meta[lane] = { _err: clean(e.message).slice(0, 120) };
        continue;
    }
    const row = {};
    for (const k of Object.keys(meta)) {
        row[k] = !(k in out) ? 'lost'
            : (JSON.stringify(out[k]) === JSON.stringify(meta[k]) ? 'exact' : 'partial');
    }
    res.meta[lane] = row;
}

writeFileSync('results/carve.json', JSON.stringify(res, null, 1));
const count = (lane, v) => Object.values(res[lane]).filter((x) => x === v).length;
for (const lane of ['source', 'ast']) {
    console.log(lane,
        'expressed(diff+exact)=', count(lane, 'diff') + count(lane, 'exact'),
        'exact=', count(lane, 'exact'),
        'canonical=', res.canonical[lane].length,
        'err=', Object.values(res[lane]).filter((x) => x === 'err').length);
}
console.log('meta source:', JSON.stringify(res.meta.source));
console.log('meta ast   :', JSON.stringify(res.meta.ast));
