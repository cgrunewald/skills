"""Split work into batches."""


def batches(items, size):
    """Split a list into consecutive lists of at most `size` items, in order.

    Raises ValueError if size is less than 1. An empty list gives no batches.
    """
    if size < 1:
        raise ValueError("size must be at least 1")
    return [items[i:i + size] for i in range(0, len(items), size)]
