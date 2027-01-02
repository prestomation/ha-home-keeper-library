# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/prestomation/ha-home-keeper-library/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                                                |    Stmts |     Miss |   Branch |   BrPart |   Cover |   Missing |
|-------------------------------------------------------------------- | -------: | -------: | -------: | -------: | ------: | --------: |
| custom\_components/home\_keeper\_library/\_\_init\_\_.py            |       82 |        0 |        6 |        1 |     99% | 127-\>132 |
| custom\_components/home\_keeper\_library/api\_surface.py            |       91 |        0 |        0 |        0 |    100% |           |
| custom\_components/home\_keeper\_library/backend\_i18n.py           |       58 |        3 |       12 |        1 |     94% | 65-66, 88 |
| custom\_components/home\_keeper\_library/book\_lookup.py            |      110 |       10 |       28 |        7 |     88% |56, 61, 89, 92-\>exit, 113, 130-\>exit, 140, 147-148, 151-152, 165 |
| custom\_components/home\_keeper\_library/card.py                    |       79 |       19 |       28 |        6 |     73% |59, 80-82, 84-85, 89, 102, 115, 122-133, 137, 157-158 |
| custom\_components/home\_keeper\_library/card\_resource.py          |       29 |        0 |        2 |        0 |    100% |           |
| custom\_components/home\_keeper\_library/config\_flow.py            |       72 |        1 |       14 |        1 |     98% |       125 |
| custom\_components/home\_keeper\_library/const.py                   |       87 |        0 |        0 |        0 |    100% |           |
| custom\_components/home\_keeper\_library/coordinator.py             |       62 |        0 |       10 |        1 |     99% | 115-\>113 |
| custom\_components/home\_keeper\_library/covers.py                  |      236 |       22 |       72 |       10 |     90% |89, 99, 109, 142, 158-159, 171-\>exit, 192, 207-208, 234, 261, 264, 270-272, 292-293, 320-321, 370, 379, 427 |
| custom\_components/home\_keeper\_library/csv\_io.py                 |      412 |        2 |      138 |        1 |     99% |  295, 490 |
| custom\_components/home\_keeper\_library/diagnostics.py             |       11 |        0 |        0 |        0 |    100% |           |
| custom\_components/home\_keeper\_library/entity.py                  |       50 |        1 |        8 |        1 |     97% |        62 |
| custom\_components/home\_keeper\_library/events.py                  |       40 |        0 |        0 |        0 |    100% |           |
| custom\_components/home\_keeper\_library/frontend\_assets.py        |       17 |        0 |        2 |        0 |    100% |           |
| custom\_components/home\_keeper\_library/home\_keeper.py            |      137 |        5 |       36 |        2 |     96% |144, 265, 283-285 |
| custom\_components/home\_keeper\_library/import\_export.py          |      516 |        2 |      200 |        3 |     99% |334-\>332, 587-590, 732-\>734 |
| custom\_components/home\_keeper\_library/isbn.py                    |       57 |        0 |       18 |        0 |    100% |           |
| custom\_components/home\_keeper\_library/loan\_sync.py              |      144 |        4 |       44 |        5 |     95% |117, 147, 184-\>exit, 221, 235 |
| custom\_components/home\_keeper\_library/loan\_tasks.py             |      164 |        0 |       50 |        0 |    100% |           |
| custom\_components/home\_keeper\_library/models.py                  |      635 |        0 |      360 |        0 |    100% |           |
| custom\_components/home\_keeper\_library/openlibrary.py             |      140 |        1 |       64 |        3 |     98% |131, 134-\>129, 142-\>141 |
| custom\_components/home\_keeper\_library/openlibrary\_account.py    |       51 |        6 |       12 |        3 |     86% |61, 91, 93-95, 102 |
| custom\_components/home\_keeper\_library/openlibrary\_client.py     |      153 |        6 |       48 |        7 |     94% |109, 156, 191-192, 200-\>exit, 217, 245-\>243, 252-\>255, 258-\>256, 268 |
| custom\_components/home\_keeper\_library/openlibrary\_contribute.py |       72 |        0 |       28 |        0 |    100% |           |
| custom\_components/home\_keeper\_library/pass\_runner.py            |       60 |        0 |       12 |        0 |    100% |           |
| custom\_components/home\_keeper\_library/passes.py                  |       29 |        0 |        2 |        0 |    100% |           |
| custom\_components/home\_keeper\_library/people.py                  |       36 |        3 |       10 |        3 |     87% |40, 56, 63 |
| custom\_components/home\_keeper\_library/projections.py             |      189 |        1 |       88 |        1 |     99% |       360 |
| custom\_components/home\_keeper\_library/sensor.py                  |       75 |        0 |        0 |        0 |    100% |           |
| custom\_components/home\_keeper\_library/services.py                |      577 |       18 |      158 |       14 |     96% |409-\>422, 415-416, 430-431, 435-\>434, 441, 504-505, 560-\>562, 616, 619, 718, 805-806, 809, 837, 883, 1077, 1106, 1108 |
| custom\_components/home\_keeper\_library/store.py                   |      498 |       23 |      142 |       24 |     93% |80, 117-\>exit, 133-134, 217, 241-\>243, 247, 274-\>276, 278, 293, 383, 395-\>397, 407-\>412, 438-\>440, 478-\>exit, 506, 586-590, 634, 679-\>693, 760, 768, 817, 819-\>825, 826-829, 831, 861, 879 |
| custom\_components/home\_keeper\_library/todo.py                    |      110 |       12 |       18 |        4 |     88% |123-125, 185, 205-206, 212, 217-218, 227, 230-231 |
| custom\_components/home\_keeper\_library/websocket\_api.py          |       73 |        6 |        8 |        2 |     90% |101-108, 124-125, 153-154 |
| custom\_components/home\_keeper\_library/wishlist.py                |      245 |        0 |      108 |        1 |     99% | 407-\>405 |
| custom\_components/home\_keeper\_library/wishlist\_sync.py          |      118 |        3 |       26 |        0 |     98% |   145-147 |
| **TOTAL**                                                           | **5515** |  **148** | **1752** |  **101** | **97%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/prestomation/ha-home-keeper-library/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/prestomation/ha-home-keeper-library/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/prestomation/ha-home-keeper-library/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/prestomation/ha-home-keeper-library/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Fprestomation%2Fha-home-keeper-library%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/prestomation/ha-home-keeper-library/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.