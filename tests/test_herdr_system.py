import importlib.util
from pathlib import Path
import unittest
from unittest.mock import Mock, call, patch

spec = importlib.util.spec_from_file_location('system', Path(__file__).resolve().parents[1] / 'mods/my-files/system.py')
system = importlib.util.module_from_spec(spec)
spec.loader.exec_module(system)


class ClipboardTests(unittest.TestCase):
    def test_set_uses_window_owner_and_transfers_unicode_memory(self):
        win32 = Mock()
        win32.user32.CreateWindowExW.return_value = 123
        win32.kernel32.GlobalAlloc.return_value = 456
        win32.kernel32.GlobalLock.return_value = 789
        with patch.object(system, 'api', return_value=(win32.ctypes, win32.user32, win32.kernel32)):
            system.clipboard_set('\u0430')
        self.assertIn(call.ctypes.memmove(789, b'0\x04\x00\x00', 4), win32.mock_calls)
        self.assertEqual(win32.user32.mock_calls[1:], [
            call.OpenClipboard(123), call.EmptyClipboard(), call.SetClipboardData(system.CF_UNICODETEXT, 456),
            call.CloseClipboard(), call.DestroyWindow(123),
        ])
        win32.kernel32.GlobalFree.assert_not_called()

    def test_failed_empty_releases_memory_and_window(self):
        ctypes, user32, kernel32 = Mock(), Mock(), Mock()
        user32.EmptyClipboard.return_value = False
        with patch.object(system, 'api', return_value=(ctypes, user32, kernel32)), self.assertRaises(ValueError):
            system.clipboard_set('text')
        user32.SetClipboardData.assert_not_called()
        kernel32.GlobalFree.assert_called_once_with(kernel32.GlobalAlloc.return_value)
        user32.CloseClipboard.assert_called_once_with()
        user32.DestroyWindow.assert_called_once_with(user32.CreateWindowExW.return_value)
