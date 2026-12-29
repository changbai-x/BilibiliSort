"""移植自个人管家（2026-12-29）的功能回归测试"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bilibili_extractor import BilibiliExtractor
from config import ConfigManager, DEFAULT_CONFIG
from video_hub import VideoKnowledgeHub, sanitize_filename
import video_hub
import notebooklm_source_packer as packer
import sync_and_digest


class PortedFeaturesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bilisort_port_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sanitize_filename_cross_platform(self):
        self.assertEqual(sanitize_filename('a/b:c*d?"e<f>|g'), "a b c d e f g")
        self.assertEqual(sanitize_filename("  \n\t  "), "未命名视频")
        self.assertEqual(sanitize_filename("标题" * 60, max_len=10), "标题" * 5)

    def test_format_subtitles_for_obsidian_chunks(self):
        extractor = BilibiliExtractor.__new__(BilibiliExtractor)
        body = [
            {"from": 0, "content": "第一句"},
            {"from": 5, "content": "第二句"},
            {"from": 31, "content": "第三句"},
            {"from": "", "content": "   "},
        ]
        result = extractor.format_subtitles_for_obsidian(body, chunk_seconds=30)
        self.assertEqual(result, "**0:00** · 第一句 第二句\n\n**0:31** · 第三句")
        self.assertEqual(extractor.format_subtitles_for_obsidian([]), "")

    def test_config_defaults_are_cross_platform_and_isolated(self):
        cfg = ConfigManager.load_config()
        self.assertTrue(cfg["enable_ai_summary"])
        self.assertEqual(cfg["ai_backend"], "auto")
        self.assertNotIn("D:", cfg["obsidian_vault_dir"])
        self.assertIn("Clippings", cfg["obsidian_clippings_subdir"])
        cfg["selected_topics"].append({"name": "临时"})
        self.assertEqual(len(DEFAULT_CONFIG["selected_topics"]), 5)

    def test_ai_summary_disabled_and_short_transcript(self):
        hub = VideoKnowledgeHub.__new__(VideoKnowledgeHub)
        hub.enable_ai = False
        hub.cfg = {"ai_backend": "auto", "api_key": "k"}
        self.assertEqual(hub.summarize_transcript_with_ai({"transcript": "字" * 100}), "")

        hub.enable_ai = True
        self.assertEqual(hub.summarize_transcript_with_ai({"transcript": "短" * 10}), "")

        hub.cfg["ai_backend"] = "off"
        self.assertEqual(hub.summarize_transcript_with_ai({"transcript": "字" * 100}), "")

    def test_ai_summary_codex_fallback(self):
        hub = VideoKnowledgeHub.__new__(VideoKnowledgeHub)
        hub.enable_ai = True
        hub.cfg = {"ai_backend": "codex", "api_key": ""}
        with mock.patch.object(video_hub.shutil, "which", return_value="/usr/bin/codex"), \
             mock.patch.object(video_hub.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="### 核心结论\n要点")
            out = hub.summarize_transcript_with_ai({"title": "测试", "transcript": "字" * 100})
            self.assertIn("核心结论", out)
            self.assertEqual(run.call_args[0][0][-1], "-")

    def test_save_to_knowledge_base_and_obsidian_clippings(self):
        hub = VideoKnowledgeHub.__new__(VideoKnowledgeHub)
        hub.cfg = {
            "obsidian_vault_dir": self.tmp,
            "obsidian_clippings_subdir": os.path.join("00 Inbox", "Clippings"),
        }
        with mock.patch("video_hub.KNOWLEDGE_BASE_DIR", self.tmp):
            data = {
                "platform": "bilibili",
                "video_id": "BV1GJ411x7h7",
                "title": "测试:视频/标题",
                "author": "UP主",
                "description": "简介",
                "url": "https://www.bilibili.com/video/BV1GJ411x7h7",
                "source_type": "official_subtitle",
                "transcript": "[00:00] 原话",
                "transcript_obsidian": "**0:00** · 原话",
                "ai_summary": "### 核心结论\n结论一",
                "processed_at": "2026-12-29 10:00:00",
            }
            kb_file = hub.save_to_knowledge_base(data)
            clip_file = hub.save_to_obsidian_clippings(data)
            self.assertTrue(os.path.isfile(kb_file))
            self.assertTrue(os.path.isfile(clip_file))
            with open(kb_file, encoding="utf-8") as f:
                kb_text = f.read()
            with open(clip_file, encoding="utf-8") as f:
                clip_text = f.read()
            self.assertIn("AI 核心速览", kb_text)
            self.assertIn("**0:00** · 原话", clip_text)
            self.assertIn("player.bilibili.com", clip_text)
            self.assertIn("测试 视频 标题--", os.path.basename(clip_file))
            # 重复写不应覆盖
            self.assertEqual(hub.save_to_obsidian_clippings(data), clip_file)

    def test_processed_bvids_self_heal_and_atomic_merge(self):
        vault = os.path.join(self.tmp, "vault")
        os.makedirs(os.path.join(vault, "30 资源库", "07 外部资料"))
        open(os.path.join(vault, "30 资源库", "07 外部资料", "笔记_BV1GJ411x7h7.md"), "w").close()
        src = os.path.join(self.tmp, "sources")
        os.makedirs(src)
        open(os.path.join(src, "视频_BV1abc234567.md"), "w").close()

        with mock.patch.dict(os.environ, {"BILISORT_VAULT_ROOT": vault}), \
             mock.patch.object(packer, "NOTEBOOKLM_SOURCES_DIR", src), \
             mock.patch.object(packer, "PROCESSED_BVIDS_FILE", os.path.join(self.tmp, "processed_bvids.json")):
            with open(packer.PROCESSED_BVIDS_FILE, "w", encoding="utf-8") as f:
                f.write("{损坏的 json")
            self.assertEqual(packer.load_processed_bvids(), ["BV1GJ411x7h7", "BV1abc234567"])
            packer.save_processed_bvids(["BV1GJ411x7h7", "BV1zzz345678"])
            self.assertEqual(
                packer.load_processed_bvids(),
                ["BV1GJ411x7h7", "BV1abc234567", "BV1zzz345678"],
            )
            self.assertFalse(os.path.exists(packer.PROCESSED_BVIDS_FILE + ".tmp"))

    def test_sync_digest_uses_shared_processed_list(self):
        processed = os.path.join(self.tmp, "processed_bvids.json")
        with open(processed, "w", encoding="utf-8") as f:
            json.dump(["BV1GJ411x7h7"], f)
        with mock.patch.object(sync_and_digest, "PROCESSED_BVIDS_FILE", processed), \
             mock.patch.object(packer, "PROCESSED_BVIDS_FILE", processed):
            sync_and_digest.save_processed_bvids({"BV1GJ411x7h7", "BV1new123456"})
            with open(processed, encoding="utf-8") as f:
                self.assertEqual(json.load(f), ["BV1GJ411x7h7", "BV1new123456"])

    def test_ai_classify_filters_invalid_folders(self):
        import auto_classify_default as acd
        with mock.patch.object(acd, "invoke_ai_backend",
                               return_value='```json\n{"BV1GJ411x7h7": "AI与大模型实战", "BV2": "不存在的分类"}\n```'), \
             mock.patch.object(acd.ConfigManager, "load_config", return_value={"ai_backend": "auto"}):
            result = acd.classify_with_llm_or_codex(
                [{"bvid": "BV1GJ411x7h7", "owner": "UP", "title": "标题", "intro": ""}],
                ["AI与大模型实战"],
            )
            self.assertEqual(result, {"BV1GJ411x7h7": "AI与大模型实战"})


if __name__ == "__main__":
    unittest.main()
