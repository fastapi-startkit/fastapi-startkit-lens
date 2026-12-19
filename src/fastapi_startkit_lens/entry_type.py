class EntryType:

    EXCEPTION = "exception"
    JOB = "job"
    LOG = "log"
    OUTGOING = "outgoing"
    QUERY = "query"
    REQUEST = "request"

    @classmethod
    def all(cls) -> list[str]:
        return [cls.REQUEST, cls.JOB, cls.QUERY, cls.EXCEPTION, cls.LOG]
