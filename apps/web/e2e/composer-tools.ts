import type { Page } from '@playwright/test'

/** Opens the composer's 「+」 menu and picks `item` from it, or from 「더 보기」. */
export async function openTool(page: Page, item: string | RegExp) {
  await page.getByRole('button', { name: '도구', exact: true }).click()
  await page.getByRole('menuitem').first().waitFor()
  const row = page.getByRole('menuitem', { name: item })
  if ((await row.count()) === 0) await page.getByRole('menuitem', { name: '더 보기' }).click()
  await row.click()
}

/** Sets web search through 「+」 › 웹 검색. */
export async function setWebSearch(page: Page, mode: '자동' | '항상' | '끔') {
  await openTool(page, /^웹 검색/)
  await page.getByRole('menuitemradio', { name: new RegExp(`^${mode}`) }).click()
}

/** The rows the composer's 「+」 menu offers (by accessible name), those of 「더 보기」 in its place;
 *  the menu is closed again. */
export async function toolNames(page: Page): Promise<string[]> {
  const plus = page.getByRole('button', { name: '도구', exact: true })
  if ((await plus.count()) === 0) return []
  await plus.first().click()
  const menu = page.getByRole('menu', { name: '도구' })
  await menu.waitFor()
  const read = () => menu.getByRole('menuitem').evaluateAll((items) =>
    items.map((item) => item.getAttribute('aria-label') ?? item.textContent?.trim() ?? ''),
  )
  let names = await read()
  if (names.includes('더 보기')) {
    await menu.getByRole('menuitem', { name: '더 보기' }).click()
    const more = (await read()).filter((name) => name !== '뒤로')
    names = names.flatMap((name) => (name === '더 보기' ? more : [name]))
  }
  await page.keyboard.press('Escape')
  await menu.waitFor({ state: 'detached' })
  return names
}
