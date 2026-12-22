import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import instagram_reel as reel
import review_reels


class AssetsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for key, value in [("APPROVED", self.root / "approved.json"), ("VIDEO_DIR", self.root)]:
            obj = patch.object(reel, key, value)
            obj.start()
            self.addCleanup(obj.stop)
        self.script = dict(id="sample", caption="old", publish_on="2026-12-20", voiceover=[{"text": "Речь"}]*6)
        self.video = self.root / "sample.mp4"
        self.video.write_bytes(b"approved")
        reel.write_json(reel.APPROVED, {"sample": {
            "publish_on": "2026-12-20", "reviewed_lines": 6,
            "script_sha256": reel.script_digest(self.script), "sha256": reel.digest(b"approved")}})

    def test_changed_script_and_video_block_container(self):
        with patch.object(reel, "graph") as graph:
            for changed in [dict(self.script, caption="new"), dict(self.script, id="../sample")]:
                with self.assertRaises(ValueError):
                    reel.prepare(changed, None, "uid", "unused")
            self.video.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                reel.approved_file(self.script)
            graph.assert_not_called()

    def test_verify_remote_bytes(self):
        with patch.object(reel, "check_upload"), patch.object(reel.subprocess, "check_output", return_value="abc"):
            with patch.object(reel, "http", return_value=(200, b"wrong")):
                with self.assertRaises(RuntimeError):
                    reel.approved_url(self.script)
            with patch.object(reel, "http", return_value=(200, b"approved")):
                url, checksum = reel.approved_url(self.script)
                self.assertIn("/abc/", url)
                self.assertEqual(checksum, reel.digest(b"approved"))

    def studio_script(self):
        script = dict(self.study(), studio={"product": "book"})
        cover = self.video.with_suffix(".jpg")
        cover.write_bytes(b"\xff\xd8art\xff\xd9")
        row = dict(script_sha256=reel.script_digest(script), reviewed_lines=11, duration=55,
                   publish_on=script["publish_on"], sha256=reel.digest(self.video.read_bytes()),
                   cover_sha256=reel.digest(cover.read_bytes()))
        reel.write_json(reel.APPROVED, {"sample": row})
        return script, cover

    def test_cover_is_mandatory_and_bound_to_approval(self):
        script, cover = self.studio_script()
        info = dict(streams=[dict(codec_name="mjpeg", width=1080, height=1920)])
        with patch.object(reel, "check_upload"), patch.object(reel.subprocess, "check_output",
                return_value=json.dumps(info)) as probe, patch.object(reel, "graph") as graph:
            reel.approved_file(script)
            probe.return_value = json.dumps(dict(streams=[dict(codec_name="mjpeg", width=1920, height=1080)]))
            with self.assertRaises(ValueError):
                reel.approved_file(script)
            probe.return_value = json.dumps(info)
            cover.write_bytes(b"\xff\xd8other\xff\xd9")
            with self.assertRaises(ValueError):
                reel.prepare(script, None, "uid", "unused")
            cover.unlink()
            with self.assertRaises(ValueError):
                reel.prepare(script, None, "uid", "unused")
            graph.assert_not_called()

    def test_cover_remote_mismatch_aborts_before_container(self):
        script, cover = self.studio_script()
        with patch.object(reel, "approved_file", return_value=(self.video, reel.digest(b"approved"))), \
                patch.object(reel.subprocess, "check_output", return_value="abc"), \
                patch.object(reel, "http", side_effect=[(200, b"approved"), (200, b"other")]), \
                patch.object(reel, "graph") as graph:
            with self.assertRaises(RuntimeError):
                reel.prepare(script, None, "uid", "unused")
            graph.assert_not_called()

    def test_studio_poster_uses_same_revision_as_movie(self):
        script, cover = self.studio_script()
        with patch.object(reel, "approved_file", return_value=(self.video, reel.digest(b"approved"))), \
                patch.object(reel.subprocess, "check_output", return_value="abc"), \
                patch.object(reel, "http", side_effect=[(200, b"approved"), (200, cover.read_bytes())]), \
                patch.object(reel, "write_json"), patch.object(reel, "commit_and_push"), \
                patch.object(reel, "graph", return_value={"id": "test"}) as graph:
            reel.prepare(script, reel.date.fromisoformat(script["publish_on"]), "uid", "unused")
            args = graph.call_args.kwargs
            self.assertNotIn("thumb_offset", args)
            self.assertIn("/abc/", args["video_url"])
            self.assertEqual(args["video_url"][:-4]+".jpg", args["cover_url"])

    def test_missing_approval_or_file(self):
        reel.write_json(reel.APPROVED, {})
        with self.assertRaises(ValueError):
            reel.approved_file(self.script)
        self.video.unlink()
        with self.assertRaises(ValueError):
            reel.approved_file(self.script)

    def study(self, duration=55, count=11):
        cuts = [round(i * (duration - .9) / count, 2) for i in range(count+1)]
        scenes = [dict(type="study", step=i+1,
                       view="cover" if not i else "close" if i == count-1 else "result")
                  for i in range(count)]
        return dict(self.script, scenes=scenes, cuts=cuts, duration=duration,
                    voiceover=[dict(at=t+.35, text="Проверка") for t in cuts[:-1]])

    def test_duration_and_line_count_bound_to_approval(self):
        for length, count in [(30, 9), (55, 11), (55, 12)]:
            with self.subTest(length=length, count=count), patch.object(reel, "check_upload") as verify:
                script = self.study(length, count)
                row = dict(script_sha256=reel.script_digest(script), reviewed_lines=count, duration=length,
                           publish_on=script["publish_on"], sha256=reel.digest(self.video.read_bytes()))
                reel.write_json(reel.APPROVED, {"sample": row})
                reel.approved_file(script)
                verify.assert_called_once_with(self.video, length)
                for bad in (dict(row, duration=85-length), dict(row, reviewed_lines=6)):
                    reel.write_json(reel.APPROVED, {"sample": bad})
                    with self.assertRaises(ValueError):
                        reel.approved_file(script)

    def test_reject_invalid_scene_counts_cuts_and_voice_alignment(self):
        script = self.study()
        for bad in [self.study(count=8), self.study(count=13), dict(script, duration=50),
                    dict(script, cuts=[0, 1.99]+script["cuts"][2:]),
                    dict(script, cuts=script["cuts"][:-1]+[55]),
                    dict(script, voiceover=script["voiceover"][:-1])]:
            with self.assertRaises(ValueError):
                reel.timing(bad)
        script["voiceover"][2]["at"] = script["cuts"][3]
        with self.assertRaises(ValueError):
            reel.timing(script)

    def test_fail_closed_on_mismatched_sound_or_frame_count(self):
        self.video.write_bytes(b"\0\0\0\x08moov")
        audio = dict(codec_type="audio", codec_name="aac", channels=2, sample_rate="44100",
                     bit_rate="128000", duration="55.02")
        video = dict(codec_type="video", codec_name="h264", width=1080, height=1920, duration="55",
                     pix_fmt="yuv420p", r_frame_rate="30/1", nb_frames="1650")
        with patch.object(reel.subprocess, "check_output") as probe:
            probe.return_value = json.dumps({"streams": [video, audio]})
            reel.check_upload(self.video, 55)
            for stream in (dict(video, nb_frames="900"), dict(video, duration="30"), dict(audio, duration="30")):
                probe.return_value = json.dumps({"streams": [stream, audio] if stream["codec_type"] == "video"
                                                     else [video, stream]})
                with self.assertRaises(ValueError):
                    reel.check_upload(self.video, 55)


class InvitationTest(unittest.TestCase):
    def setUp(self):
        self.offer = "В Jupiter подберём авторов и пришлём список с ценами. Напишите «БЛОГЕР» в комментариях."
        self.script = dict(id="sample", publish_on="2026-12-23", series="test", caption=self.offer,
                           scenes=[dict(view="close", title="Подбор блогеров", foot="Список с ценами",
                                        label="Напишите в комментариях", price="«БЛОГЕР»")],
                           voiceover=[dict(text="Напиши́те «бло́гер» в комментариях.",
                                           caption="Напишите «блогер» в комментариях.")])

    def test_existing_assets_and_stress_marks(self):
        review_reels.check_invitation(self.script)
        review_reels.check_invitation(dict(publish_on="2026-12-22"))

    def test_wrong_word_in_each_place_and_truncation(self):
        close, last = self.script["scenes"][0], self.script["voiceover"][0]
        for edit in [
                dict(scenes=[dict(close, price="«КЛИК»")]),
                dict(voiceover=[dict(last, text="Напишите «клик» в комментариях.")]),
                dict(voiceover=[dict(last, caption="Напишите «клик» в комментариях.")]),
                dict(caption=self.offer.replace("БЛОГЕР", "КЛИК")),
                dict(caption=self.offer + "\n\n" + self.offer),
                dict(caption="Я" * 2160 + "\n\n" + self.offer),
                dict(caption=self.offer.replace("В Jupiter", "Мы"))]:
            with self.subTest(field=next(iter(edit))), self.assertRaises(ValueError):
                review_reels.check_invitation(dict(self.script, **edit))

    def test_missing_direct_template(self):
        with patch.object(review_reels.replies, "templates", return_value={}):
            with self.assertRaisesRegex(ValueError, "Директе"):
                review_reels.check_invitation(self.script)
