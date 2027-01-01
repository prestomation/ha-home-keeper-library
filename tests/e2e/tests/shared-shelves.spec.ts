import { adminState, expect, openTab, setShelfItems, test } from './helpers';

/** Another integration keeps its items on the shelves of the library. */
test.describe('shared shelves', { tag: '@responsive' }, () => {
  test.afterEach(() => setShelfItems({}));

  test('a shelf shows the items of another integration, and its delete counts them', async ({ page }) => {
    const state = await adminState();
    const room = state.rooms[0];
    const bookcase = state.bookcases.find((c: { room_id: string }) => c.room_id === room.id);
    const shelf = state.shelves.find((s: { bookcase_id: string }) => s.bookcase_id === bookcase.id);
    const tab = await openTab(page, `/shelves/${room.id}`);
    const label = tab.locator(`[data-shelf="${shelf.id}"] .hkl-shelf-label`);
    await expect(label).toBeVisible();
    await expect(label).not.toContainText('Home Keeper Media');

    // The open tab reads the new count with no reload.
    await setShelfItems({ [shelf.id]: 12 });
    await expect(label).toContainText('Home Keeper Media: 12');

    await tab.locator(`[data-k="ds-${shelf.id}"]`).click();
    const dialog = tab.getByRole('alertdialog');
    await expect(dialog).toContainText('Items of Home Keeper Media that then have no shelf: 12');
    await dialog.getByRole('button', { name: 'Cancel' }).click();
    expect((await adminState()).shelves.some((s: { id: string }) => s.id === shelf.id)).toBe(true);

    // The link opens the page of the other integration with no page load.
    await page.evaluate(() => Object.assign(window, { hklSamePage: true }));
    await label.getByRole('link', { name: 'Home Keeper Media: 12' }).click();
    await expect(page).toHaveURL(new RegExp(`/home-keeper/library/books;shelf=${shelf.id}$`));
    await expect(tab.locator('.hkl-others')).toHaveText('Home Keeper Media: 12');
    expect(await page.evaluate(() => (window as unknown as { hklSamePage?: boolean }).hklSamePage)).toBe(true);
    await page.goBack();
    await expect(label).toContainText('Home Keeper Media: 12');

    await setShelfItems({});
    await expect(label).not.toContainText('Home Keeper Media');
  });
});
