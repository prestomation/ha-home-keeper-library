import * as fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import * as u from '../src/utils.ts';

const ROWS = { none: {}, read: { me: { status: 'read' } }, sam: { sam: { status: 'read' } }, want: { me: { status: 'want' } } };

/** A library with 1 book for each item: `owned`, its reading, its subject and its title. */
function library(items) {
  const books = {};
  const copies = {};
  items.forEach(([owned, reading, subject, title], i) => {
    const id = `b${i}`;
    books[id] = { id, title, authors: ['A'], subjects: subject ? [subject] : [], reading: ROWS[reading], owned, created_at: '' };
    if (owned) copies[id] = { id, book_id: id, shelf_id: null };
  });
  const lib = u.normalizeState({ books, copies });
  return { books: lib.books, ctx: { idx: u.buildIndex(lib), me: 'me' } };
}

const items = fc.array(
  fc.tuple(fc.boolean(), fc.constantFrom(...Object.keys(ROWS)), fc.constantFrom('', 'SF'), fc.constantFrom('Emma', 'Dune')),
  { maxLength: 12 },
);
const query = fc.record(
  {
    q: fc.constantFrom('emma', 'dune'),
    status: fc.constantFrom('all', 'unread', 'read', 'reading'),
    reader: fc.constantFrom('me', 'sam'),
    subject: fc.constant('SF'),
    shelf: fc.constant('none'),
    owned: fc.constantFrom('yes', 'no', 'all'),
  },
  { requiredKeys: [] },
);

describe('defaultOwned', () => {
  it('shows all books only if the library has books and no owned book', () => {
    const of = (...owned) => u.defaultOwned(library(owned.map((o) => [o, 'none', '', 'Emma'])).books);
    expect(of()).toBe('yes');
    expect(of(false)).toBe('all');
    expect(of(false, false)).toBe('all');
    expect(of(false, true)).toBe('yes');
    expect(of(true)).toBe('yes');
  });

  it('gives a list with books for each library with books', () => {
    fc.assert(
      fc.property(items, (list) => {
        const { books, ctx } = library(list);
        const shown = u.filterBooks(books, u.readFilters({}, u.defaultOwned(books)), ctx);
        expect(shown.length > 0).toBe(books.length > 0);
      }),
    );
  });
});

describe('openingCount', () => {
  it('is the number of books in the opening view', () => {
    fc.assert(
      fc.property(items, (list) => {
        const { books, ctx } = library(list);
        const opening = u.filterBooks(books, u.readFilters({}, u.defaultOwned(books)), ctx);
        expect(u.openingCount(books)).toBe(opening.length);
      }),
    );
    const count = (...owned) => u.openingCount(library(owned.map((o) => [o, 'none', '', 'Emma'])).books);
    expect([count(), count(false, false), count(true, false, true)]).toEqual([0, 2, 2]);
  });
});

describe('the Owned filter in the address', () => {
  it('wins over the default of the library', () => {
    expect(u.readFilters({}, 'all').owned).toBe('all');
    expect(u.readFilters({ owned: 'bad' }, 'all').owned).toBe('all');
    expect(u.readFilters({ owned: 'yes' }, 'all').owned).toBe('yes');
    expect(u.readFilters({ owned: 'no' }, 'all').owned).toBe('no');
  });

  it('stays in the address for each value', () => {
    for (const owned of ['yes', 'no', 'all']) {
      const path = `/books;owned=${owned}`;
      expect(u.parseRoute(path).query).toEqual({ owned });
      expect(u.buildPath(u.parseRoute(path))).toBe(path);
    }
  });

  it('narrows the list if it is not the default of the library', () => {
    const f = (owned) => u.readFilters({ owned });
    expect(u.hasFilters(f('all'), 'all')).toBe(false);
    expect(u.hasFilters(f('yes'), 'all')).toBe(true);
    expect(u.hasFilters(f('no'), 'all')).toBe(true);
    expect(u.hasFilters(f('yes'), 'yes')).toBe(false);
  });
});

describe('hiddenBooks', () => {
  it('counts only the books that the other filters keep', () => {
    const { books, ctx } = library([
      [true, 'read', 'SF', 'Dune'],
      [false, 'read', '', 'Dune'],
      [false, 'sam', 'SF', 'Emma'],
      [false, 'none', '', 'Emma'],
    ]);
    const hidden = (q) => u.hiddenBooks(books, u.readFilters(q), ctx);
    expect(hidden({})).toBe(3);
    expect(hidden({ q: 'emma' })).toBe(2);
    expect(hidden({ status: 'read' })).toBe(1);
    expect(hidden({ reader: 'sam' })).toBe(1);
    expect(hidden({ subject: 'SF' })).toBe(1);
    // A book with no copy is on no shelf.
    expect(hidden({ shelf: 'none' })).toBe(0);
    expect(hidden({ owned: 'all' })).toBe(0);
    expect(hidden({ owned: 'no' })).toBe(0);
  });

  it('is the number of books that the link to all books adds', () => {
    fc.assert(
      fc.property(items, query, (list, q) => {
        const { books, ctx } = library(list);
        const f = u.readFilters(q, u.defaultOwned(books));
        const shown = u.filterBooks(books, f, ctx).length;
        // The query goes through the address, as it does when the user selects the link.
        const path = u.buildPath({ view: 'books', query: u.allBooksQuery(q) });
        const all = u.filterBooks(books, u.readFilters(u.parseRoute(path).query), ctx).length;
        expect(u.hiddenBooks(books, f, ctx)).toBe(f.owned === 'yes' ? all - shown : 0);
      }),
    );
  });

  it('has a link that changes only the Owned filter', () => {
    const q = { q: 'emma', status: 'read', room: 'r', shelf: 's', reader: 'me', subject: 'SF', owned: 'yes', sort: 'title', view: 'rows' };
    expect(u.allBooksQuery(q)).toEqual({ ...q, owned: 'all' });
    fc.assert(
      fc.property(query, (some) => {
        expect(u.readFilters(u.allBooksQuery(some))).toEqual({ ...u.readFilters(some), owned: 'all' });
      }),
    );
  });
});

describe('the reading of a book with no copy', () => {
  it('counts on the card', () => {
    const row = (status, finished = null) => ({ me: { status, finished, updated_at: '' } });
    const book = (id, reading) => ({ id, title: id, pages: 100, reading, owned: false });
    const lib = u.normalizeState({
      people: { me: { name: 'Me' } },
      books: [book('a', row('read', '2026-02-01')), book('b', row('reading')), book('c', row('want'))],
    });
    const model = u.cardModel(lib, 'me', new Date(2026, 5, 1));
    expect(model.goal).toMatchObject({ done: 1, pages: 100 });
    expect(model.reading.map((r) => r.book.id)).toEqual(['b']);
    expect(model.want.map((b) => b.id)).toEqual(['c']);
  });
});
