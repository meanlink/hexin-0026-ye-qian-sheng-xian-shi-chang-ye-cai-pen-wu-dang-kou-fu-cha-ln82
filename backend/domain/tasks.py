from core.errors import DomainError

from domain import screens


def run(conn, kind, payload):
    if kind != screens.TASK:
        raise DomainError(422, "Unrecognized spray room job")
    return screens.execute(conn, payload["shift_id"])
