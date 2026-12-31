"""Run with python -m unittest discover -s tests -p test_download_removal.py."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid


class CardEvents(QObject):
    def __init__(self, types):
        super().__init__()
        self.types = types
        self.windows = []

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.ParentChange, QEvent.Show):
            if isinstance(obj, self.types) and obj.isWindow():
                self.windows.append(type(obj).__name__)
        return False


class DownloadRemovalTest(unittest.TestCase):
    def test_remove_preserves_media_and_card_ownership(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ, APPDATA=folder, QT_QPA_PLATFORM="offscreen"
        ):
            # Nimbus resolves its profile paths at import time.
            from nimbus import config, ui
            from nimbus.downloader import DONE, PENDING, CANCELED, Job, Manager

            root = Path(folder)
            self.assertTrue(config.QUEUE_FILE.is_relative_to(root))
            app = QApplication.instance() or QApplication([])
            self.assertEqual(app.platformName(), "offscreen")
            window = ui.MainWindow()
            self.addCleanup(window.deleteLater)
            self.addCleanup(window.hide)
            manager = window.manager
            for key in ("a", "b", "c"):
                path = root / f"{key}.mp4"
                path.write_bytes(b"sample")
                manager.jobs[key] = Job(
                    key, "https://example.invalid/", "video", "720p",
                    folder, status=DONE, filepath=str(path),
                )
                manager.order.append(key)
            manager.save()
            window.pages.setCurrentWidget(window.page_dl)
            window.show()
            app.processEvents()

            downloads, media = window.page_dl, window.page_media
            events = CardEvents((ui.DownloadCard, ui.MediaCard, ui.MediaTile))
            app.installEventFilter(events)
            self.addCleanup(app.removeEventFilter, events)
            kept, removed = downloads.cards["a"], downloads.cards["b"]
            with patch.object(downloads, "rebuild", wraps=downloads.rebuild) as dl, \
                    patch.object(media, "rebuild", wraps=media.rebuild) as library:
                removed.b_remove.click()
                app.processEvents()
                app.sendPostedEvents(None, QEvent.DeferredDelete)
                self.assertEqual(events.windows, [])
                dl.assert_called_once_with()
                library.assert_called_once_with()

            self.assertFalse(isValid(removed))
            self.assertIs(downloads.cards["a"], kept)
            self.assertEqual(list(downloads.cards), ["a", "c"])
            self.assertEqual(set(media.cards), {"a", "b", "c"})
            restored = Manager()
            restored.load()
            self.assertTrue(restored.jobs["b"].hidden)
            self.assertEqual((root / "b.mp4").read_bytes(), b"sample")

            manager.jobs["a"].status = PENDING
            with patch.object(downloads, "rebuild", wraps=downloads.rebuild) as dl:
                kept.b_remove.click()
                dl.assert_called_once_with()
            self.assertEqual(manager.jobs["a"].status, CANCELED)
            window.clear_finished()
            app.processEvents()
            self.assertFalse(downloads.cards)
            self.assertTrue(downloads.empty.isVisible())
            self.assertEqual(events.windows, [])
