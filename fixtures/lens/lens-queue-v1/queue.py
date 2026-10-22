from collections import deque

from config import capacity


def push(items: deque, item):
    if len(items) >= capacity():
        return False
    items.append(item)
    return True


def pop(items: deque):
    if not items:
        return None
    return items.popleft()
