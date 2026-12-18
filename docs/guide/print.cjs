// Optional authoring check and PDF export via the visualization skill's own Chromium.
const {join} = require('node:path')
const {pathToFileURL} = require('node:url')
const assert = require('node:assert/strict')
const {chromium} = require(join(process.argv[2], 'node_modules/playwright'))

async function exportManual() {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({offline: true})
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    const url = pathToFileURL(join(__dirname, 'index.html'))
    await page.goto(url.href)
    await page.evaluate(() => document.fonts.ready)
    const frames = await page.locator('figure').evaluateAll(items => items.map(item => item.id))
    const staticPage = await browser.newPage({offline: true, javaScriptEnabled: false, viewport: {width: 320, height: 800}})
    await staticPage.goto(url.href)
    assert.equal(await staticPage.locator('figure:visible').count(), frames.length)
    assert.equal(await staticPage.locator('.zoom:visible').count(), 0)
    await staticPage.close()
    for (const width of [320, 1200]) {
      await page.setViewportSize({width, height: 800})
      for (const id of frames) {
        assert.equal(await page.locator('figure:visible').getAttribute('id'), id)
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), id)
        if (width === 320) {
          assert(await page.locator('.zoom:visible span').isVisible(), id)
          await page.locator('.zoom:visible').press('Enter')
          assert(await page.locator('.pan:focus').evaluate(pane => {
            const [x, y] = document.querySelector('figure:not([hidden]) .art').dataset.detail.split(' ').map(Number)
            const svg = pane.querySelector('svg')
            const scale = svg.clientWidth / svg.viewBox.baseVal.width
            const detailX = x * scale - pane.scrollLeft
            const detailY = y * scale - pane.scrollTop
            return detailX >= 0 && detailX <= pane.clientWidth && detailY >= 0 && detailY <= pane.clientHeight &&
                   [...svg.querySelectorAll('text')].every(label => parseFloat(getComputedStyle(label).fontSize) * scale >= 16)
          }), id)
          await page.keyboard.press('Escape')
          await page.locator('figure:visible .art > svg').waitFor()
          assert(await page.locator('.zoom:focus').isVisible(), id)
        }
        await page.locator('#next').click()
      }
    }
    await page.locator('a[href="#dns"]').click()
    await page.locator('figure:visible .art > svg').click()
    assert(await page.locator('dialog[open]').isVisible())
    await page.keyboard.press('Escape')
    await page.locator('figure:visible .art > svg').waitFor()
    await page.keyboard.press('ArrowRight')
    assert.equal(new URL(page.url()).hash, '#dns-2')
    await page.locator('.skip').press('Enter')
    assert.equal(await page.locator('h2:focus').getAttribute('id'), 'title-dns')
    assert.equal(await page.locator('figure:visible').getAttribute('id'), 'dns-2')
    assert.equal(new URL(page.url()).hash, '#dns-2')
    await page.goBack()
    await page.locator('#dns-1').waitFor()
    await page.locator('a[href="#check"]').click()
    await page.locator('#check summary').click()
    await page.locator('#space').fill('20')
    await page.locator('#age').fill('36')
    const verdict = () => page.innerText('#verdict')
    assert.match(await verdict(), /pass/)
    await page.locator('#space').press('ArrowLeft')
    await page.locator('#age').press('ArrowRight')
    await page.locator('#coverage').uncheck()
    assert.match(await verdict(), /below.*over.*misses/)
    await page.emulateMedia({media: 'print'})
    assert.equal(await page.locator('figure:visible').count(), frames.length)
    assert.equal(await page.locator('details:visible').count(), 0)
    assert.deepEqual(errors, [])
    await page.evaluate(() => { document.title = 'Home Pi · Illustrated household guide' })
    await page.pdf({path: join(__dirname, 'household.pdf'), tagged: true, outline: true,
                    preferCSSPageSize: true, printBackground: true})
  } finally {
    await browser.close()
  }
}

exportManual().catch(error => {
  console.error(error)
  process.exitCode = 1
})
