"""Optional developer check. Use the real owner HTTP server with synthetic data only."""
from pathlib import Path
import subprocess
import unittest
from unittest.mock import call, patch

from test_anime_server import AnimeServerFixture
from test_suggestions import EPISODE, FILM_ROW, FILM, TV, SEND, SHOW, library


class LibraryBrowserTests(AnimeServerFixture):
    def exercise(self, browser, width):
        # The movie and series deliberately have the same title. One queue reply
        # goes missing in the browser and one add is uncertain on the Pi.
        feeds = {'films': [FILM_ROW], 'episodes': [EPISODE]}
        self.add.side_effect = [None, None, library.bridge.QueueError()]
        with patch.object(library.bridge, 'latest', side_effect=feeds.get):
            for item in (FILM, TV):
                self.app.change(dict(action='save_title', **item))
            self.app.change(dict(action='auto_releases', enabled=True))
            self.app.change(dict(action='follow', id=SHOW['id']))
            self.app.poll()
            self.add.assert_not_called()
            subprocess.run(['node', str(Path(__file__).with_suffix('.cjs')), self.socket, browser, str(width)],
                           timeout=60, check=True)
        self.assertEqual(self.add.call_args_list, [call(EPISODE['hash']), call(FILM_ROW['hash'], category='movie'),
                                                  call(SEND['hash'])])
        self.listed.assert_called_once_with(SEND['hash'])
        self.assertIsNone(self.app.snapshot()['pending'])

    def test_narrow_phone(self):
        self.exercise('webkit', 360)

    def test_desktop(self):
        self.exercise('chromium', 1160)


if __name__ == '__main__':
    unittest.main()
