import ctypes
import unittest
from unittest.mock import Mock, patch

from one_tap import glass


class GlassTests(unittest.TestCase):
    def test_rejected_widget_acrylic_restores_normal_client_frame(self):
        margins = []

        def extend(_, value):
            margin = ctypes.cast(value, ctypes.POINTER(glass._Margins)).contents
            margins.append((margin.left, margin.right, margin.top, margin.bottom))
            return 0

        apis = {
            "GetAncestor": lambda *args: 123,
            "DwmExtendFrameIntoClientArea": extend,
            "SetWindowCompositionAttribute": lambda *args: False,
        }
        with patch.object(glass, "_native", side_effect=lambda _, name, *args: apis.get(name)):
            self.assertFalse(glass.apply_glass(Mock()))
        self.assertEqual(margins, [(-1, -1, -1, -1), (0, 0, 0, 0)])
