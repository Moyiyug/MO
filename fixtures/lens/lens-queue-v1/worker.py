from queue import pop


def run_tick(items, handler):
    item = pop(items)
    if item is None:
        return "idle"
    handler(item)
    return "done"
