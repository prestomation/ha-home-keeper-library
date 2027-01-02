import { adminState, bookByTitle, expect, libraryTab, openTab, restoreReading, tabUrl, test, trackErrors } from './helpers';

/**
 * The Library tab in the real Home Keeper panel: the tab bar, the book grid, the
 * search, the covers and the book detail. The data is the committed seed
 * (tests/e2e/seed/build_seed.py). A test that changes a reading row puts the seed
 * row back after.
 */
/** A book with a paper copy that is not lent, so the Lend dialog has a copy. */
async function lendableBook(): Promise<Record<string, any>> {
  const state = await adminState();
  const lent = new Set(state.loans.filter((l: any) => !l.returned).map((l: any) => l.copy_id));
  const copy = state.copies.find((c: any) => !lent.has(c.id) && c.format !== 'ebook' && c.format !== 'audiobook');
  if (!copy) throw new Error('no copy to lend in the seed');
  return state.books.find((b: any) => b.id === copy.book_id);
}

test.describe('Library tab', { tag: '@responsive' }, () => {
  test('Home Keeper shows the Library tab at /home-keeper/library', async ({ page }) => {
    const errors = trackErrors(page);
    const tab = await openTab(page);
    const panel = page.locator('home-keeper-panel');
    await expect(panel.locator('#tab-x-library[active]:visible, #mtab-x-library[aria-current="page"]:visible').first()).toBeVisible();
    await expect(tab.locator('[data-k="nav-books"]')).toHaveAttribute('aria-current', 'page');
    const state = await adminState();
    const owned = state.books.filter((b: { owned: boolean }) => b.owned).length;
    await expect(tab.locator('.hkl-tile')).toHaveCount(owned);
    await expect(tab.locator('[data-k="st-all"]')).toContainText(String(owned));
    expect(errors, errors.join('\n')).toEqual([]);
  });

  test('the search narrows the grid and goes into the URL', async ({ page }) => {
    const tab = await openTab(page);
    await tab.locator('[data-k="q"]').fill('le guin');
    await expect(page).toHaveURL(tabUrl('/books;q=le%20guin'));
    // The URL is a link: a reload opens the same search.
    await page.reload();
    await expect(tab.locator('[data-k="q"]')).toHaveValue('le guin');
    const state = await adminState();
    const leGuin = state.books.filter((b: { owned: boolean; authors: string[] }) => b.owned && b.authors.includes('Ursula K. Le Guin'));
    await expect(tab.locator('.hkl-tile')).toHaveCount(leGuin.length);
    await expect(tab.locator('.hkl-summary')).toContainText(`${leGuin.length} books`);
    await tab.locator('[data-k="clear"]').click();
    await expect(page).toHaveURL(/\/home-keeper\/library\/books$/);
  });

  test('a dialog error keeps the text that the user typed', async ({ page }) => {
    const book = await lendableBook();
    const tab = await openTab(page, `/books/${book.id}`);
    await tab.locator('[data-k="lend"]').click();
    const dialog = tab.locator('.hkl-dialog');
    await dialog.locator('[name="note"]').fill('Back by the trip');
    await dialog.locator('[data-k="d-submit"]').click();
    await expect(dialog.locator('.hkl-error')).toHaveText('Enter the book and the name of the person.');
    await expect(dialog.locator('[name="note"]')).toHaveValue('Back by the trip');
    await expect(dialog.locator('[data-k="d-submit"]')).toBeEnabled();
    await dialog.locator('[data-k="d-cancel"]').click();
    await expect(dialog).toHaveCount(0);
  });

  test('a price that is no number shows a message and keeps the old price', async ({ page }) => {
    const book = await lendableBook();
    const copy = (await adminState()).copies.find((c: { book_id: string }) => c.book_id === book.id);
    const tab = await openTab(page, `/books/${book.id}`);
    await tab.locator(`[data-k="ec-${copy.id}"]`).click();
    const dialog = tab.locator('.hkl-dialog');
    const price = dialog.locator('[name="price"]');
    await price.fill('$15');
    await dialog.locator('[data-k="d-submit"]').click();
    await expect(dialog.locator('.hkl-field-error')).toHaveText('Enter only a number, such as 1234.50.');
    await expect(price).toHaveValue('$15');
    await expect(price).toBeFocused();
    const box = await dialog.locator('.hkl-field-error').boundingBox();
    expect(box!.x + box!.width).toBeLessThanOrEqual(page.viewportSize()!.width);
    const after = (await adminState()).copies.find((c: { id: string }) => c.id === copy.id);
    expect(after.price).toBe(copy.price);
    await dialog.locator('[data-k="d-cancel"]').click();
  });

  test('a dialog does not save a date that is not complete', async ({ page }) => {
    const book = await lendableBook();
    const copyOf = async () => (await adminState()).copies.find((c: { book_id: string }) => c.book_id === book.id);
    const copy = await copyOf();
    const tab = await openTab(page, `/books/${book.id}`);
    const dialog = tab.locator('.hkl-dialog');
    const acquired = dialog.locator('[name="acquired"]');
    const edit = async (date: string) => {
      await tab.locator(`[data-k="ec-${copy.id}"]`).click();
      await acquired.fill(date);
      await dialog.locator('[data-k="d-submit"]').click();
      await expect(dialog).toHaveCount(0);
      await expect.poll(async () => (await copyOf()).acquired ?? '').toBe(date);
    };
    await edit('2024-03-04');
    await tab.locator(`[data-k="ec-${copy.id}"]`).click();
    await acquired.focus();
    // This removes the month. The field then has the value '', as an empty one has.
    await page.keyboard.press('Backspace');
    await expect(acquired).toHaveValue('');
    await dialog.locator('[data-k="d-submit"]').click();
    await expect(acquired).toBeFocused();
    expect((await copyOf()).acquired).toBe('2024-03-04');
    await dialog.locator('[data-k="d-cancel"]').click();
    await edit(copy.acquired ?? '');
  });

  test('a cover loads through a signed URL', async ({ page }) => {
    const book = await bookByTitle('Piranesi');
    expect(book.cover_url).toMatch(/^\/api\/home_keeper_library\/cover\//);
    const tab = await openTab(page);
    const img = tab.locator(`[data-k="b-${book.id}"] img`);
    await expect(img).toHaveAttribute('src', /authSig=/);
    await expect.poll(() => img.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth)).toBeGreaterThan(0);
  });

  test('the shared notes render as Markdown', async ({ page }) => {
    const book = await bookByTitle('The Left Hand of Darkness');
    const tab = await openTab(page, `/books/${book.id}`);
    await expect(tab.locator('h1')).toHaveText(book.title);
    const md = tab.locator('ha-markdown.hkl-md');
    await expect(md.locator('strong')).toHaveText('Oct 2026');
    await expect(tab.locator('.hkl-md-plain')).toHaveCount(0);
  });
});

test.describe('Book detail', { tag: '@responsive' }, () => {
  const TITLE = 'The Lathe of Heaven';
  let seedRow: Record<string, unknown> | undefined;
  let bookId = '';

  test.beforeEach(async () => {
    const book = await bookByTitle(TITLE);
    bookId = book.id;
    seedRow = book.reading.alex;
  });

  test.afterEach(async () => {
    await restoreReading(bookId, 'alex', seedRow);
  });

  test('saves a typed page on its own book when Back shows another book', async ({ page }) => {
    const other = await bookByTitle('Dune');
    const pageOf = async (title: string) => (await bookByTitle(title)).reading.alex?.page ?? null;
    const before = await pageOf('Dune');
    const tab = await openTab(page, `/books/${other.id}`);
    await expect(tab.locator('h1')).toHaveText('Dune');
    await page.evaluate((url) => {
      history.pushState(null, '', url);
      window.dispatchEvent(new CustomEvent('location-changed'));
    }, `/home-keeper/library/books/${bookId}`);
    await expect(tab.locator('h1')).toHaveText(TITLE);
    await tab.locator('[data-k="r-page"]').fill('77');
    await page.goBack();
    await expect(tab.locator('h1')).toHaveText('Dune');
    await expect(tab.locator('[data-k="r-page"]')).toHaveValue(before === null ? '' : String(before));
    await expect.poll(() => pageOf(TITLE)).toBe(77);
    expect(await pageOf('Dune')).toBe(before);
  });

  test('keeps what the user types key by key while the data refreshes', async ({ page }) => {
    const sent: string[] = [];
    page.on('websocket', (ws) =>
      ws.on('framesent', ({ payload }) => {
        if (String(payload).includes('home_keeper_library/set_reading')) sent.push(String(payload));
      }),
    );
    const row = async () => (await bookByTitle(TITLE)).reading.alex;
    const tab = await openTab(page, `/books/${bookId}`);
    const started = tab.locator('[data-k="r-started"]');
    await started.focus();
    // Chrome sends `change` for each digit of the year.
    await started.pressSequentially('03042024', { delay: 400 });
    await expect(started).toHaveValue('2024-03-04');
    await expect.poll(async () => (await row()).started).toBe('2024-03-04');
    expect(sent.filter((text) => /"started":"0/.test(text))).toEqual([]);
    // Another user sets the date while this one is not complete.
    const finished = tab.locator('[data-k="r-finished"]');
    await finished.focus();
    await finished.pressSequentially('0304');
    await restoreReading(bookId, 'alex', { ...(await row()), finished: '2025-01-01', page: 8 });
    await expect(tab.locator('[data-k="r-page"]')).toHaveValue('8');
    await page.keyboard.type('2026', { delay: 100 });
    await expect(finished).toHaveValue('2026-03-04');
    const count = tab.locator('[data-k="r-count"]');
    await count.selectText();
    await page.keyboard.press('1');
    await restoreReading(bookId, 'alex', { ...(await row()), page: 9 });
    await expect(tab.locator('[data-k="r-page"]')).toHaveValue('9');
    await page.keyboard.press('5');
    await expect(count).toHaveValue('15');
    await page.keyboard.press('Tab');
    await expect.poll(async () => (await row()).read_count).toBe(15);
  });

  test('a date that is typed key by key goes out only when it is complete', async ({ page }) => {
    await restoreReading(bookId, 'alex', { ...seedRow, started: '2024-03-04' });
    const sent: unknown[] = [];
    page.on('websocket', (ws) =>
      ws.on('framesent', ({ payload }) => {
        for (const msg of [JSON.parse(String(payload))].flat()) {
          if (msg.type === 'home_keeper_library/set_reading') sent.push(msg.started);
        }
      }),
    );
    const stored = async () => (await bookByTitle(TITLE)).reading.alex.started;
    const tab = await openTab(page, `/books/${bookId}`);
    const started = tab.locator('[data-k="r-started"]');
    await expect(started).toHaveValue('2024-03-04');
    // The first digit of a month leaves the date with the value ''.
    await started.focus();
    await page.keyboard.type('0');
    await expect(started).toHaveValue('');
    await page.waitForTimeout(1500);
    expect(sent).toEqual([]);
    // With no month, the date is still not complete when the user leaves. Chrome makes a
    // month of 1 digit complete itself.
    await page.keyboard.press('Backspace');
    await tab.locator('[data-k="r-page"]').focus();
    await expect(started).toHaveValue('2024-03-04');
    expect(sent).toEqual([]);
    expect(await stored()).toBe('2024-03-04');
    // Each key gives a good date or a part of one, and only the last one goes out.
    await started.focus();
    await started.pressSequentially('05062025', { delay: 150 });
    expect(sent).toEqual([]);
    await expect.poll(stored).toBe('2025-05-06');
    expect(sent).toEqual(['2025-05-06']);
    // The user leaves the field at once.
    await tab.locator('[data-k="r-page"]').focus();
    await started.focus();
    await started.pressSequentially('07', { delay: 50 });
    await tab.locator('[data-k="r-page"]').focus();
    await expect.poll(stored).toBe('2025-07-06');
    expect(sent).toEqual(['2025-05-06', '2025-07-06']);
    // The user deletes each part. Chrome sends no event for the last one.
    await started.focus();
    for (const key of ['Backspace', 'ArrowRight', 'Backspace', 'ArrowRight', 'Backspace']) await page.keyboard.press(key);
    await tab.locator('[data-k="r-page"]').focus();
    await expect.poll(async () => (await stored()) ?? null).toBeNull();
    await expect(started).toHaveValue('');
    expect(sent).toEqual(['2025-05-06', '2025-07-06', null]);
  });

  for (const way of ['mouse', 'finger', 'space bar']) {
    test(`a press with the ${way} works if the data refreshes during it`, async ({ page }) => {
      const tab = await openTab(page, `/books/${bookId}`);
      const cdp = await page.context().newCDPSession(page);
      await cdp.send('Emulation.setTouchEmulationEnabled', { enabled: true });
      const button = tab.locator('[data-k="star-4"]');
      await button.hover();
      const box = (await button.boundingBox())!;
      const touchPoints = [{ x: box.x + box.width / 2, y: box.y + box.height / 2 }];
      const press = {
        mouse: [() => page.mouse.down(), () => page.mouse.up()],
        finger: [
          () => cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints }),
          () => cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }),
        ],
        'space bar': [() => button.focus().then(() => page.keyboard.down('Space')), () => page.keyboard.up('Space')],
      }[way]!;
      const gone = await button.elementHandle();
      await press[0]();
      const row = (await bookByTitle(TITLE)).reading.alex;
      await restoreReading(bookId, 'alex', { ...row, page: 31 });
      await page.waitForTimeout(300);
      expect(await gone!.evaluate((el) => el.isConnected), 'the button stays during the press').toBe(true);
      await press[1]();
      await expect(tab.locator('.hkl-star.on')).toHaveCount(4);
      await expect(tab.locator('[data-k="r-page"]')).toHaveValue('31');
    });
  }

  test('sets the reading status and the rating', async ({ page }) => {
    const tab = await openTab(page, `/books/${bookId}`);
    await expect(tab.locator('[data-k="rs-want"]')).toHaveAttribute('aria-pressed', 'true');
    await tab.locator('[data-k="rs-reading"]').click();
    await expect(tab.locator('[data-k="rs-reading"]')).toHaveAttribute('aria-pressed', 'true');
    await tab.locator('[data-k="star-4"]').click();
    await expect(tab.locator('.hkl-star.on')).toHaveCount(4);
    await expect
      .poll(async () => {
        const row = (await bookByTitle(TITLE)).reading.alex;
        return [row.status, row.rating, Boolean(row.started)];
      })
      .toEqual(['reading', 4, true]);
    // The card status on the grid follows.
    await libraryTab(page).locator('[data-k="back"]').click();
    await expect(page).toHaveURL(/\/home-keeper\/library\/books$/);
  });
});
