from copy import deepcopy

class StorageConflict(RuntimeError):
    pass

_MISSING = object()

def merge_store(base, local, latest):
    """Three-way merge: only apply local edits, preserving unrelated remote writes."""
    if local == base:
        return deepcopy(latest)
    if latest == base or latest == local:
        return deepcopy(local)
    if all(isinstance(x, dict) for x in (base, local, latest)):
        result = deepcopy(latest)
        for key in base.keys() | local.keys():
            before, after, remote = base.get(key, _MISSING), local.get(key, _MISSING), latest.get(key, _MISSING)
            if before == after:
                continue
            if after is _MISSING:
                if remote != before and remote is not _MISSING:
                    raise StorageConflict('Concurrent deletion conflict')
                result.pop(key, None)
            elif before is _MISSING:
                if remote is not _MISSING and remote != after:
                    raise StorageConflict('Concurrent insertion conflict')
                result[key] = deepcopy(after)
            elif remote is _MISSING:
                raise StorageConflict('Record was concurrently removed')
            else:
                result[key] = merge_store(before, after, remote)
        return result
    if all(isinstance(x, list) for x in (base, local, latest)):
        rows = base + local + latest
        identity = next((k for k in ('code', 'id') if rows and all(isinstance(r, dict) and k in r for r in rows)), None)
        if identity:
            def index(items):
                values = {str(r[identity]): r for r in items}
                if len(values) != len(items):
                    raise StorageConflict('Duplicate record identity')
                return values
            merged = merge_store(index(base), index(local), index(latest))
            return list(merged.values())
        if local[:len(base)] == base and latest[:len(base)] == base:
            return deepcopy(latest + [r for r in local[len(base):] if r not in latest[len(base):]])
    raise StorageConflict('Concurrent updates to the same value; reload and retry')
