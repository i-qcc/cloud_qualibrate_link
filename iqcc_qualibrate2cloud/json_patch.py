"""Minimal RFC 6902 JSON patch: diff two JSON documents and apply a patch.

Only the operations needed to describe a change between two documents are
produced and applied: ``add``, ``remove`` and ``replace``. Dicts are diffed
key by key. Lists of equal length are diffed item by item; lists whose length
changed are replaced as a whole, which keeps the patch unambiguous.
"""

import copy
import hashlib
import json


def _escape(token: str) -> str:
    return str(token).replace("~", "~0").replace("/", "~1")


def _unescape(token: str) -> str:
    return token.replace("~1", "/").replace("~0", "~")


def make_patch(old, new, path: str = "") -> list[dict]:
    """Return the RFC 6902 operations that turn ``old`` into ``new``.

    Args:
        old: The reference JSON document.
        new: The target JSON document.
        path: JSON pointer of the current position (used for recursion).

    Returns:
        list[dict]: The patch operations, empty if the documents are equal.
    """
    if type(old) is type(new) and isinstance(old, dict):
        ops = []
        for key in old:
            child = f"{path}/{_escape(key)}"
            if key not in new:
                ops.append({"op": "remove", "path": child})
            else:
                ops.extend(make_patch(old[key], new[key], child))
        for key in new:
            if key not in old:
                ops.append(
                    {
                        "op": "add",
                        "path": f"{path}/{_escape(key)}",
                        "value": new[key],
                    }
                )
        return ops
    if (
        type(old) is type(new)
        and isinstance(old, list)
        and len(old) == len(new)
    ):
        ops = []
        for i, (a, b) in enumerate(zip(old, new)):
            ops.extend(make_patch(a, b, f"{path}/{i}"))
        return ops
    # Compare type as well as value so 1 vs 1.0 vs True are kept distinct.
    if type(old) is type(new) and old == new:
        return []
    return [{"op": "replace", "path": path, "value": new}]


def apply_patch(doc, patch: list[dict]):
    """Apply RFC 6902 ``add`` / ``remove`` / ``replace`` operations.

    Args:
        doc: The reference JSON document (not modified).
        patch: The operations produced by ``make_patch``.

    Returns:
        The patched document.
    """
    doc = copy.deepcopy(doc)
    for op in patch:
        if op["path"] == "":
            if op["op"] == "remove":
                raise ValueError("Cannot remove the document root")
            doc = copy.deepcopy(op["value"])
            continue
        *parents, last = [_unescape(t) for t in op["path"].split("/")[1:]]
        target = doc
        for token in parents:
            target = target[int(token) if isinstance(target, list) else token]
        if isinstance(target, list):
            index = len(target) if last == "-" else int(last)
            if op["op"] == "add":
                target.insert(index, copy.deepcopy(op["value"]))
            elif op["op"] == "remove":
                del target[index]
            elif op["op"] == "replace":
                target[index] = copy.deepcopy(op["value"])
            else:
                raise ValueError(f"Unsupported patch op {op['op']!r}")
        else:
            if op["op"] in ("add", "replace"):
                if op["op"] == "replace" and last not in target:
                    raise ValueError(f"Path {op['path']} does not exist")
                target[last] = copy.deepcopy(op["value"])
            elif op["op"] == "remove":
                del target[last]
            else:
                raise ValueError(f"Unsupported patch op {op['op']!r}")
    return doc


def json_sha256(doc) -> str:
    """Hash a JSON document independent of key order and formatting."""
    canonical = json.dumps(
        doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
