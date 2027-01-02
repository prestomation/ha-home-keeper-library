# Changelog

Each change that a user can see is in this file. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). `manifest.json` `version`
is the single source of truth (see `RELEASE.md`).

## [0.5.0b5] - 2027-01-02

### Fixed

- **Reading fields.** If you type a page or a date and then go to another book, the library saves it
  on the book where you typed it.
- **Typed dates.** A date that you only partly type no longer deletes the stored date.
- **Typing and buttons.** New data no longer changes a date or a number while you type it, and a
  button works if new data comes while you press it.
- **Changed to-do texts.** A book stays on your to-do list once, with **Buy** on, if the list changes
  the case or the spaces of its text.
- **Empty to-do lists.** If a to-do list loses all its items, and 2 or more of them are your wishlist
  books, **Buy** stays on. A repair issue asks an admin to turn **Buy** off or put the books back.
- **Import errors.** If the import of a large file fails, you see the cause.
- **Grey covers.** A cover from a grey PNG file with 16 bits no longer becomes white.
- **New installation.** If you remove the library and install it again, your open loans get their tasks
  again.

## [0.5.0b4] - 2027-01-02

### Fixed

- **Price and number fields.** You can type a price as 1,234.50 or 1.234,50. If a price, a page
  count, the times read or a yearly goal is not a number, you see a message and the old number stays.
- **Series numbers.** A series number can have letters or a comma.
- **Unchanged form fields.** A save of a book or a copy changes only the fields that you edit,
  and keeps what another user or Open Library added. An author with a comma, such as "King, Stephen",
  stays 1 name.
- **Typed notes.** Notes that you did not save yet stay when the page gets new data.
- **Deleted loan tasks.** If you delete the task of a loan, the library no longer adds it again.
- **Double to-do items.** A book no longer gets a second to-do item when a list answers late or the
  library reloads.

## [0.5.0b3] - 2027-01-02

### Fixed

- **Tasks from others.** A task that the library did not make cannot return a loan. The library
  keeps that task, also after you restore a backup or add the library again.
- **Loan dates and tasks.** The return date of a loan cannot be before its start date. If you
  remove a due date and then add a new one, the loan gets a task again.
- **Steady Buy setting.** **Buy** turns off only after an item is gone from the to-do list for
  10 minutes. A list that is slow to load after a restart keeps **Buy** on.
- **To-do list items.** If a to-do list refuses to remove an item, the library tries again. On a
  slow list, a book does not get a second item. The library also removes an unwanted item that a
  list shows up to 10 minutes late.
- **New to-do lists.** The books to buy go to the new list that you select, also if the old list is
  gone. The library also follows a list that gets a new entity ID.
- **Wishlist list choices.** You cannot select a **To read** list or a Home Keeper Media list as a
  wishlist to-do list. A new item on these lists adds a book, a movie or a game.
- **Changes during sync.** You can change a loan, its task or the wishlist while the library
  updates Home Keeper tasks or to-do lists. The library no longer misses that change.
- **Home Keeper errors.** If Home Keeper gives an error for a loan task, the library tries again
  after 1 minute.
- **Voice and To read lists.** Assist can change a **To read** list also after another user opened
  that list.
- **Date check.** A date with other text after it, such as "2027-03-01abc", gives an error. In a CSV
  import, that date stays empty.
- **Old repair message.** The Home Keeper repair message goes away when you remove or disable the
  library.

## [0.5.0b2] - 2026-11-30

### Fixed

- **Cover confirmation.** A new photo now asks first before it deletes the cover that you added
  for a book. Cancel keeps the old photo.

## [0.5.0b1] - 2026-11-24

### Changed

- **Delete confirmations.** Each delete, remove, disconnect and import now asks first in 1 dialog.
  The dialog names the item and counts what goes with it, and Cancel is the default.

## [0.4.0] - 2026-10-25

### Added

- **[Open Library title match](https://prestomation.github.io/ha-home-keeper-library/docs/guide/scan-books).**
  When a scanned ISBN has no match, the library looks for the title that you type on Open
  Library and asks if it is your book. If you confirm, the book gets the description,
  subjects and cover from Open Library, and keeps your ISBN.
- **[SBN numbers](https://prestomation.github.io/ha-home-keeper-library/docs/guide/scan-books).**
  You can type the 9-digit SBN of an old UK book where the library asks for an ISBN. The
  library finds and stores the book with the matching ISBN.

### Changed

- **Older Home Assistant.** The library now works with Home Assistant 2025.7 and later.
  Before, it needed 2026.9.

## [0.3.0] - 2026-10-12

### Added

- **[Send books to Open Library](https://prestomation.github.io/ha-home-keeper-library/docs/guide/open-library).**
  An admin can connect an Open Library account and send a book that Open Library does not
  have, and the library links the new record. The **Not on Open Library** filter lists
  these books.
- **[Title for unmatched scans](https://prestomation.github.io/ha-home-keeper-library/docs/guide/scan-books).**
  If Open Library has no match for a scanned book, the scan stops and asks for its title,
  so you can find the book again later. You can also add the other details and a photo of
  the cover, or remove the scan.
- **[Library in Home Keeper export](https://prestomation.github.io/ha-home-keeper-library/docs/guide/import-export).**
  The Home Keeper export file now holds your whole library: books, shelves, reading
  status, loans and wishlists. Its import brings them back or applies your edits, and a
  bundle export also holds the covers.

### Changed

- **Home Keeper betas.** The library works with a beta of Home Keeper. It does not
  check the Home Keeper version number now.
- **Camera on HTTP pages.** On an `http://` address, the scan says at once that the
  camera needs HTTPS, and it does not start the camera. **Enter ISBN** still works.
- **Integration icon.** Home Keeper Library now has its own icon: the Home Keeper house
  with a stack of books. It shows on the integration pages of Home Assistant.

### Fixed

- **Black camera after scan.** The camera picture stays on after each scan, so you can
  scan the next book at once. If the picture stops, tap it to start the camera again.
- **Camera after Back.** If you leave the scan step while the camera starts, the camera
  stops.
- **Changed ISBN.** When you change the ISBN of a book, its ISBN-10 changes too.
- **Custom covers.** A custom cover stays if the Open Library cover cannot be read. An
  Open Library cover does not replace a cover that you upload during its download.
- **Library CSV import.** A row with a bad copy value adds no book. A book with 2 or
  more copies counts 1 time in the reading totals.
- **ISBN with other digits.** An ISBN cell with a digit such as "²" does not stop the
  import. That row gets no ISBN.
- **Card updates after a reload.** The dashboard card shows changes again after a
  reload of the integration.
- **Wishlist privacy.** A user who is not an admin does not see the to-do list of the
  wishlist of another person.
- **Text after an error.** If a dialog or the notes editor cannot save, it keeps the
  text that you typed. A change that fails shows the stored value again.
- **Import preview.** If you change the import settings quickly, the preview shows the
  result of the last settings.
- **Home Keeper link.** A Home Keeper that refuses a field of the library no longer stops
  the setup of the library.

## [0.2.0] - 2026-10-05

### Added

- **[ISBN barcode scan](https://prestomation.github.io/ha-home-keeper-library/docs/guide/scan-books).** Scan the ISBN barcode of each book with a
  phone. The book goes on the selected shelf with its details and cover from Open
  Library. Enter the ISBN by hand for a book with no barcode.
- **[Rooms and shelves](https://prestomation.github.io/ha-home-keeper-library/docs/guide/rooms-and-shelves).** Record the rooms, bookcases and
  shelves of the home. Each copy shows its shelf.
- **[Book search and filters](https://prestomation.github.io/ha-home-keeper-library/docs/guide/books).** Find a book by its title, author, ISBN,
  series or notes. Filter the library by room, shelf, reader, subject and reading status.
- **[Reading status and notes](https://prestomation.github.io/ha-home-keeper-library/docs/guide/book-detail).** Each person keeps a reading status, a
  rating, the page, the dates and private notes for each book. Each copy keeps its
  format, condition, price and value.
- **[Lent and borrowed books](https://prestomation.github.io/ha-home-keeper-library/docs/guide/loans).** Record the books that are lent out or
  borrowed. Each due date gets a Home Keeper task, and the completed task returns the book.
- **[Per-person wishlist](https://prestomation.github.io/ha-home-keeper-library/docs/guide/wishlist).** Each person has a wishlist. The books to buy go
  to a to-do list of that person.
- **[Goodreads and StoryGraph import](https://prestomation.github.io/ha-home-keeper-library/docs/guide/import-export).** Bring a reading history in
  from a Goodreads or StoryGraph CSV file, with a preview first. Export the library to a
  CSV file that both read.
- **[Dashboard card](https://prestomation.github.io/ha-home-keeper-library/docs/guide/dashboard-card).** Each user gets a dashboard card with their
  reading and their yearly goal. The card also shows the books to read next and the
  household activity.
- **[Per-person entities](https://prestomation.github.io/ha-home-keeper-library/docs/guide/services).** Each person gets a To read list and sensors for
  the books read this year and the books in progress.
- **[Services and events](https://prestomation.github.io/ha-home-keeper-library/docs/guide/services).** Each operation of the Library tab is a service
  for automations. Each change fires an event.
- **[People and privacy](https://prestomation.github.io/ha-home-keeper-library/docs/guide/people-and-privacy).** Prices, borrower names and private
  notes stay with the admins. Each person can stop sharing their reading status.
