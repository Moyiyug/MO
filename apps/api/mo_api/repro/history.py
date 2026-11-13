"""Stable keyset pagination over the deduplicated durable and live run projection."""
import base64
import json
import math


class InvalidCursor(ValueError):
    pass


def page(items: list[dict], *, limit=25, cursor=None, q='', status=None) -> dict:
    key = None
    query = q.strip().casefold()
    if cursor:
        try:
            value = json.loads(base64.urlsafe_b64decode(cursor.encode() + b'=' * (-len(cursor) % 4)))
            if (not isinstance(value, dict) or set(value) != {'v', 'started', 'id', 'q', 'status'}
                    or value['v'] != 1 or not isinstance(value['started'], (int, float))
                    or isinstance(value['started'], bool) or not math.isfinite(value['started'])
                    or not isinstance(value['id'], str) or not value['id']
                    or value['q'] != query or value['status'] != status):
                raise ValueError
            key = value['started'], value['id']
        except (ValueError, TypeError, UnicodeError) as exc:
            raise InvalidCursor('历史分页位置无效，请从第一页重新读取。') from exc
    matched = []
    for item in items:
        if status and item['status'] != status:
            continue
        plan = item.get('plan') or {}
        searchable = ' '.join(str(value or '') for value in (
            item.get('title'), item.get('repo_url'), item.get('paper_ref'), item.get('id'),
            item.get('summary'), plan.get('notes'), (plan.get('target') or {}).get('description'),
            (plan.get('experiment_design') or {}).get('objective'))).casefold()
        if query and query not in searchable:
            continue
        if key and (item['started'], item['id']) >= key:
            continue
        matched.append(item)
    result = matched[:limit]
    next_cursor = None
    if len(matched) > limit:
        last = result[-1]
        next_cursor = base64.urlsafe_b64encode(json.dumps(dict(v=1, started=last['started'], id=last['id'],
                                                              q=query, status=status), ensure_ascii=False).encode()).decode().rstrip('=')
    return dict(items=result, next_cursor=next_cursor)
