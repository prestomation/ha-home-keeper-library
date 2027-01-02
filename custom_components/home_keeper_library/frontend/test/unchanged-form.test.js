// A save sends only the fields that the user changed. The record can change while the form is
// open, and a field can show less than the stored value has, such as `King, Stephen` in a list.
import * as fc from 'fast-check';
import { afterEach, describe, expect, it } from 'vitest';
import '../src/tab-index.ts';
import { bookId, fakeHass, fixture, flush, SAM } from './fake-hass.js';

let el;

afterEach(() => {
  el?.remove();
  el = undefined;
});

const READS = ['get_state', 'subscribe', 'list_todo_entities'];

async function mount(state, path = '/books') {
  el?.remove();
  const fake = fakeHass({ state });
  el = document.createElement('home-keeper-library-tab');
  el.host = { apiVersion: 1, navigate: () => undefined, taskLink: () => '', applianceLink: () => '', showToast: () => undefined };
  el.route = { path };
  document.body.appendChild(el);
  el.hass = fake.hass;
  await flush(2);
  return fake;
}

/** Each call that changes data, as [command, fields]. */
function writes(fake) {
  return fake.send.mock.calls
    .filter(([{ type }]) => type.startsWith('home_keeper_library/'))
    .map(([{ type, ...fields }]) => [type.replace('home_keeper_library/', ''), fields])
    .filter(([command]) => !READS.includes(command));
}

/** Open *dialog*, change the record with *meanwhile*, change the form with *edit*, and save. */
async function save(state, dialog, { edit = () => undefined, meanwhile } = {}) {
  const fake = await mount(state);
  el._openDialog(dialog);
  const dlg = el.shadowRoot.getElementById('dlg');
  if (meanwhile) {
    meanwhile();
    await el._refresh();
  }
  edit((name) => dlg.querySelector(`[name="${name}"]`));
  dlg.querySelector('[data-k="d-submit"]').click();
  await flush(2);
  expect(dlg.innerHTML).toBe('');
  return writes(fake);
}

// The server stores trimmed text.
const text = fc
  .array(fc.constantFrom('a', 'B', '7', ' ', ',', ';', '.', '\n', '\r\n', '"', '&', '<', 'é', '书'), { maxLength: 9 })
  .map((parts) => parts.join('').trim());
const name = text.filter(Boolean);
const list = fc.uniqueArray(name, { maxLength: 4 });
const orNull = (arb) => fc.option(arb, { nil: null });
const isbns = fc.constantFrom(
  { isbn13: null, isbn10: null },
  { isbn13: null, isbn10: '0441172717' },
  { isbn13: '9780441172719', isbn10: '0441172717' },
  { isbn13: '9780441172719', isbn10: null },
  { isbn13: '9791034304585', isbn10: null },
);
const seriesNumber = fc.oneof(fc.constantFrom('1,2', '3,4', 'Book 3, part 1', '1.50', '007'), name, fc.nat());
const book = fc
  .record({
    title: name,
    subtitle: text,
    authors: list,
    publisher: text,
    published: text,
    pages: orNull(fc.integer({ min: 1, max: 100000 })),
    language: orNull(name),
    series: orNull(fc.record({ name, number: orNull(seriesNumber) })),
    subjects: list,
    tags: list,
    description: text,
    isbns,
  })
  .map(({ isbns: isbn, ...rest }) => ({ ...rest, ...isbn }));
const money = orNull(fc.double({ min: 0, max: 1e9, noNaN: true }).map((n) => n + 0));
const copy = fc.record({
  format: fc.constantFrom('hardcover', 'paperback', 'ebook', 'audiobook', 'other'),
  condition: orNull(fc.constantFrom('new', 'fine', 'good', 'fair', 'poor')),
  acquired: orNull(fc.constantFrom('1999-12-31', '2026-02-28')),
  acquired_from: text,
  price: money,
  value: money,
  signed: fc.boolean(),
  first_edition: fc.boolean(),
  note: text,
});
const runs = { numRuns: 60 };


const BOOK = { bookId: bookId(fixture(), 'Dune') };
const COPY = { copyId: fixture().copies[0].id, bookId: fixture().copies[0].book_id };
const bookOf = (state) => Object.values(state.books).find((b) => b.id === BOOK.bookId);

describe('a form that the user did not change', () => {
  it('sends nothing for a book, also if the book changes', async () => {
    await fc.assert(
      fc.asyncProperty(book, book, async (fields, later) => {
        const state = fixture();
        Object.assign(bookOf(state), fields, { needs_details: false });
        const meanwhile = () => Object.assign(bookOf(state), later);
        expect(await save(state, { kind: 'edit-book', ...BOOK }, { meanwhile })).toEqual([]);
      }),
      runs,
    );
  }, 60000);

  it('sends nothing for a copy, also if the copy changes', async () => {
    const shelves = orNull(fc.constantFrom(...Object.values(fixture().shelves).map((s) => s.id)));
    await fc.assert(
      fc.asyncProperty(copy, copy, shelves, shelves, async (fields, later, shelf, laterShelf) => {
        const state = fixture();
        Object.assign(state.copies[0], fields, { shelf_id: shelf });
        const meanwhile = () => Object.assign(state.copies[0], later, { shelf_id: laterShelf });
        expect(await save(state, { kind: 'copy', ...COPY }, { meanwhile })).toEqual([]);
        expect(await save(state, { kind: 'move', ...COPY })).toEqual([]);
      }),
      runs,
    );
  }, 60000);

  it.each([
    ['room', 'roomId', 'rooms'],
    ['bookcase', 'bookcaseId', 'bookcases'],
    ['shelf', 'shelfId', 'shelves'],
  ])('sends nothing for a %s, also if it changes', async (kind, key, records) => {
    const state = fixture();
    const record = Object.values(state[records])[0];
    Object.assign(record, { name: 'Top\nleft', note: 'Oak\n2 m' });
    const meanwhile = () => Object.assign(record, { name: 'New', note: 'New', area_id: null });
    expect(await save(state, { kind, [key]: record.id }, { meanwhile })).toEqual([]);
  });

  it('only marks the details as done', async () => {
    const state = fixture();
    bookOf(state).needs_details = true;
    expect(await save(state, { kind: 'edit-book', ...BOOK })).toEqual([['update_book', { book_id: BOOK.bookId, needs_details: false }]]);
  });

  it('sends nothing for the notes, also if they change in the focused field', async () => {
    const state = fixture();
    const fake = await mount(state, `/books/${BOOK.bookId}`);
    const $ = (key) => el.shadowRoot.querySelector(`[data-k="${key}"]`);
    $('notes-edit').click();
    $('notes-text').focus();
    bookOf(state).shared_notes = 'Newer';
    await el._refresh();
    expect($('notes-text').value).toBe('Newer');
    $('notes-save').click();
    await flush();
    expect(writes(fake)).toEqual([]);
    expect($('notes-text')).toBeNull();
    // The text that the user types stays.
    $('notes-edit').click();
    $('notes-text').focus();
    $('notes-text').value = 'Typed';
    bookOf(state).shared_notes = 'Newest';
    await el._refresh();
    expect($('notes-text').value).toBe('Typed');
  });

  it('keeps the typed notes when new data comes and the focus is in another place', async () => {
    const state = fixture();
    const fake = await mount(state, `/books/${BOOK.bookId}`);
    const $ = (key) => el.shadowRoot.querySelector(`[data-k="${key}"]`);
    $('notes-edit').click();
    $('notes-text').value = 'Typed';
    $('notes-cancel').focus();
    bookOf(state).shared_notes = 'Newer';
    fake.push();
    await flush();
    expect($('notes-text').value).toBe('Typed');
    expect(el.shadowRoot.activeElement).toBe($('notes-cancel'));
    $('notes-save').click();
    await flush();
    expect(writes(fake)).toEqual([['update_book', { book_id: BOOK.bookId, shared_notes: 'Typed' }]]);
  });

  it('does not put the private notes for 1 person into the form of another person', async () => {
    await mount(fixture(), `/books/${BOOK.bookId}`);
    const $ = (key) => el.shadowRoot.querySelector(`[data-k="${key}"]`);
    $('nt-private').click();
    $('notes-edit').click();
    $('notes-text').value = 'For Alex';
    el._render();
    expect($('notes-text').value).toBe('For Alex');
    el._ui.readingPerson = SAM;
    el._render();
    expect($('notes-text').value).not.toBe('For Alex');
  });

  it('keeps and saves a typed reading field only for its own book and person', async () => {
    const state = fixture();
    const fake = await mount(state, `/books/${BOOK.bookId}`);
    const page = () => el.shadowRoot.querySelector('[data-k="r-page"]');
    page().focus();
    page().value = '77';
    fake.push();
    await flush();
    expect(page().value).toBe('77');
    // Chrome sends `change` for a field that a render removes, when the route is new already.
    const other = bookId(state, 'The Left Hand of Darkness');
    const old = page();
    const render = el._render;
    el._render = function () {
      old.dispatchEvent(new Event('change', { bubbles: true }));
      render.call(this);
    };
    el.route = { path: `/books/${other}` };
    delete el._render;
    expect(page().value).not.toBe('77');
    await flush();
    expect(writes(fake)).toEqual([['set_reading', { book_id: BOOK.bookId, person_id: state.me.person_id, page: 77 }]]);
    page().focus();
    page().value = '88';
    el._ui.readingPerson = SAM;
    el._render();
    expect(page().value).not.toBe('88');
  });

  it('keeps each typed field of an open dialog when new data comes', async () => {
    const state = fixture();
    const fake = await mount(state);
    el._openDialog({ kind: 'copy', ...COPY });
    const field = (name) => el.shadowRoot.querySelector(`#dlg [name="${name}"]`);
    const signed = !state.copies[0].signed;
    Object.assign(field('note'), { value: 'Typed' });
    field('condition').value = 'poor';
    field('signed').checked = signed;
    field('price').focus();
    Object.assign(state.copies[0], { note: 'Newer', condition: 'good', value: 9 });
    fake.push();
    await flush();
    expect([field('note').value, field('condition').value, field('signed').checked]).toEqual(['Typed', 'poor', signed]);
  });

  it('keeps the typed fields of the settings when new data comes', async () => {
    const state = fixture();
    const fake = await mount(state, '/settings');
    const $ = (key) => el.shadowRoot.querySelector(`[data-k="${key}"]`);
    const typed = { currency: 'usd', 'ol-access': 'ACC', 'ol-secret': 'SEC' };
    for (const [key, value] of Object.entries(typed)) $(key).value = value;
    fake.push();
    await flush();
    expect(Object.keys(typed).map((key) => $(key).value)).toEqual(Object.values(typed));
    $('currency-save').click();
    await flush();
    expect(writes(fake)).toEqual([['set_settings', { currency: 'USD' }]]);
    expect($('currency').value).toBe('USD');
  });

  it('sends nothing for the currency, also if it changes', async () => {
    const state = fixture();
    const fake = await mount(state, '/settings');
    const input = () => el.shadowRoot.querySelector('[data-k="currency"]');
    input().focus();
    state.currency = 'USD';
    await el._refresh();
    expect(input().value).toBe('USD');
    // The new data is there, and the form does not show it yet.
    el._lib.currency = 'JPY';
    input().form.requestSubmit();
    await flush();
    expect(writes(fake)).toEqual([]);
  });
});

describe('a form that the user changed', () => {
  const open = (edit, stored = {}, later = undefined) => {
    const state = fixture();
    Object.assign(bookOf(state), { needs_details: false, language: 'en', pages: 5 }, stored);
    const meanwhile = later && (() => Object.assign(bookOf(state), later));
    return save(state, { kind: 'edit-book', ...BOOK }, { edit, meanwhile });
  };
  const typing = (texts) => (field) => Object.entries(texts).forEach(([key, value]) => (field(key).value = value));
  const sent = (fields) => [['update_book', { book_id: BOOK.bookId, ...fields }]];

  it('sends the new text of each field', async () => {
    const calls = await open(
      typing({
        title: ' Emma ',
        subtitle: 'New',
        publisher: 'Mine',
        published: '1815',
        language: 'fr',
        description: 'New text',
        series_name: 'Saga',
        series_number: '1,5',
        authors: 'Jane Austen, Al',
        subjects: 'a;b',
        tags: 'c',
        pages: '12',
        isbn: '0-441-47812-3',
      }),
    );
    // The server finds the ISBN-10 of a new ISBN.
    expect(calls).toEqual(
      sent({
        title: 'Emma',
        subtitle: 'New',
        publisher: 'Mine',
        published: '1815',
        language: 'fr',
        description: 'New text',
        series: { name: 'Saga', number: '1,5' },
        authors: ['Jane Austen', 'Al'],
        subjects: ['a', 'b'],
        tags: ['c'],
        pages: 12,
        isbn13: '9780441478125',
      }),
    );
  });

  it('removes the value of an empty field', async () => {
    const stored = { isbn13: '9780441172719', isbn10: '0441172717', series: { name: 'Dune', number: '1' }, tags: ['a'] };
    const calls = await open(typing({ isbn: '', language: '', series_name: '', pages: '', tags: '' }), stored);
    expect(calls).toEqual(sent({ isbn13: null, isbn10: null, language: null, series: null, pages: null, tags: [] }));
  });

  it('keeps a stored name with a comma in a list with a new name', async () => {
    const calls = await open((field) => (field('authors').value += ', Al'), { authors: ['King, Stephen', 'Jo'] });
    expect(calls).toEqual(sent({ authors: ['King, Stephen', 'Jo', 'Al'] }));
  });

  it('keeps what a lookup or another user saved in the other fields', async () => {
    const later = { series: { name: 'Dune', number: '1' }, pages: 412, subjects: ['Space'], isbn13: '9780441172719' };
    const empty = { series: null, pages: null, subjects: [], isbn13: null, isbn10: null };
    expect(await open(typing({ title: 'Emma' }), empty, later)).toEqual(sent({ title: 'Emma' }));
    // The server stores the 2 parts of a series together.
    expect(await open(typing({ series_number: '2' }), empty, later)).toEqual(sent({ series: { name: 'Dune', number: '2' } }));
    expect(await open(typing({ series_name: 'Saga' }), empty, later)).toEqual(sent({ series: { name: 'Saga', number: '1' } }));
  });

  // 1 row for each kind of control. The stored copy gets the other values while the form is open.
  const shelf = Object.values(fixture().shelves)[0].id;
  const before = { format: 'ebook', condition: null, acquired: null, acquired_from: '', price: null, value: 1, signed: false, first_edition: true, note: 'a', shelf_id: null };
  const after = { format: 'other', condition: 'good', acquired: '2026-01-01', acquired_from: 'Shop', price: 5, value: 2, signed: true, first_edition: false, note: 'b', shelf_id: shelf };
  it.each([
    ['format', 'hardcover', 'hardcover'],
    ['condition', 'poor', 'poor'],
    ['acquired', '2020-02-02', '2020-02-02'],
    ['acquired_from', 'Gift', 'Gift'],
    ['price', '7,5', 7.5],
    ['value', '', null],
    ['signed', true, true],
    ['first_edition', false, false],
    ['note', 'c', 'c'],
    ['shelf_id', shelf, shelf],
  ])('sends only the field %s of a copy', async (name, typed, value) => {
    const state = fixture();
    Object.assign(state.copies[0], before);
    const edit = (field) => (typeof typed === 'boolean' ? (field(name).checked = typed) : (field(name).value = typed));
    const meanwhile = () => Object.assign(state.copies[0], after);
    const command = name === 'shelf_id' ? 'move_copy' : 'update_copy';
    expect(await save(state, { kind: 'copy', ...COPY }, { edit, meanwhile })).toEqual([[command, { copy_id: COPY.copyId, [name]: value }]]);
  });

  it('sends only the changed field of a room, a bookcase and a shelf', async () => {
    for (const [kind, key, records, id, name, value] of [
      ['room', 'roomId', 'rooms', 'room_id', 'name', 'Den'],
      ['room', 'roomId', 'rooms', 'room_id', 'area_id', 'living_room'],
      ['bookcase', 'bookcaseId', 'bookcases', 'bookcase_id', 'note', 'Oak'],
      ['shelf', 'shelfId', 'shelves', 'shelf_id', 'name', 'Low'],
    ]) {
      const state = fixture();
      const record = Object.values(state[records])[0];
      if (kind === 'room') record.area_id = null;
      const calls = await save(state, { kind, [key]: record.id }, { edit: typing({ [name]: value }) });
      expect(calls).toEqual([[`update_${kind}`, { [id]: record.id, [name]: value }]]);
    }
  });
});
