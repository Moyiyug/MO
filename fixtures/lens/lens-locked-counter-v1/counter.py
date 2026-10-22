from threading import Lock


class Counter:
    def __init__(self):
        self._lock = Lock()
        self._value = 0

    def increment(self):
        with self._lock:
            self._value += 1
            return self._value

    def read(self):
        with self._lock:
            return self._value
