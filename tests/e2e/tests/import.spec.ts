import { resolve } from 'node:path';
import { adminState, deleteNoCopyBooks, expect, importNoCopyBooks, NO_COPY_TITLES, openTab, tabUrl, test } from './helpers';

/** A small Goodreads export, for a dry run that does not change the library. */
const CSV = resolve(__dirname, '../seed/goodreads_sample.csv');

test.describe('Import', { tag: '@responsive' }, () => {
  test('a dry run of a Goodreads file shows the preview and changes nothing', async ({ page }) => {
    const before = await adminState();
    const tab = await openTab(page, '/import');
    const dialog = tab.locator('.hkl-dialog');
    await expect(dialog.locator('#hkl-import-title')).toHaveText('Import books');
    await dialog.locator('[data-k="im-file"]').setInputFiles(CSV);
    await expect(dialog.locator('.hkl-file')).toContainText('goodreads_sample.csv · 6 rows');
    await expect(dialog.locator('.hkl-eyebrow').filter({ hasText: 'Preview' })).toBeVisible({ timeout: 30_000 });
    await expect(dialog.locator('.hkl-chips')).toContainText('Already in the library: 2');
    await expect(dialog.locator('.hkl-chips')).toContainText('New books: 4');
    await expect(dialog.locator('[data-k="import-run"]')).toHaveText('Import 6 rows');
    await dialog.locator('.hkl-details summary').click();
    await expect(dialog.locator('.hkl-details tr').filter({ hasText: 'Piranesi' })).toContainText('In the library');
    const after = await adminState();
    expect(after.books.length).toBe(before.books.length);
    await dialog.locator('[data-k="import-cancel"]').click();
    await expect(page).toHaveURL(/\/home-keeper\/library\/books$/);
  });

  test.describe('of books with no copy', () => {
    test.beforeEach(deleteNoCopyBooks);
    test.afterEach(deleteNoCopyBooks);

    test('shows the imported books, and the Books page never hides them in silence', async ({ page }) => {
      const before = (await adminState()).books;
      const owned = before.filter((b: { owned: boolean }) => b.owned).length;
      const tab = await openTab(page, '/import');
      await importNoCopyBooks(tab);
      await expect(tab.locator('[data-k="import-no-copy"]')).toHaveText('4 books are not marked as owned. Select Show books to see them.');
      await tab.locator('[data-k="import-show"]').click();
      await expect(page).toHaveURL(tabUrl('/books;owned=all;sort=added'));
      await expect(tab.locator('.hkl-dialog')).toHaveCount(0);
      // The new books come first.
      await expect(tab.locator('.hkl-tile')).toHaveCount(before.length + 4);
      const first = await tab.locator('.hkl-tile-title').evaluateAll((els) => els.slice(0, 4).map((el) => el.textContent));
      expect([...first].sort()).toEqual([...NO_COPY_TITLES].sort());

      // The page with no filter in the address shows the owned books, and says what it hides.
      await openTab(page, '/books');
      await expect(tab.locator('.hkl-tile')).toHaveCount(owned);
      const hidden = tab.locator('[data-k="hidden-books"]');
      await expect(hidden).toContainText(`${before.length + 4 - owned} books that are not marked as owned are hidden.`);
      await hidden.locator('a').click();
      await expect(page).toHaveURL(tabUrl('/books;owned=all'));
      await expect(tab.locator('.hkl-tile')).toHaveCount(before.length + 4);
      await expect(hidden).toHaveCount(0);

      // An empty list says it too, and the link keeps the search.
      await openTab(page, `/books;q=${encodeURIComponent(NO_COPY_TITLES[2])}`);
      await expect(tab.locator('.hkl-empty')).toBeVisible();
      await expect(hidden).toContainText('1 book that is not marked as owned is hidden.');
      await hidden.locator('a').click();
      await expect(tab.locator('.hkl-tile-title')).toHaveText([NO_COPY_TITLES[2]]);
    });
  });
});
