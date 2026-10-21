def capacity():
    value = 32
    if value <= 0:
        raise ValueError("capacity must be positive")
    return value
