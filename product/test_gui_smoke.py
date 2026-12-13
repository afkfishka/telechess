"""UI construction regression; uses only a synthetic chat and no network."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
from gui import BrilliantApp


class GuiSmokeTests(unittest.TestCase):
    def test_main_window_renders_demo_and_can_close(self):
        app = BrilliantApp()
        try:
            app.update_idletasks()
            self.assertIn("БРИИИЛИАНТ", app.title())
            self.assertEqual(len(app.chats), 1)
            self.assertGreater(len(app.tree.get_children()), 0)
            self.assertEqual(app.chats[0].title, "Пример · вымышленный диалог")
            self.assertFalse(app.chat_enabled_var.get())
            self.assertFalse(app.cloud_opt_in.get())
        finally:
            app.close()


if __name__ == "__main__":
    unittest.main()
