"""Store the widget's last dock independently of the scene library."""

import json

from .scenes import _atomic_write


def load_position(path):
    if path is None:
        return None
    try:
        value = json.loads(path.read_bytes())
        x, y = value["monitor_point"]
        side, fraction = value["side"], value["height_fraction"]
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return None
    if any(type(n) is not int or not -(2**31) <= n < 2**31 for n in (x, y)):
        return None
    if side not in ("left", "right"):
        return None
    if type(fraction) not in (int, float) or not 0 <= fraction <= 1:
        return None
    return x, y, side, fraction


def save_position(path, x, y, side, fraction):
    if path is None:
        return
    placement = {"monitor_point": [x, y], "side": side, "height_fraction": fraction}
    _atomic_write(path, json.dumps(placement).encode("utf-8"))
