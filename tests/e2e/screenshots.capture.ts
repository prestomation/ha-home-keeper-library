/**
 * The screenshots of the Library tab and the card, for docs/images/ and the PR.
 *
 *   KEEP_UP=1 NO_TESTS=1 bash ci/e2e-up.sh
 *   cd tests/e2e && SHOT_DIR=../../docs/images npx playwright test --config=screenshots.config.ts
 *
 * Desktop shots are 1280 px wide and phone shots 390 px wide (`viewports.ts`). The
 * phone shots come last, in 1 `setViewportSize(PHONE)` block, and have `-mobile` in
 * the name. The capture puts the seed back: it deletes the books that the scan adds.
 * A spec under tests/ asserts on each surface here.
 */
import { expect, test, type Locator, type Page } from '@playwright/test';
import { readdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { library } from './ha-ws';
import { adminState, bookByTitle, deleteNoCopyBooks, fakeCamera, importNoCopyBooks, libraryTab, noServiceWorker, openCard, openTab } from './tests/helpers';
import { PHONE } from './viewports';

const SHOT_DIR = resolve(__dirname, process.env.SHOT_DIR || '../../docs/images');
const DESKTOP_SHOT = { width: 1280, height: 900 };
const SCAN_ISBNS = ['9780553418606', '9780441478125', '9781250313188'];
/** The scanned books that are not in the seed. The 2nd ISBN is a seeded book. */
const NEW_ISBNS = [SCAN_ISBNS[0], SCAN_ISBNS[2]];
/** The fixture Open Library does not have the 3rd ISBN, so the scan asks for this title. */
const MISS_TITLE = 'Field Notes on Moss';
/** The fixture Open Library has no edition with this ISBN, but has a work with this title. */
const MATCH_ISBN = '9781935788225';
const MATCH_TITLE = 'The Hollow Orchard';

async function shot(page: Page, name: string): Promise<void> {
  // Let the covers and the fonts settle, and move the pointer out of the way.
  await page.mouse.move(0, 0);
  await page.waitForTimeout(600);
  await page.screenshot({ path: resolve(SHOT_DIR, `${name}.png`) });
}

/** A screenshot from the top of the page to a little below *el*. */
async function shotTo(page: Page, el: Locator, name: string): Promise<void> {
  await page.mouse.move(0, 0);
  await page.waitForTimeout(600);
  const box = await el.boundingBox();
  const view = page.viewportSize();
  if (!box || !view) throw new Error(`no box for ${name}`);
  const height = Math.min(view.height, Math.ceil(box.y + box.height + 16));
  await page.screenshot({ path: resolve(SHOT_DIR, `${name}.png`), clip: { x: 0, y: 0, width: view.width, height } });
}

async function coversLoaded(page: Page): Promise<void> {
  const tab = libraryTab(page);
  await expect
    .poll(() =>
      tab.evaluate((el) =>
        [...(el.shadowRoot?.querySelectorAll<HTMLImageElement>('.hkl-cover img') ?? [])]
          // A lazy image below the fold does not load; only the ones on screen count.
          .filter((img) => {
            const box = img.getBoundingClientRect();
            return box.bottom > 0 && box.top < window.innerHeight;
          })
          .every((img) => img.complete && img.naturalWidth > 0),
      ),
    )
    .toBe(true);
}

async function deleteScanned(): Promise<void> {
  const state = await adminState();
  for (const book of state.books) {
    if ([...NEW_ISBNS, MATCH_ISBN].includes(book.isbn13)) {
      await library('delete_book', { book_id: book.id });
    }
  }
}

/**
 * Scan the 3 ISBNs into Shelf 3. Open Library does not have the 3rd one, so the
 * title sheet opens: shoot it as *missShot*, and with its details open as
 * *detailsShot*. Then give the title, so the scan goes on.
 */
async function scanSession(page: Page, missShot: string, detailsShot?: string): Promise<void> {
  const state = await adminState();
  const office = state.rooms.find((r: { name: string }) => r.name === 'Office');
  const tall = state.bookcases.find((c: { room_id: string }) => c.room_id === office.id);
  const shelf = state.shelves.find((s: { bookcase_id: string; name: string }) => s.bookcase_id === tall.id && s.name === 'Shelf 3');
  const tab = await openTab(page, `/scan;shelf=${shelf.id}`);
  await tab.locator('[data-k="m-manual"]').check();
  await expect(tab.locator('[data-k="m-manual"]')).toBeChecked();
  await tab.locator('[data-k="scan-start"]').click();
  for (const isbn of SCAN_ISBNS) {
    await tab.locator('[data-k="isbn-input"]').fill(isbn);
    await tab.locator('[data-k="isbn-add"]').click();
    // Each lookup reads Open Library 1 request a second, so wait for it to end.
    await expect(tab.locator('.hkl-result').filter({ hasText: 'Searching Open Library' })).toHaveCount(0, { timeout: 30_000 });
  }
  const sheet = tab.locator('.hkl-dialog.sheet');
  await expect(sheet).toBeVisible();
  await expect(sheet.locator('[data-k="d-submit"]')).toBeDisabled();
  await shot(page, missShot);
  await sheet.locator('[name="title"]').fill(MISS_TITLE);
  if (detailsShot) {
    await sheet.locator('[data-k="d-more-toggle"]').click();
    await sheet.locator('[name="authors"]').fill('A. Hollins');
    await sheet.locator('[name="published"]').fill('2004');
    await shot(page, detailsShot);
  }
  await sheet.locator('[data-k="d-submit"]').click();
  await expect(sheet).toHaveCount(0);
  await expect(tab.locator('.hkl-result')).toHaveCount(3);
  await expect(tab.locator('.hkl-result').filter({ hasText: MISS_TITLE })).toBeVisible();
}

/** Scan a book with no edition on Open Library, give its title, and shoot the match as *name*. */
async function matchSession(page: Page, name: string): Promise<void> {
  const tab = await openTab(page, '/scan');
  await tab.locator('[data-k="m-manual"]').check();
  await tab.locator('[data-k="scan-start"]').click();
  await tab.locator('[data-k="isbn-input"]').fill(MATCH_ISBN);
  await tab.locator('[data-k="isbn-add"]').click();
  const sheet = tab.locator('.hkl-dialog.sheet');
  await expect(sheet).toBeVisible({ timeout: 30_000 });
  await sheet.locator('[name="title"]').fill(MATCH_TITLE);
  await sheet.locator('[data-k="d-submit"]').click();
  const match = tab.locator('.hkl-dialog');
  await expect(match.locator('h2')).toHaveText('Found on Open Library', { timeout: 30_000 });
  await expect(match.locator('[data-k="d-match-by"]')).toContainText('June Calder');
  await shot(page, name);
  await match.locator('[data-k="d-cancel"]').click();
  await expect(match).toHaveCount(0);
}

/** Open the Lend dialog of a book with a copy to lend, type a note, and submit with no borrower. */
async function openLendError(page: Page): Promise<void> {
  const state = await adminState();
  const lent = new Set(state.loans.filter((l: any) => !l.returned).map((l: any) => l.copy_id));
  const copy = state.copies.find((c: any) => !lent.has(c.id) && c.format !== 'ebook' && c.format !== 'audiobook');
  if (!copy) throw new Error('no copy to lend in the seed');
  const tab = await openTab(page, `/books/${copy.book_id}`);
  await coversLoaded(page);
  await tab.locator('[data-k="lend"]').click();
  const dialog = tab.locator('.hkl-dialog');
  await dialog.locator('[name="note"]').fill('Back by the trip');
  await dialog.locator('[data-k="d-submit"]').click();
  await expect(dialog.locator('.hkl-error')).toBeVisible();
}

/** The edit dialog of a copy, with a price that is no number. */
async function openPriceError(page: Page): Promise<void> {
  const copy = (await adminState()).copies.find((c: any) => c.price != null);
  if (!copy) throw new Error('no copy with a price in the seed');
  const tab = await openTab(page, `/books/${copy.book_id}`);
  await coversLoaded(page);
  await tab.locator(`[data-k="ec-${copy.id}"]`).click();
  const dialog = tab.locator('.hkl-dialog');
  await dialog.locator('[name="price"]').fill('12 EUR');
  await dialog.locator('[data-k="d-submit"]').click();
  await expect(dialog.locator('.hkl-field-error')).toBeVisible();
}

/** The Open Library account card in Settings, scrolled into view. */
async function openLibraryCard(page: Page): Promise<Locator> {
  const tab = await openTab(page, '/settings');
  const card = tab.locator('[data-k="ol-card"]');
  await card.scrollIntoViewIfNeeded();
  return card;
}

/** Connect the fixture account of tests/e2e/seed/openlibrary/server.py. */
async function connectOpenLibrary(page: Page): Promise<void> {
  const card = await openLibraryCard(page);
  if (await card.locator('[data-k="ol-connected"]').count()) return;
  await card.locator('[data-k="ol-access"]').fill('E2E-ACCESS');
  await card.locator('[data-k="ol-secret"]').fill('E2E-SECRET');
  await card.locator('[data-k="ol-connect-save"]').click();
  await expect(card.locator('[data-k="ol-connected"]')).toBeVisible();
}

/** Open the send dialog of a book that Open Library does not have. Shoot the banner first. */
async function openSendDialog(page: Page, bannerShot: string): Promise<void> {
  const rice = await bookByTitle('Every Grain of Rice');
  const tab = await openTab(page, `/books/${rice.id}`);
  await coversLoaded(page);
  const banner = tab.locator('[data-k="ol-banner"]');
  await expect(banner).toBeVisible();
  await banner.scrollIntoViewIfNeeded();
  await shot(page, bannerShot);
  await tab.locator('[data-k="ol-banner-send"]').click();
  await expect(tab.locator('.hkl-dialog [data-k="d-send-isbn"]')).toBeChecked();
}

/** Open a confirmation with *open*, shoot it as *name*, and close it with Cancel. The data stays. */
async function confirmShot(page: Page, name: string, open: () => Promise<void>): Promise<void> {
  const scrim = libraryTab(page).locator('.hkl-confirm-scrim');
  await open();
  await expect(scrim).toBeVisible();
  await expect(scrim.locator('[role="alertdialog"]')).toBeVisible();
  await shot(page, name);
  await scrim.locator('[data-k="confirm-cancel"]').click();
  await expect(scrim).toHaveCount(0);
}

/** A seeded book with an Open Library cover, and a cover file to upload over it. */
async function bookWithOlCover(): Promise<Record<string, any>> {
  const state = await adminState();
  const book = state.books.find((b: any) => b.cover?.kind === 'openlibrary' && b.catalogs?.openlibrary?.cover_id);
  if (!book) throw new Error('no book with an Open Library cover in the seed');
  return book;
}

/** Every confirmation of the tab, shot at the current width. Each one is cancelled. */
async function confirmShots(page: Page, width: 'desktop' | 'mobile'): Promise<void> {
  const book = await bookWithOlCover();
  let tab = await openTab(page, `/books/${book.id}`);
  await coversLoaded(page);
  // The swap asks only if a cover that the user added would go, so add one first.
  const cover = resolve(__dirname, 'seed/covers', readdirSync(resolve(__dirname, 'seed/covers'))[0]);
  await tab.locator('[data-k="cover-file"]').setInputFiles(cover);
  await expect(tab.locator('.hkl-cover-badge')).toHaveCount(1, { timeout: 30_000 });
  await confirmShot(page, `confirm-book-${width}`, () => tab.locator('[data-k="delete-book"]').click());
  await confirmShot(page, `confirm-copy-${width}`, () => tab.locator('[data-act="delete-copy"]').first().click());
  await confirmShot(page, `confirm-cover-${width}`, () => tab.locator('[data-k="use-ol"]').click());
  await confirmShot(page, `confirm-cover-photo-${width}`, () => tab.locator('[data-k="cover-file"]').setInputFiles(cover));

  tab = await openTab(page, '/shelves');
  await confirmShot(page, `confirm-shelf-${width}`, () => tab.locator('[data-act="delete-shelf"]').first().click());
  await confirmShot(page, `confirm-bookcase-${width}`, () => tab.locator('[data-act="delete-bookcase"]').first().click());
  await confirmShot(page, `confirm-room-${width}`, () => tab.locator('[data-act="delete-room"]').first().click());

  tab = await openTab(page, '/loans;tab=returned');
  await confirmShot(page, `confirm-loan-${width}`, () => tab.locator('[data-act="delete-loan"]').first().click());

  tab = await openTab(page, '/wishlist');
  await confirmShot(page, `confirm-wishlist-${width}`, () => tab.locator('[data-act="wish-remove"]').first().click());

  tab = await openTab(page, '/import');
  await tab.locator('[data-k="im-file"]').setInputFiles(resolve(__dirname, 'seed/goodreads_sample.csv'));
  await expect(tab.locator('[data-k="import-run"]')).toHaveText('Import 6 rows', { timeout: 30_000 });
  await confirmShot(page, `confirm-import-${width}`, () => tab.locator('[data-k="import-run"]').click());

  await connectOpenLibrary(page);
  tab = libraryTab(page);
  await confirmShot(page, `confirm-disconnect-${width}`, () => tab.locator('[data-k="ol-disconnect"]').click());

  // A scan with no match: the title sheet has Remove this scan.
  tab = await openTab(page, '/scan');
  await tab.locator('[data-k="m-manual"]').check();
  await tab.locator('[data-k="scan-start"]').click();
  await tab.locator('[data-k="isbn-input"]').fill(SCAN_ISBNS[2]);
  await tab.locator('[data-k="isbn-add"]').click();
  const sheet = tab.locator('.hkl-dialog.sheet');
  await expect(sheet).toBeVisible({ timeout: 30_000 });
  await confirmShot(page, `confirm-scan-${width}`, () => sheet.locator('[data-k="d-remove"]').click());
  await deleteScanned();
}

/** The Import dialog with the preview of the sample Goodreads file, then the result of an import. */
async function importShots(page: Page, width: 'desktop' | 'mobile'): Promise<void> {
  const tab = await openTab(page, '/import');
  await tab.locator('[data-k="im-file"]').setInputFiles(resolve(__dirname, 'seed/goodreads_sample.csv'));
  await expect(tab.locator('.hkl-dialog .hkl-chips')).toContainText('New books', { timeout: 30_000 });
  if (width === 'desktop') await tab.locator('.hkl-details summary').click();
  await tab.locator('[data-k="import-no-copy"]').scrollIntoViewIfNeeded();
  await shot(page, `import-${width}`);
  await importNoCopyBooks(tab);
  // The toast covers the buttons at phone width, so wait until it is gone.
  await page.waitForTimeout(6_000);
  await tab.locator('[data-k="import-show"]').scrollIntoViewIfNeeded();
  await shot(page, `import-result-${width}`);
  await deleteNoCopyBooks();
}

test.describe.configure({ mode: 'serial' });

test('capture the Library screenshots', async ({ page, browser }) => {
  test.setTimeout(300_000);
  await noServiceWorker(page.context());
  await deleteScanned();
  await deleteNoCopyBooks();
  await page.setViewportSize(DESKTOP_SHOT);

  // Books grid.
  await openTab(page, '/books');
  await coversLoaded(page);
  await shot(page, 'books-desktop');

  // Book detail: a custom cover, a loan with its task, shared notes in Markdown. The
  // window is tall enough to show the notes.
  await page.setViewportSize({ width: 1280, height: 1400 });
  const left = await bookByTitle('The Left Hand of Darkness');
  let tab = await openTab(page, `/books/${left.id}`);
  await expect(tab.locator('ha-markdown strong')).toHaveText('Oct 2026');
  await coversLoaded(page);
  await shot(page, 'book-detail-desktop');

  // The Lend dialog after an error: the error line shows and the typed text stays.
  await page.setViewportSize(DESKTOP_SHOT);
  await openLendError(page);
  await shot(page, 'dialog-error-desktop');
  await openPriceError(page);
  await shot(page, 'price-error-desktop');

  // Rooms and shelves.
  await openTab(page, '/shelves');
  await shot(page, 'shelves-desktop');

  // Loans.
  tab = await openTab(page, '/loans');
  await expect(tab.locator('a.hkl-task').first()).toBeVisible({ timeout: 30_000 });
  await coversLoaded(page);
  await shot(page, 'loans-desktop');

  // Wishlist.
  tab = await openTab(page, '/wishlist');
  await expect(tab.locator('.hkl-todo').first()).toContainText('Alex books');
  await coversLoaded(page);
  await shot(page, 'wishlist-desktop');

  // Import: the preview and the result.
  await importShots(page, 'desktop');

  // Settings.
  tab = await openTab(page, '/settings');
  await expect(tab.locator('[data-k="currency"]')).toHaveValue('EUR');
  await shot(page, 'settings-desktop');

  // Open Library: the account card, the list of books that it does not have,
  // and the send dialog of 1 of them.
  await library('disconnect_catalog');
  await openLibraryCard(page);
  await shot(page, 'settings-openlibrary-desktop');
  tab = await openTab(page, '/books;status=not_on_ol');
  await expect(tab.locator('.hkl-olrow')).toHaveCount(4);
  await coversLoaded(page);
  await shot(page, 'openlibrary-list-desktop');
  await connectOpenLibrary(page);
  await openSendDialog(page, 'openlibrary-banner-desktop');
  await shot(page, 'openlibrary-send-desktop');

  // A scanned book that Open Library does not have: the title sheet as a dialog.
  await scanSession(page, 'scan-miss-desktop');
  await deleteScanned();
  await matchSession(page, 'scan-match-desktop');
  await deleteScanned();

  // Every confirmation of the tab, at desktop width.
  await confirmShots(page, 'desktop');

  // The card on a dashboard, as Alex. The window is tall enough for the whole card.
  await page.setViewportSize({ width: 1280, height: 1500 });
  const card = await openCard(page);
  await expect(card.locator('.ring')).toBeVisible();
  await shotTo(page, card, 'card-desktop');

  // ── Phone ────────────────────────────────────────────────────────────────
  await page.setViewportSize(PHONE);
  await openTab(page, '/books');
  await coversLoaded(page);
  await shot(page, 'books-mobile');
  await importShots(page, 'mobile');

  await openTab(page, `/books/${left.id}`);
  await coversLoaded(page);
  await shot(page, 'book-detail-mobile');

  await openLendError(page);
  await shot(page, 'dialog-error-mobile');
  await openPriceError(page);
  await shot(page, 'price-error-mobile');

  await openTab(page, '/shelves');
  await shot(page, 'shelves-mobile');

  await openSendDialog(page, 'openlibrary-banner-mobile');
  await shot(page, 'openlibrary-send-mobile');
  tab = await openTab(page, '/books;status=not_on_ol');
  await expect(tab.locator('.hkl-olrow')).toHaveCount(4);
  await coversLoaded(page);
  await shot(page, 'openlibrary-list-mobile');
  await library('disconnect_catalog');
  await openLibraryCard(page);
  await shot(page, 'settings-openlibrary-mobile');

  tab = await openTab(page, '/loans');
  await expect(tab.locator('a.hkl-task').first()).toBeVisible({ timeout: 30_000 });
  await shot(page, 'loans-mobile');

  await scanSession(page, 'scan-miss-mobile', 'scan-miss-details-mobile');
  await shot(page, 'scan-mobile');
  // Skip the duplicate, so the seed keeps its copies.
  await libraryTab(page).locator('.hkl-result.dup').getByRole('button', { name: 'Skip' }).click();
  await expect(libraryTab(page).locator('.hkl-result.dup')).toHaveCount(0);
  await libraryTab(page).locator('[data-k="scan-done"]').click();
  await expect(libraryTab(page).locator('.hkl-scan-head')).toContainText('Scan summary');
  await shot(page, 'scan-summary-mobile');
  await deleteScanned();
  await matchSession(page, 'scan-match-mobile');
  await deleteScanned();

  // Every confirmation of the tab, at phone width.
  await confirmShots(page, 'mobile');

  // The setup step on a page that is not HTTPS: the camera is blocked.
  const http = await browser.newContext({ storageState: './.auth/state.json', viewport: PHONE });
  await noServiceWorker(http);
  await http.addInitScript(() => Object.defineProperty(window, 'isSecureContext', { value: false }));
  const httpPage = await http.newPage();
  const httpTab = await openTab(httpPage, '/scan');
  await expect(httpTab.locator('[data-k="m-https"]')).toBeVisible();
  await shot(httpPage, 'scan-https-mobile');
  await http.close();

  // The camera (a fake camera) with a stopped picture, and the camera debug view.
  const cam = await browser.newContext({ storageState: './.auth/state.json', viewport: PHONE });
  await noServiceWorker(cam);
  const camPage = await cam.newPage();
  await fakeCamera(camPage);
  let camTab = await openTab(camPage, '/scan');
  await camTab.locator('[data-k="scan-start"]').click();
  await expect(camTab.locator('[data-slot="video"] video')).toBeVisible();
  await camPage.evaluate(() => ((window as unknown as Record<string, unknown>).__hklRefusePlay = true));
  await camTab.locator('[data-slot="video"] video').evaluate((v: HTMLVideoElement) => v.pause());
  await expect(camTab.locator('[data-k="cam-restart"]')).toBeVisible();
  await shot(camPage, 'scan-camera-stopped-mobile');
  await camPage.evaluate(() => ((window as unknown as Record<string, unknown>).__hklRefusePlay = false));
  camTab = await openTab(camPage, '/scan;debug=1');
  await camTab.locator('[data-k="scan-start"]').click();
  await expect(camTab.locator('[data-k="cam-debug"]')).toContainText('video: paused=false');
  await shot(camPage, 'scan-camera-debug-mobile');
  await cam.close();

  // The card on a phone, as Sam (a user who is not an admin).
  const sam = await browser.newContext({ storageState: './.auth/sam.json', viewport: { width: PHONE.width, height: 1250 } });
  await noServiceWorker(sam);
  const samPage = await sam.newPage();
  const samCard = await openCard(samPage);
  await expect(samCard.locator('.head h2')).toHaveText('Library: Sam');
  await shotTo(samPage, samCard, 'card-mobile');
  await sam.close();
});
