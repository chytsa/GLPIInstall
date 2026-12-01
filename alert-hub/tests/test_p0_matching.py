import unittest

import _pathfix  # noqa: F401

from alert_hub.adapters.directory_monitor_stub import is_p0_path


class P0PathMatchingTests(unittest.TestCase):
    P0_PATHS = ["/etc", "/root", "C:\\Windows\\System32\\config"]

    def test_exact_match_is_p0(self):
        self.assertTrue(is_p0_path("/etc", self.P0_PATHS))

    def test_subpath_is_p0(self):
        self.assertTrue(is_p0_path("/etc/passwd", self.P0_PATHS))
        self.assertTrue(is_p0_path("/etc/ssh/sshd_config", self.P0_PATHS))

    def test_sibling_with_similar_prefix_is_not_p0(self):
        # "/etc2" 不應該被 "/etc" 前綴誤判
        self.assertFalse(is_p0_path("/etc2/passwd", self.P0_PATHS))

    def test_unrelated_path_is_not_p0(self):
        self.assertFalse(is_p0_path("/home/user/file.txt", self.P0_PATHS))

    def test_windows_path_with_backslashes_matches(self):
        self.assertTrue(
            is_p0_path("C:\\Windows\\System32\\config\\SAM", self.P0_PATHS)
        )

    def test_empty_p0_list_never_matches(self):
        self.assertFalse(is_p0_path("/etc/passwd", []))


if __name__ == "__main__":
    unittest.main()
