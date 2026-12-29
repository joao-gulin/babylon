"""Tests that need no service: python3 -m unittest discover tests"""
import pathlib, sys, time, unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'scripts'))
import look


def film(name, *streams):
    return {'Id': 'a-1', 'Name': name, 'Type': 'Movie', 'ProductionYear': 2000, 'Path': f'/m/{name}.mkv', 'MediaStreams': [{'Type': 'Video', 'Codec': 'hevc', 'Width': 1920, 'Height': 1080, 'VideoRangeType': 'SDR'}, *streams]}


SOUND = {'Type': 'Audio', 'Language': 'kor'}
INSIDE = {'Type': 'Subtitle', 'Language': 'eng', 'IsTextSubtitleStream': True}
PICTURES = {'Type': 'Subtitle', 'Language': 'por', 'IsTextSubtitleStream': False}
BESIDE = {'Type': 'Subtitle', 'Language': 'por', 'IsExternal': True, 'IsTextSubtitleStream': True}


class Files(unittest.TestCase):
    def look(self, words, items, picked=None, extraction=False):
        channel = {'id': 'c', 'number': 8, 'name': 'Films', 'startTime': (time.time() + 60) * 1000, 'streamSelectionProfileId': 'p'}
        def api(method, path, body=None):
            if path.endswith('/programming'):
                return {'programs': {'t1': {'program': {'externalId': 'a1'}}}, 'lineup': [{'type': 'content', 'id': 't1', 'duration': 1000}]}
            return {'/channels': [channel], '/stream-selection-profiles': [{'uuid': 'p', 'rules': ['r']}], '/ffmpeg-settings': {'enableSubtitleExtraction': extraction},
                    '/stream-selection-profiles/preview': {'selectedAudioStream': {'language': 'kor'}, 'selectedSubtitleStream': picked}}[path]
        with mock.patch.object(look.ch, 'api', api), mock.patch.object(look.su, 'ask', return_value={'Items': items}):
            return look.files(words)

    def test_what_is_in_the_file(self):
        f = self.look(['old', 'boy 2000'], [film('Old Boy', SOUND, INSIDE, PICTURES, BESIDE), film('Other')])
        self.assertEqual(f['found'], 1)
        f = f['files'][0]
        self.assertEqual((f['video'], f['sound'], f['subtitles_beside'], f['subtitles_inside']), ('hevc 1920x1080 SDR', ['kor'], ['por'], ['eng', 'por (pictures)']))
        self.assertEqual((f['next']['channel'], f['next']['plays']), (8, {'sound': 'kor', 'subtitles': None}))

    def test_subtitles_inside_are_not_shown(self):
        plays = lambda **k: self.look(['old'], [film('Old Boy', SOUND)], **k)['files'][0]['next']['plays']['subtitles_are_shown']
        self.assertFalse(plays(picked={'language': 'eng', 'type': 'embedded'}))
        self.assertTrue(plays(picked={'language': 'eng', 'type': 'embedded'}, extraction=True))
        self.assertTrue(plays(picked={'language': 'por', 'type': 'external'}))

    def test_nothing_found(self):
        self.assertEqual(self.look(['zzz'], [film('Old Boy')]), {'found': 0, 'files': []})
        self.assertRaises(SystemExit, look.files, [' '])


if __name__ == '__main__':
    unittest.main()
