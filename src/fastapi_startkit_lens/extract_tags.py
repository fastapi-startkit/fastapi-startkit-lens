from fastapi_startkit_lens.entry_type import EntryType


class ExtractTags:

    @staticmethod
    def From(entry) -> list[str]:
        if entry.type == EntryType.REQUEST:
            return ExtractTags._request(entry.content)

        if entry.type == EntryType.EXCEPTION:
            return ExtractTags._exception(entry.content)

        if entry.type == EntryType.QUERY:
            return ExtractTags._query(entry.content)

        if entry.type == EntryType.JOB:
            return ExtractTags._job(entry.content)

        if entry.type == EntryType.LOG:
            return [f"level:{str(entry.content.get('level')).lower()}"]

        return []

    @staticmethod
    def _request(content: dict) -> list[str]:
        tags = [f"status:{content.get('status_code')}", f"method:{content.get('method')}"]

        user_id = content.get("user_id")
        if user_id is not None:
            tags.append(f"user:{user_id}")

        status = content.get("status_code") or 0
        if status >= 500:
            tags.append("server-error")
        elif status >= 400:
            tags.append("client-error")

        return tags

    @staticmethod
    def _exception(content: dict) -> list[str]:
        return [f"exception:{content.get('class')}"]

    @staticmethod
    def _query(content: dict) -> list[str]:
        return ["slow"] if content.get("slow") else []

    @staticmethod
    def _job(content: dict) -> list[str]:
        return [f"job:{content.get('name')}", f"status:{content.get('status')}"]
