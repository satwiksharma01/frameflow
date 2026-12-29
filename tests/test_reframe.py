"""Keeping the speaker in a vertical crop: when the window moves, and how far."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project import reframe
from project.media import _find_tool

FRAME, SOURCE = (1080, 1920), (1280, 720)      # a 720p recording in a 9:16 frame
WHOLE = (0, 1280)


def offset(centre):
    """The picture's offset that centres the window on `centre` (source px)."""
    return round((640 - centre) / 405, 6)        # scale 1920/720; window 405 px wide


def faces(*spans):
    """(seconds, x) spans -> a sample every quarter second."""
    out, t = [], 0.0
    for seconds, x in spans:
        for _ in range(int(seconds * reframe.SAMPLE_FPS)):
            out.append((t, x))
            t += 1 / reframe.SAMPLE_FPS
    return out


class TestCropKeys(unittest.TestCase):
    def test_a_still_speaker_gets_one_framing(self):
        self.assertEqual(reframe.crop_keys(faces((20, 700)), FRAME, SOURCE, WHOLE),
                         [{"at": 0.0, "value": offset(700)}])

    def test_a_glance_aside_does_not_move_the_window(self):
        keys = reframe.crop_keys(faces((5, 640), (1, 900), (5, 640)), FRAME, SOURCE, WHOLE)
        self.assertEqual(keys, [{"at": 0.0, "value": 0.0}])

    def test_moving_across_the_room_is_one_smooth_move(self):
        keys = reframe.crop_keys(faces((10, 500), (10, 900)), FRAME, SOURCE, WHOLE)
        self.assertEqual(keys, [{"at": 0.0, "value": offset(500)},
                                {"at": 10.0, "value": offset(500)},
                                {"at": 10.0 + reframe.MOVE_SECONDS, "value": offset(900)}])

    def test_the_framing_is_where_the_speaker_usually_is_not_where_they_started(self):
        keys = reframe.crop_keys(faces((2, 560), (18, 650)), FRAME, SOURCE, WHOLE)
        self.assertEqual(keys, [{"at": 0.0, "value": offset(650)}])

    def test_black_bars_never_come_into_view(self):
        """The picture is 386-894 px wide: the window's centre stays within 588.5-691.5."""
        keys = reframe.crop_keys(faces((10, 950)), FRAME, SOURCE, (386, 894))
        self.assertEqual(keys, [{"at": 0.0, "value": offset(691.5)}])

    def test_no_face_centres_the_picture(self):
        keys = reframe.crop_keys(faces((10, None)), FRAME, SOURCE, (300, 1100))
        self.assertEqual(keys, [{"at": 0.0, "value": offset(700)}])


class TestTheSpeakerInACrowd(unittest.TestCase):
    """Faces as (centre, width). On Kennedy's Rice speech the detector misses him when he looks down, and finds people
    behind him, whose faces are smaller."""

    def test_a_face_in_the_crowd_is_not_taken_for_a_speaker_who_looks_down(self):
        crowd = [(80, 57), (480, 60), (540, 54)]
        faces = [(n / 4, crowd + ([(340, 80)] if n % 40 < 12 else [])) for n in range(240)]      # seen 3 s in 10
        centres = reframe.speaker(faces)
        self.assertEqual({x for _, x in centres}, {340, None})
        self.assertEqual(len(reframe.crop_keys(centres, (1080, 1920), (640, 480), (0, 640))), 1)

    def test_a_speaker_further_away_later_on_is_followed_there(self):
        faces = [(n / 4, [(200, 100)] if n < 240 else [(400, 50)]) for n in range(480)]
        self.assertEqual([x for t, x in reframe.speaker(faces) if t > 80], [400] * 159)

    def test_a_face_as_large_but_far_from_where_the_speaker_is_is_someone_else(self):
        faces = [(n / 4, [(570, 72), (90, 55)] + ([(340, 80)] if n % 10 < 6 else [])) for n in range(240)]
        self.assertEqual({x for _, x in reframe.speaker(faces)}, {340, None})

    def test_a_speaker_alone_is_followed_however_far_they_walk(self):
        faces = [(n / 4, [(100 + 440 * (n // 8 % 2), 80)]) for n in range(240)]
        self.assertNotIn(None, [x for _, x in reframe.speaker(faces)])

    def test_a_face_is_measured_in_the_recordings_own_pixels(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch("cv2.CascadeClassifier") as detector, \
                mock.patch.object(reframe, "speaker", side_effect=lambda faces: faces):
            detector.return_value.detectMultiScale.return_value = [(100, 50, 40, 40)]     # in a frame 640 wide
            video = Path(tmp) / "wide.mp4"
            subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=s=1920x1080:r=4:d=0.5",
                            str(video)], check=True)
            self.assertEqual(reframe.face_centres(video)[0], (0.0, [(360.0, 120.0)]))

    def test_the_nearest_of_two_people_is_the_speaker(self):
        self.assertEqual(reframe.speaker([(0.0, [(100, 70), (400, 80)]), (0.25, [])]), [(0.0, 400), (0.25, None)])


class TestPerClip(unittest.TestCase):
    KEYS = [{"at": 0.0, "value": 0.3}, {"at": 10.0, "value": 0.3}, {"at": 11.0, "value": -0.1}]

    def test_a_clip_where_the_window_holds_still_gets_one_value(self):
        self.assertEqual(reframe.clip_offset(self.KEYS, 2.0, 8.0), 0.3)
        self.assertEqual(reframe.clip_offset(self.KEYS, 12.0, 20.0), -0.1)

    def test_a_clip_across_a_move_starts_where_the_window_is(self):
        self.assertEqual(reframe.clip_offset(self.KEYS, 9.0, 10.5),
                         [{"at": 9.0, "value": 0.3}, {"at": 10.0, "value": 0.3}, {"at": 10.5, "value": 0.1}])

    def test_only_filled_clips_follow(self):
        ir = {"tracks": [{"id": "V1", "type": "video", "clips": [
            {"source_in": 9.0, "source_out": 12.0, "transform": {"fill": True}},
            {"source_in": 2.0, "source_out": 4.0, "transform": {"fill": True}},
            {"source_in": 2.0, "source_out": 4.0}]}]}
        self.assertEqual(reframe.follow(ir, [{"at": 0.0, "value": 0.0}, {"at": 10.0, "value": 0.0},
                                             {"at": 11.0, "value": -0.1}]), 1)
        moving, still, fitted = ir["tracks"][0]["clips"]
        self.assertEqual(moving["transform"]["position"]["x"][-1], {"at": 11.0, "value": -0.1})
        self.assertEqual(still["transform"], {"fill": True})                 # centred: no position
        self.assertNotIn("transform", fitted)


if __name__ == "__main__":
    unittest.main()
