class RetryableError(Exception):
    pass


def run(send, item):
    for attempt in range(3):
        try:
            send(item)
            return "sent"
        except RetryableError:
            if attempt == 2:
                raise
