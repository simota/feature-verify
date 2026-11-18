"""Typed, lossless JSON comparison rows for a review presentation.

These rows explain recorded values; they never change a checkpoint or criterion
verdict. Containers have one structure row followed by every child, so neither a
deep object nor a long array needs to be shortened to fit a comparison card.
The caller owns wrapping, pagination, translated labels and ASS escaping.
"""
import json

from scenarios import exact_equal, json_value
from vrecord import RecordError


MISSING = object()
MAX_TEXT = 200_000


def value_type(value):
    """Return the JSON type without treating bool as a Python integer."""
    if value is MISSING:
        return "missing"
    if value is None:
        return "null"
    if type(value) is bool:
        return "boolean"
    if type(value) in (int, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    return "object"


def _display(value, missing_label):
    if value is MISSING:
        # An unquoted marker cannot be confused with any captured JSON string.
        return "[" + missing_label + "]"
    if isinstance(value, (dict, list)):
        return "{} ({})".format(value_type(value), len(value))
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _children(value):
    if isinstance(value, dict):
        return [("[" + json.dumps(key, ensure_ascii=False) + "]", value[key])
                for key in sorted(value)]
    if isinstance(value, list):
        return [("[{}]".format(index), child) for index, child in enumerate(value)]
    return []


def comparison_rows(expected, actual=MISSING, missing_label="MISSING", max_text=MAX_TEXT):
    """Align every JSON node by an unambiguous, quoted-key path.

    Each row contains ``path``, ``expected`` and ``actual`` display strings,
    ``expected_type``/``actual_type`` and ``status`` (equal/different/missing).
    A container cell is a structural header, e.g. ``object (2)``; every key or
    index then receives its own row. Thus an empty object, empty array and absent
    node remain distinct, and complete values can be recovered from the typed
    paths and scalar JSON. Array indices align by position, without reordering.

    MISSING is a separate sentinel, never None or a falsy fallback. Pass a
    translated missing_label such as "NOT CAPTURED" for an uncollected actual.
    Display differences use the same exact JSON comparison as scenarios.py,
    but they are explanatory information, not new verification results.

    Refuse overlarge input/output rather than return a truncated comparison.
    The output bound also covers repeated long paths in deeply nested objects.
    """
    if type(max_text) is not int or max_text <= 0:
        raise ValueError("max_text must be a positive integer")
    input_size = 0
    for name, value in (("expected", expected), ("actual", actual)):
        if value is not MISSING:
            json_value(value, "review comparison " + name)
            input_size += len(json.dumps(value, ensure_ascii=False, allow_nan=False))
    if input_size > max_text:
        raise RecordError("comparison text is too large for a complete review video")
    rows = []
    output_size = 0

    def visit(path, left, right):
        nonlocal output_size
        status = ("missing" if left is MISSING or right is MISSING else
                  "equal" if exact_equal(left, right) else "different")
        row = {"path": path, "expected": _display(left, missing_label),
               "actual": _display(right, missing_label), "status": status,
               "expected_type": value_type(left), "actual_type": value_type(right)}
        output_size += sum(len(row[key]) for key in ("path", "expected", "actual"))
        if output_size > max_text:
            raise RecordError("comparison text is too large for a complete review video")
        rows.append(row)
        left_children, right_children = _children(left), _children(right)
        left_by_path, right_by_path = dict(left_children), dict(right_children)
        # Matching object keys are sorted; array indices retain numerical order.
        # Unlike string paths, ["0"] and [0] cannot collide in a type mismatch.
        keys = [key for key, _ in left_children]
        keys.extend(key for key, _ in right_children if key not in left_by_path)
        for key in keys:
            visit(path + key, left_by_path.get(key, MISSING), right_by_path.get(key, MISSING))

    visit("$", expected, actual)
    return rows
