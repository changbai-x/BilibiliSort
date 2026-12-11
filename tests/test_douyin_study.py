import json
from pathlib import Path
import tempfile
import unittest

from douyin_study import prepare, export_notes


VIDEO_ID = "7554367014857461001"
OTHER_ID = "7714126788994410914"
SOURCE_TEXT = "聚焦省委、省政府各项重点文旅宣传任务，配合完成厅内各重点活动和新闻发布会的实时现场传播。"


class DouyinStudyTest(unittest.TestCase):
    def test_only_favorites_are_loaded_and_duplicate_ids_are_merged(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            archive = folder / "export.json"
            archive.write_text(json.dumps({"records": {
                "favorite_videos": [
                    {"videoId": VIDEO_ID, "title": "福建文旅作品"},
                    {"url": f"https://www.douyin.com/video/{VIDEO_ID}", "author": "福建省文化和旅游厅"},
                ],
                "liked_videos": {"收藏列表": [
                    {"videoId": OTHER_ID, "title": "故宫博物院，凝固的华夏史诗"}
                ]},
            }}, ensure_ascii=False), encoding="utf-8")

            result = prepare(archive)

            self.assertEqual([row["id"] for row in result["items"]], [VIDEO_ID])
            self.assertEqual(result["items"][0]["author"], "福建省文化和旅游厅")
            self.assertEqual(result["items"][0]["source"], "missing")

    def test_sidecar_text_is_preferred_to_caption(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            archive = folder / "export.json"
            archive.write_text(json.dumps({"收藏列表": [{
                "作品ID": VIDEO_ID,
                "作品标题": "福建文旅作品",
                "作品文案": "十一就跟着闽闽福建来",
            }]}, ensure_ascii=False), encoding="utf-8")
            (folder / f"{VIDEO_ID}.txt").write_text(SOURCE_TEXT, encoding="utf-8")

            row = prepare(archive, transcripts=folder)["items"][0]

            self.assertEqual(row["source"], "transcript")
            self.assertEqual(row["text"], SOURCE_TEXT)

    def test_export_checks_evidence_and_preserves_an_existing_note(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            packet = {"items": [{
                "id": VIDEO_ID, "title": "福建文旅作品", "author": "福建文旅",
                "url": f"https://www.douyin.com/video/{VIDEO_ID}",
                "source": "transcript", "text": SOURCE_TEXT,
            }]}
            insights = {VIDEO_ID: {"kind": "study", "topic": "文旅传播", "points": [{
                "point": "用现场传播覆盖重点活动和新闻发布会。",
                "evidence": "重点活动和新闻发布会的实时现场传播",
            }]}}
            result = export_notes(packet, insights, folder)
            self.assertEqual(len(result["written"]), 1)
            note = folder / f"抖音-{VIDEO_ID}.md"
            self.assertIn("重点活动和新闻发布会的实时现场传播", note.read_text(encoding="utf-8"))
            self.assertEqual(len(export_notes(packet, insights, folder)["existing"]), 1)
            insights[VIDEO_ID]["points"][0]["evidence"] = "故宫博物院"
            with self.assertRaisesRegex(ValueError, "原文"):
                export_notes(packet, insights, folder)

    def test_favorites_without_content_remain_pending(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            archive = folder / "favorites.txt"
            archive.write_text(f"复制打开抖音 https://www.douyin.com/video/{VIDEO_ID}\n", encoding="utf-8")
            packet = prepare(archive)
            self.assertEqual(packet["items"][0]["id"], VIDEO_ID)
            report = export_notes(packet, {}, folder)
            self.assertEqual(report["pending"], [VIDEO_ID])
            self.assertEqual(list(folder.glob("*.md")), [])

    def test_an_explicit_author_caption_can_also_be_the_title(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "export.json"
            row = {"videoId": VIDEO_ID, "title": SOURCE_TEXT,
                   "description": SOURCE_TEXT, "mediaType": {}}
            archive.write_text(json.dumps({"records": {"favorite_videos": [row]}}), encoding="utf-8")

            result = prepare(archive)

            self.assertEqual(result["items"][0]["text"], SOURCE_TEXT)
            self.assertEqual(result["items"][0]["source"], "caption")
