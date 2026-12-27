import { test, expect } from '@playwright/test'
import { readFileSync } from 'node:fs'
const data = JSON.parse(readFileSync('dist/data/site.json', 'utf8'))
const carveRows = Object.keys(data.rows).filter(name => data.rows[name].carve)
async function ready(page) { await page.goto('/'); await expect(page.locator('#results')).toBeVisible() }
test('stats match recorded totals without page errors', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await ready(page)
  await expect(page.locator('#stat-writers')).toHaveText(String(data.totals.formats))
  await expect(page.locator('#stat-roundtrip')).toHaveText(String(data.totals.readable))
  await expect(page.locator('#stat-probes')).toHaveText(String(data.probes.length))
  await expect(page.locator('#stat-semantic')).toHaveText(`${data.totals.semantic_pct_median}%`)
  expect(errors).toEqual([])
})
test('leaderboard scope and alphabetical sort', async ({ page }) => {
  await ready(page)
  await expect(page.locator('#leaderboard-bars .bar-row')).toHaveCount(data.totals.readable + carveRows.length)
  await page.locator('#scope').selectOption('all')
  await expect(page.locator('#leaderboard-bars .bar-row')).toHaveCount(data.totals.formats + carveRows.length)
  await page.locator('#sort').selectOption('name')
  const names = await page.locator('#leaderboard-bars .bar-name').allTextContents()
  expect(names).toEqual(Object.keys(data.rows).map(n => n === 'markdown' ? 'Pandoc Markdown' : n).sort((a, b) => a.localeCompare(b)))
  await page.locator('#leaderboard-bars svg').first().focus()
  await expect(page.locator('#bar-tooltip')).toBeVisible()
})
test('the leaderboard opens on the count the overview image shows', async ({ page }) => {
  await ready(page)
  const scores = async () => (await page.locator('#leaderboard-bars .score').allTextContents()).map(parseFloat)
  const exact = await scores()
  expect(exact).toEqual(Object.values(data.rows).filter(r => r.readable).map(r => r.exact).sort((a, b) => b - a))
  await page.locator('#sort').selectOption('semantic')
  const semantic = await scores()
  expect(semantic).toEqual(Object.values(data.rows).filter(r => r.readable).map(r => r.semantic_content.pct).sort((a, b) => b - a))
  await expect(page.locator('#leaderboard-bars .bar-row[data-format="markdown"]')).toContainText('Pandoc Markdown')
  await page.locator('#sort').selectOption('exact')
  await page.locator('#scope').selectOption('all')
  const all = await page.locator('#leaderboard-bars .score').allTextContents()
  expect(all.slice(all.indexOf('n/a')).every(text => text === 'n/a')).toBe(true)
})
test('Carve bridge rows are ranked with a badge and stay out of the medians', async ({ page }) => {
  test.skip(!carveRows.length, 'Carve lane not measured')
  await ready(page)
  for (const name of carveRows) {
    const row = page.locator(`#leaderboard-bars .bar-row[data-format="${name}"]`)
    await expect(row).toHaveClass(/is-carve/)
    await expect(row.locator('.carve-badge')).toHaveText('Carve')
    await expect(row.locator('.score')).toHaveText(`${data.rows[name].exact}/${data.probes.length}`)
  }
  await expect(page.locator('#severity-bars .is-carve')).toHaveCount(carveRows.length)
  await expect(page.locator('#carve-note')).toBeVisible()
  // A development build is named once, also after the ranking is drawn again.
  await page.locator('#sort').selectOption('name')
  await expect(page.locator('#carve-note a')).toHaveCount(data.carve.bridgeRevision ? 1 : 0)
})
test('each Carve measurement names its own development build', async ({ page }) => {
  const mixed = structuredClone(data)
  mixed.carve.bridgeRevision = null
  mixed.carve_rt.bridgeRevision = 'abcdef0123456789'
  await page.route('**/data/site.json', route => route.fulfill({ json: mixed }))
  await ready(page)
  await expect(page.locator('#carve-note a')).toHaveCount(0)
  await expect(page.locator('#carve-mode a')).toHaveText('abcdef012345')
})
test('explorer filters and deep-linked AST detail', async ({ page }) => {
  await ready(page)
  await page.locator('#lane').selectOption('exact')
  await page.locator('#format-filter').fill('asciidoc')
  await page.locator('#probe-filter').fill('emph')
  await expect(page.locator('#matrix tbody button')).toHaveCount(1)
  await page.locator('#matrix tbody button').press('Enter')
  await expect(page.locator('#detail')).toBeVisible()
  await expect(page.locator('#rich-ast')).toContainText('Emph')
  await expect(page.locator('#degraded-ast')).toContainText('Str')
  expect(new URL(page.url()).searchParams.get('format')).toBe('asciidoc')
  await page.reload()
  await expect(page.locator('#detail')).toBeVisible()
  await expect(page.locator('#lane')).toHaveValue('exact')
  await expect(page.locator('#format-filter')).toHaveValue('asciidoc')
  await page.keyboard.press('Escape')
  await expect(page.locator('#detail')).toBeHidden()
})
test('unfiltered cell detail scrolls into view and shows metadata errors', async ({ page }) => {
  await ready(page)
  await page.locator('#lane').selectOption('meta')
  await page.locator('#matrix tbody button').first().click()
  await expect(page.locator('#detail')).toBeInViewport()
  const failed = Object.keys(data.lanes.meta.errors)[0]
  test.skip(!failed, 'no failed metadata conversion recorded')
  await page.locator('#format-filter').fill(failed)
  await page.locator('#matrix tbody button').first().click()
  await expect(page.locator('#detail-verdicts')).toContainText('metadata error:')
  await expect(page.locator('#detail-verdicts')).not.toContainText('metadata: lost')
})
test('Carve fixtures and warnings', async ({ page }) => {
  await ready(page)
  await expect(page.locator('#carve-grid tbody tr')).toHaveCount(Object.keys(data.carve_rt.fixtures).length)
  await page.getByRole('button', { name: 'admonition, bridge: exact', exact: true }).click()
  await expect(page.locator('#carve-evidence')).toContainText('bridge-specific')
})
test('format names are literal text', async ({ page }) => {
  const injected = structuredClone(data), name = '<img src=x onerror="window.pwned=1">'
  injected.rows[name] = injected.rows.asciidoc
  delete injected.rows.asciidoc
  for (const lane of Object.values(injected.lanes)) {
    if (lane.grid.asciidoc) { lane.grid[name] = lane.grid.asciidoc; delete lane.grid.asciidoc }
  }
  await page.route('**/data/site.json', route => route.fulfill({ json: injected }))
  await ready(page)
  await expect(page.locator('#leaderboard-bars')).toContainText(name)
  expect(await page.evaluate(() => window.pwned)).toBeUndefined()
  await expect(page.locator('#leaderboard-bars img')).toHaveCount(0)
})
test('fetch failure has an alert', async ({ page }) => {
  await page.route('**/data/site.json', route => route.fulfill({ status: 503, body: 'Unavailable' }))
  await page.goto('/')
  await expect(page.locator('#load-error')).toBeVisible()
  await expect(page.locator('#load-error')).toContainText('Could not load')
})
test('page has no horizontal overflow', async ({ page }) => {
  await ready(page)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.locator('#scope').selectOption('all')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})
test('one history point and optional Carve sections', async ({ page }) => {
  const single = structuredClone(data)
  single.history = single.history.slice(0, 1)
  single.carve = { measured: false }; single.carve_rt = { measured: false }
  delete single.lanes.carve
  await page.route('**/data/site.json', route => route.fulfill({ json: single }))
  await ready(page)
  await expect(page.locator('#trend-chart circle')).toHaveCount(4)
  await expect(page.locator('#carve-content')).toContainText('not measured in this run')
  await expect(page.locator('#explorer')).toContainText('Carve bridge: not measured in this run')
})
test('compact heatmaps, aligned severity columns and provenance', async ({ page }) => {
  await ready(page)
  for (const selector of ['#matrix tbody button', '#carve-grid tbody button']) {
    const cell = page.locator(selector).first()
    expect([...await cell.textContent()]).toHaveLength(1)
    expect(await cell.getAttribute('title')).toBe(await cell.getAttribute('aria-label'))
    const box = await cell.boundingBox()
    expect(box.width).toBe(24)
    expect(box.height).toBe(24)
  }
  const headings = page.locator('.severity-heading > span')
  const bars = page.locator('#severity-bars .severity-row').first().locator('> *')
  for (let i = 1; i < 4; i++) {
    expect((await headings.nth(i).boundingBox()).x).toBe((await bars.nth(i).boundingBox()).x)
  }
  await expect(page.locator('#run-strip time')).toHaveAttribute('datetime', data.run.date)
  await expect(page.locator('#run-strip time')).toHaveText(new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(new Date(data.run.date)).replace('Sept', 'Sep') + ' UTC')
  await expect(page.locator('[data-format="native"] .reference-badge')).toHaveText('reference')
  await expect(page.locator('header nav a[href="#carve"]')).toBeVisible()
  await expect(page.locator('header nav a[href="#trend"]')).toBeVisible()
})
test('trend labels each date once and uses an HTML legend', async ({ page }) => {
  await ready(page)
  const dates = await page.locator('#trend-chart svg text').allTextContents()
  const dateLabels = dates.filter(label => /^\d{4}-\d{2}-\d{2}$/.test(label))
  expect(new Set(dateLabels).size).toBe(dateLabels.length)
  await expect(page.locator('#trend-legend span')).toHaveCount(4)
  for (const point of await page.locator('#trend-chart circle title').allTextContents()) expect(point).toContain('pandoc')
})
test('Carve lane cells and filter use the verdicts the bridge records', async ({ page }) => {
  test.skip(!data.carve.measured, 'Carve lane not measured')
  await ready(page)
  await page.locator('#lane').selectOption('carve')
  await expect(page.locator('#cell-legend')).toContainText('diff')
  await expect(page.locator('#cell-legend')).not.toContainText('canonical')
  await page.locator('#verdict-filter').selectOption('diff')
  const expected = Object.values(data.lanes.carve.grid).flatMap(row => Object.values(row)).filter(v => v === 'diff').length
  await expect(page.locator('#matrix tbody button')).toHaveCount(expected)
  await expect(page.locator('#matrix tbody button').first()).toHaveClass(/tone-near/)
})
test('a build that misnames itself is flagged', async ({ page }) => {
  const stale = structuredClone(data)
  stale.run.pandoc.source = { run: '1', date: '2026-12-20', names_itself: '2026-12-01', stale_banner: true }
  await page.route('**/data/site.json', route => route.fulfill({ json: stale }))
  await ready(page)
  await expect(page.locator('#stale-banner')).toContainText('calls itself 2026-12-01, but came from a run created 2026-12-20')
})
test('a settled build shows no identity warning', async ({ page }) => {
  await ready(page)
  await expect(page.locator('#stale-banner')).toBeHidden()
})
