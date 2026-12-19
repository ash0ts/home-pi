"""Optional developer check. Use the real owner HTTP server with synthetic data only."""
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch

from test_anime_server import AnimeServerFixture, server
from test_books import cbz, png, JPEG, WEBP
from test_suggestions import EPISODE, FILM_ROW, FILM, TV, SEND, SHOW, library


class LibraryBrowserTests(AnimeServerFixture):
    def exercise(self, browser, width):
        # The movie and series deliberately have the same title. One queue reply
        # goes missing in the browser and one add is uncertain on the Pi.
        feeds = {'films': [FILM_ROW], 'episodes': [EPISODE]}
        self.add.side_effect = [None, None, library.bridge.QueueError()]
        comic = Path(self.socket).parent / 'Flight.cbz'
        comic.write_bytes(cbz(('1.png', png(24, 100)), ('2.jpg', JPEG), ('3.webp', WEBP)))
        disk = SimpleNamespace(total=100 << 30, free=45 << 30)
        episode = dict(number=7, title='The Seventh', url='https://www.webtoons.com/en/fantasy/synthetic/seven/viewer?title_no=91&episode_no=7')
        with patch.object(library.bridge, 'latest', side_effect=feeds.get), \
                patch.object(server.reader.books.shutil, 'disk_usage', return_value=disk), \
                patch.object(server.reader.bridge_client, 'chapters', return_value=[episode]), \
                patch.object(server.chat, 'available', return_value=True), \
                patch.object(self.http.chat, 'answer', return_value={'answer': '<b>Private reply</b>'}) as ask:
            for item in (FILM, TV):
                self.app.change(dict(action='save_title', **item))
            self.app.change(dict(action='auto_releases', enabled=True))
            self.app.change(dict(action='follow', id=SHOW['id']))
            self.app.poll()
            self.add.assert_not_called()
            subprocess.run(['node', str(Path(__file__).with_suffix('.cjs')), self.socket, browser, str(width), str(comic)],
                           timeout=60, check=True)
            ask.assert_called_once_with({'messages': [{'role': 'user', 'content': 'Private question'}]})
        self.assertEqual(self.add.call_args_list, [call(EPISODE['hash']), call(FILM_ROW['hash'], category='movie'),
                                                  call(SEND['hash'])])
        # One pending decision and one independent History readback.
        self.assertEqual(self.listed.call_args_list, [call(SEND['hash']), call(SEND['hash'])])
        self.assertIsNone(self.app.snapshot()['pending'])

    def test_narrow_phone(self):
        self.exercise('webkit', 360)

    def test_desktop(self):
        self.exercise('chromium', 1160)


if __name__ == '__main__':
    unittest.main()
