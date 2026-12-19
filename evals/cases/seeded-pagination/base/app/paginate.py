def paginate(items, page, per_page):
    """Return the items on a 1-indexed page."""
    start = (page - 1) * per_page
    return items[start:start + per_page]


def page_count(total, per_page):
    """Return how many pages are needed for `total` items."""
    return -(-total // per_page)