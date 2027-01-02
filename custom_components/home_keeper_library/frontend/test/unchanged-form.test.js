// A save with no change sends each field as it is stored. The fields show text, so a
// field can show less than the stored value has, such as `King, Stephen` in a list.
import * as fc from 'fast-check';
import { afterEach, describe, expect, it } from 'vitest';
import '../src/tab-index.ts';
import { bookId, fakeHass, fixture, flush } from './fake-hass.js';

let el;

afterEach(() => {
  el?.remove();
  el = undefined;
});

/** Open *dialog* on *state*, let *edit* change the form, and return the call that it sends. */
async function save(state, dialog, command, edit = () => undefined) {
  el?.remove();
  const fake = fakeHass({ state });
  el = document.createElement('home-keeper-library-tab');
  el.host = { apiVersion: 1, navigate: () => undefined, taskLink: () => '', applianceLink: () => '', showToast: () => undefined };
  el.route = { path: '/books' };
  document.body.appendChild(el);
  el.hass = fake.hass;
  await flush(2);
  el._openDialog(dialog);
  const dlg = el.shadowRoot.getElementById('dlg');
  edit((name) => dlg.querySelector(`[name="${name}"]`));
  dlg.querySelector('[data-k="d-submit"]').click();
  await flush(2);
  const calls = fake.calls(command);
  expect(calls).toHaveLength(1);
  return calls[0];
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

describe('a form that the user did not change', () => {
  it('sends each field of a book as it is stored', async () => {
    await fc.assert(
      fc.asyncProperty(book, async (fields) => {
        const state = fixture();
        const id = bookId(state, 'Dune');
        Object.assign(Object.values(state.books).find((b) => b.id === id), { ...fields, needs_details: false });
        const { type: _type, book_id: sentId, ...sent } = await save(state, { kind: 'edit-book', bookId: id }, 'update_book');
        expect(sentId).toBe(id);
        expect(sent).toEqual(fields);
      }),
      runs,
    );
  }, 60000);

  it('sends each field of a copy as it is stored', async () => {
    await fc.assert(
      fc.asyncProperty(copy, async (fields) => {
        const state = fixture();
        Object.assign(state.copies[0], fields);
        const { type: _type, copy_id: id, ...sent } = await save(state, { kind: 'copy', copyId: state.copies[0].id, bookId: state.copies[0].book_id }, 'update_copy');
        expect(id).toBe(state.copies[0].id);
        expect(sent).toEqual(fields);
      }),
      runs,
    );
  }, 60000);

  it('sends the name and the note of a room, a bookcase and a shelf as they are stored', async () => {
    for (const [kind, key, records, idField] of [
      ['room', 'roomId', 'rooms', 'room_id'],
      ['bookcase', 'bookcaseId', 'bookcases', 'bookcase_id'],
      ['shelf', 'shelfId', 'shelves', 'shelf_id'],
    ]) {
      const state = fixture();
      const record = Object.values(state[records])[0];
      record.name = 'Top\nleft';
      if (kind === 'bookcase') record.note = 'Oak\n2 m';
      const sent = await save(state, { kind, [key]: record.id }, `update_${kind}`);
      expect(sent).toMatchObject({ [idField]: record.id, name: 'Top\nleft' });
      if (kind === 'bookcase') expect(sent.note).toBe('Oak\n2 m');
    }
  });
});

describe('a form that the user changed', () => {
  const open = (edit, stored = {}) => {
    const state = fixture();
    const id = bookId(state, 'Dune');
    Object.assign(Object.values(state.books).find((b) => b.id === id), stored);
    return save(state, { kind: 'edit-book', bookId: id }, 'update_book', edit);
  };

  it('sends the new text of each field', async () => {
    const typed = {
      title: ' Emma ',
      subtitle: 'New',
      publisher: 'Ace',
      published: '1965',
      language: 'fr',
      description: 'New text',
      series_name: 'Saga',
      series_number: '1,5',
      authors: 'Jane Austen, Al',
      subjects: 'a;b',
      tags: '',
      pages: '12',
      isbn: '0-441-47812-3',
    };
    const sent = await open((field) => Object.entries(typed).forEach(([key, value]) => (field(key).value = value)));
    expect(sent).toMatchObject({
      title: 'Emma',
      subtitle: 'New',
      publisher: 'Ace',
      published: '1965',
      language: 'fr',
      description: 'New text',
      series: { name: 'Saga', number: '1,5' },
      authors: ['Jane Austen', 'Al'],
      subjects: ['a', 'b'],
      tags: [],
      pages: 12,
      isbn13: '9780441478125',
    });
    // The server finds the ISBN-10 of a new ISBN.
    expect(sent).not.toHaveProperty('isbn10');
  });

  it('removes the value of an empty field', async () => {
    const stored = { isbn13: '9780441172719', isbn10: '0441172717', language: 'en', series: { name: 'Dune', number: '1' } };
    const sent = await open((field) => ['isbn', 'language', 'series_name'].forEach((key) => (field(key).value = '')), stored);
    expect(sent).toMatchObject({ isbn13: null, isbn10: null, language: null, series: null });
  });

  it('keeps a stored name with a comma in a list with a new name', async () => {
    const sent = await open((field) => (field('authors').value += ', Al'), { authors: ['King, Stephen', 'Jo'] });
    expect(sent.authors).toEqual(['King, Stephen', 'Jo', 'Al']);
  });
});
