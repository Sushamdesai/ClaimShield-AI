import { expect, test } from '@playwright/test'
const scenarios = [
  { id: 'CS-1001', title: 'Legitimate Claim', level: 'Low' },
  { id: 'CS-1002', title: 'Inflated Claim', level: 'Medium' },
  { id: 'CS-1003', title: 'Fraud Ring', level: 'High' },
  { id: 'CS-1004', title: 'Suspicious Evidence', level: 'Critical' },
]
test.beforeEach(async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: /Demo Mode/ }).click()
  await expect(page.getByRole('heading', { name: 'Operations overview' })).toBeVisible({
    timeout: 180_000,
  })
})
for (const scenario of scenarios) {
  test(scenario.title + ' resolves to ' + scenario.level + ' risk', async ({ page }) => {
    await page.getByRole('link', { name: 'Claims register', exact: true }).first().click()
    await page.getByRole('searchbox', { name: 'Search claims' }).fill(scenario.id)
    await page.getByRole('link', { name: scenario.id, exact: true }).click()
    await page.getByRole('button', { name: 'Run analysis' }).click()
    await expect(page.getByText('Analysis complete. The claim file has been updated.')).toBeVisible(
      { timeout: 180_000 },
    )
    await page.getByRole('button', { name: 'Agent findings' }).click()
    await expect(page.locator('.risk-summary')).toContainText(scenario.level)
    await expect(page.locator('details.agent')).toHaveCount(9)
    await page.locator('details.agent summary').first().click()
    await expect(page.locator('details.agent[open]')).toContainText('Recommendation')
    await page.getByRole('button', { name: 'Timeline', exact: true }).click()
    await page.getByRole('button', { name: 'View saved analysis' }).first().click()
    const snapshot = page.getByRole('dialog')
    await expect(snapshot.locator('.risk-summary')).toContainText(scenario.level)
    await expect(snapshot.locator('details.agent')).toHaveCount(9)
    await snapshot.getByRole('button', { name: 'Close' }).click()
  })
}
test('claim intake, evidence, note, decision, and timeline', async ({ page }) => {
  await page.getByRole('link', { name: 'New claim' }).click()
  await page.getByLabel('Claimant name').fill('Playwright Customer')
  await page.getByLabel('Incident location').fill('Sacramento, CA')
  await page.getByLabel('Incident type').fill('Rear impact')
  await page.getByLabel('Claim amount (USD)').fill('1200')
  await page
    .getByLabel('Loss description')
    .fill('Vehicle was parked on the street when struck in its rear bumper.')
  await page.getByRole('button', { name: 'Create claim' }).click()
  await expect(page.getByRole('button', { name: 'Run analysis' })).toBeVisible()
  await page.getByRole('button', { name: 'Evidence', exact: true }).click()
  await page.getByLabel('Evidence file').setInputFiles({
    name: 'statement.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('Witness confirms a parked vehicle with minor rear bumper damage.'),
  })
  await page.getByRole('button', { name: /statement.txt/ }).click()
  await expect(page.getByRole('dialog')).toContainText('Witness confirms')
  await page.getByRole('button', { name: 'Close', exact: true }).click()
  await page.getByRole('button', { name: 'Investigation', exact: true }).click()
  await page.getByLabel('Investigation note').fill('Witness statement reviewed for continuity.')
  await page.getByRole('button', { name: 'Save note' }).click()
  await expect(page.locator('.note')).toContainText('Witness statement reviewed')
  await page.getByLabel('Decision', { exact: true }).selectOption('Approve')
  await page
    .getByLabel('Decision rationale')
    .fill('The witness statement supports the reported incident.')
  await page.getByRole('button', { name: 'Record decision' }).click()
  await expect(page.locator('.file-meta')).toContainText('Closed')
  await page.getByRole('button', { name: 'Timeline', exact: true }).click()
  await expect(page.locator('.timeline')).toContainText(
    'The witness statement supports the reported incident.',
  )
})
test('network exploration and claim semantic retrieval', async ({ page }) => {
  await page.goto('/network?claim=CS-1003')
  await expect(page.getByRole('heading', { name: 'Relationship explorer' })).toBeVisible()
  const node = page.locator('.node-list button[aria-pressed=false]').first()
  await node.click()
  await expect(page.locator('.node-list button[aria-pressed=true]')).toHaveCount(1)
  await page.goto('/claims/CS-1003')
  await page.getByLabel('Search claim knowledge').fill('repair shop')
  await page.getByRole('button', { name: 'Search file' }).click()
  await expect(page.locator('.results li').first()).toBeVisible()
})

test('image evidence opens with its recorded assessment', async ({ page }) => {
  await page.goto('/claims/CS-1001?tab=evidence')
  await page.getByRole('button', { name: /scratch\.jpg/i }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('img')).toBeVisible()
  await expect(dialog.getByRole('heading', { name: 'Image assessment' })).toBeVisible()
  await expect(dialog).toContainText('confidence')
  await dialog.getByRole('button', { name: 'Close' }).click()
  await expect(dialog).toHaveCount(0)
})

test('mobile navigation and scrollable register', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: 'Open navigation' }).click()
  await page.getByRole('link', { name: 'Claims register' }).first().click()
  await expect(page.getByRole('heading', { name: 'Claims register' })).toBeVisible()
  await page.getByRole('searchbox', { name: 'Search claims' }).fill('CS-1002')
  await expect(page.getByRole('link', { name: 'CS-1002', exact: true })).toBeVisible()
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1),
  ).toBe(true)
})

test('guided first notice collects a loss, reviews edits, then files the claim', async ({
  page,
}) => {
  const writes: string[] = []
  page.on('request', (req) => {
    if (req.method() === 'POST' && new URL(req.url()).pathname === '/api/claims')
      writes.push(req.postData() || '')
  })
  await page.getByRole('link', { name: 'New claim' }).click()
  await page.getByRole('button', { name: 'Guided intake' }).click()
  const answers: Record<string, string> = {
    description: 'My parked car was struck on the rear bumper.',
    claimant: 'Jordan Reed',
    incident_type: 'Collision',
    location: 'Sacramento',
    amount: '2450',
    injury: 'No',
  }
  let message = answers.description
  for (let i = 0; i < 8; i++) {
    await page.getByRole('textbox', { name: /Describe the incident|Your answer/ }).fill(message)
    const [response] = await Promise.all([
      page.waitForResponse(
        (r) =>
          r.request().method() === 'POST' &&
          new URL(r.url()).pathname === '/api/claims/intake/turn',
      ),
      page.getByRole('button', { name: 'Send answer' }).click(),
    ])
    expect(response.ok()).toBe(true)
    const turn = await response.json()
    await expect(page.getByRole('log')).toContainText(turn.question)
    if (turn.ready) break
    expect(answers).toHaveProperty(turn.field)
    message = answers[turn.field]
  }
  await page.getByRole('button', { name: 'Review claim details' }).click()
  const amount = page.getByLabel('Claim amount (USD)')
  await amount.fill('2600')
  expect(writes).toHaveLength(0)
  await page.getByRole('button', { name: 'Confirm and create claim' }).click()
  await expect(page.getByRole('button', { name: 'Run analysis' })).toBeVisible()
  expect(writes).toHaveLength(1)
  expect(JSON.parse(writes[0])).toMatchObject({ amount: 2600, injury: false })
  await expect(page.getByText('$2,600', { exact: true })).toBeVisible()
})
