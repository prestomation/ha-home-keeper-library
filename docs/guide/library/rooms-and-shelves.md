# Rooms and shelves

The library supports a location for each copy. The location is a shelf of a bookcase in
a room. A search then shows the shelf of each book.

![The rooms of the home and the shelves of a bookcase](../../images/shelves-desktop.png)

## Add a room, a bookcase and shelves

1. Open the **Library** tab of the Home Keeper panel, and select **Rooms and shelves**.
2. Select **Add room**. Enter a name. As an option, link the room to a Home Assistant area.
3. Select the room, then **Add bookcase**. Enter a name and the number of shelves.
4. To add 1 more shelf later, select **Add shelf** on the bookcase.

Select **Show books** on a shelf to open the book list for that shelf. Select **Scan** on
a shelf to [scan books](scan-books.md) into it.

## Change or delete a location

- Select **Edit** on a room or a bookcase, or **Rename** on a shelf.
- Select **Delete** to delete it. If the shelf has copies, or the room or bookcase has
  shelves, the tab asks first. The copies on it then have no shelf.

## Items of another integration

Other integrations can keep items in the same locations as the books. An example is a companion
integration for movies and music. In the Library tab, each shelf shows the name of the integration
and the number of its items on that shelf. Select the number to open these items in their own tab.
The book list of 1 shelf shows the number too.

![The book list of a shelf, with the number of items of
another integration](../../images/shelf-books-shared-desktop.png)

![Shelves that show the number of items of
another integration](../../images/shelves-shared-desktop.png)

When an admin deletes a shelf, a bookcase or a room, the dialog counts these items next to the
copies. After the delete, the items stay in their own integration, with no shelf.

![The delete dialog of a shelf, with the
counts of copies and items](../../images/confirm-shelf-shared-desktop.png)

## Copies with no shelf

A copy can have no shelf, such as a copy that a scan added with no shelf selected. The
page shows the number of copies with no shelf. Select **Set shelf** to give a copy a shelf.

## Phone

![The Rooms and shelves page at phone width](../../images/shelves-mobile.png)

The page works at phone width. Select a room to open its bookcases.
