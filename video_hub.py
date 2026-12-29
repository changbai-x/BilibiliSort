import os
import sys
import json
import re
import shutil
import subprocess
from datetime import datetime
from typing import Dict, Any, Optional

# 确保控制台支持 UTF-8 打印
if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

from bilibili_extractor import BilibiliExtractor
from douyin_extractor import DouyinExtractor
from config import ConfigManager

KNOWLEDGE_BASE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "knowledge_base")
TEMP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "temp")

os.makedirs(KNOWLEDGE_BASE_DIR, exist_ok=True)
os.makedirs(TEMP_DIR, exist_ok=True)


def sanitize_filename(name: str, max_len: int = 80) -> str:
    """清理文件名非法字符（跨平台安全），保留中英文、数字与常见标点"""
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', " ", name or "未命名视频").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned[:max_len].strip() or "未命名视频"


class VideoKnowledgeHub:
    """全域视频知识打通管道 (B站 + 抖音 -> 本地知识库 + Obsidian)"""

    def __init__(self, enable_ai: Optional[bool] = None):
        self.bili = BilibiliExtractor()
        self.douyin = DouyinExtractor()
        self._transcriber = None
        # 来源：个人管家（2026-12-29 移植）AI 摘要开关与后端配置
        self.cfg = ConfigManager.load_config()
        self.enable_ai = self.cfg.get("enable_ai_summary", True) if enable_ai is None else enable_ai

    @property
    def transcriber(self):
        if self._transcriber is None:
            # 延迟导入：faster_whisper 为可选转写依赖，未安装时不影响字幕/剪藏/AI 摘要链路
            from transcriber import AudioTranscriber
            self._transcriber = AudioTranscriber(model_size="base")
        return self._transcriber

    def identify_platform(self, input_text: str) -> Optional[str]:
        """识别链接来源平台"""
        if "bilibili.com" in input_text or "BV" in input_text or "b23.tv" in input_text:
            return "bilibili"
        if "douyin.com" in input_text or "iesdouyin.com" in input_text:
            return "douyin"
        return None

    def summarize_transcript_with_ai(self, data: Dict[str, Any]) -> str:
        """调用 API 或本机 Codex CLI 生成结构化中文速览，失败时返回空字符串"""
        if not self.enable_ai:
            return ""
        transcript = (data.get("transcript_obsidian") or data.get("transcript") or "").strip()
        if not transcript or len(transcript) < 60:
            return ""

        backend = (self.cfg.get("ai_backend") or "auto").lower()
        if backend == "off":
            return ""

        snippet = transcript[:12000]
        prompt = (
            "请根据下面视频信息与字幕文字稿，输出精炼客观的中文结构化笔记（仅输出 Markdown 正文，不要客套话）：\n"
            "1. 用 `### 核心结论` 列出 3-5 条最关键结论或观点；\n"
            "2. 用 `### 要点拆解` 按主题或时间线梳理 3-6 条可复用要点/数据/实操步骤。\n\n"
            f"标题：{data.get('title', '')}\n"
            f"作者：{data.get('author', '')}\n"
            f"简介：{data.get('description', '')}\n\n"
            f"字幕内容：\n{snippet}"
        )

        api_key = (self.cfg.get("api_key") or "").strip()
        if backend in ("auto", "api") and api_key:
            try:
                from openai import OpenAI
                client = OpenAI(
                    api_key=api_key,
                    base_url=self.cfg.get("base_url", "https://api.deepseek.com/v1"),
                    timeout=60.0,
                )
                resp = client.chat.completions.create(
                    model=self.cfg.get("model", "deepseek-chat"),
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.3,
                )
                text = (resp.choices[0].message.content or "").strip()
                if text:
                    print("[AI 提炼] 已通过 API 生成核心速览")
                    return text
            except Exception as e:
                print(f"[AI 提炼] API 调用失败，尝试回退: {e}")

        if backend in ("auto", "codex"):
            codex_bin = shutil.which("codex")
            if codex_bin:
                try:
                    print("[AI 提炼] 正在调用本机 Codex CLI 生成核心速览...")
                    cmd = [
                        codex_bin,
                        "exec", "--skip-git-repo-check", "--ephemeral", "-s", "read-only", "-"
                    ]
                    proc = subprocess.run(
                        cmd,
                        input=prompt,
                        text=True,
                        encoding="utf-8",
                        capture_output=True,
                        timeout=90,
                    )
                    out = (proc.stdout or "").strip()
                    if proc.returncode == 0 and out:
                        print("[AI 提炼] 已通过 Codex CLI 生成核心速览")
                        return out
                    print(f"[AI 提炼] Codex CLI 返回异常 (code={proc.returncode})，跳过摘要")
                except Exception as e:
                    print(f"[AI 提炼] Codex CLI 调用跳过: {e}")

        return ""

    def process_bilibili(self, input_text: str) -> Dict[str, Any]:
        """处理 B 站视频"""
        bvid = self.bili.extract_bvid(input_text)
        if not bvid:
            raise ValueError(f"未在输入中找到有效的 B 站 BV 号: {input_text}")

        print(f"\n[B站] 正在获取视频基础信息 (BV: {bvid})...")
        info = self.bili.get_video_info(bvid)
        title = info.get("title", "未命名视频")
        owner = info.get("owner", "未知UP主")
        pub_ts = info.get("pubdate")
        print(f"[B站] 标题: {title} | UP主: {owner}")

        # 1. 尝试直接获取已有字幕
        print("[B站] 检查是否自带字幕/AI字幕...")
        subs = self.bili.get_subtitles(bvid, info["cid"])
        transcript = ""
        transcript_obsidian = ""
        source_type = "official_subtitle"

        if subs:
            print(f"[B站] 成功提取官方/AI字幕，共 {len(subs)} 句！(秒级完成)")
            transcript = self.bili.format_subtitles_to_text(subs)
            transcript_obsidian = self.bili.format_subtitles_for_obsidian(subs, chunk_seconds=30)
        else:
            print("[B站] 未发现现有字幕，尝试下载音频流并启动本地 Whisper 转写...")
            source_type = "whisper_transcription"
            audio_url = self.bili.get_audio_stream_url(bvid, info["cid"])
            if not audio_url:
                raise Exception("无法提取 B 站音轨流地址")

            temp_audio = os.path.join(TEMP_DIR, f"bili_{bvid}.wav")
            print(f"[B站] 正在下载音频流至缓存: {temp_audio}...")
            ok = self.transcriber.download_audio_with_ffmpeg(
                audio_url,
                temp_audio,
                headers={"Referer": "https://www.bilibili.com"}
            )
            if not ok:
                raise Exception("音频流下载转换失败")

            print("[B站] 开始本地语音识别转写文本...")
            transcript = self.transcriber.transcribe(temp_audio)
            transcript_obsidian = f"**0:00** · {transcript.strip()}" if transcript.strip() else ""

            # 清理临时文件
            if os.path.exists(temp_audio):
                os.remove(temp_audio)

        result = {
            "platform": "bilibili",
            "video_id": bvid,
            "title": title,
            "author": owner,
            "description": info.get("desc", ""),
            "url": f"https://www.bilibili.com/video/{bvid}",
            "pubdate": pub_ts,
            "duration": info.get("duration", 0),
            "source_type": source_type,
            "transcript": transcript,
            "transcript_obsidian": transcript_obsidian,
            "processed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }

        result["ai_summary"] = self.summarize_transcript_with_ai(result)
        self.save_to_knowledge_base(result)
        self.save_to_obsidian_clippings(result)
        return result

    def process_douyin(self, input_text: str) -> Dict[str, Any]:
        """处理抖音视频"""
        print("\n[抖音] 正在解析抖音分享链接...")
        share_url = self.douyin.extract_share_url(input_text)
        if not share_url:
            raise ValueError(f"未找到有效的抖音链接: {input_text}")

        aweme_id = self.douyin.get_real_video_id(share_url)
        if not aweme_id:
            raise ValueError(f"无法从抖音链接解析出真实作品ID: {share_url}")

        print(f"[抖音] 解析成功，作品ID: {aweme_id}，正在获取视频详情...")
        info = self.douyin.get_video_info(aweme_id)
        title = info.get("title", f"抖音作品_{aweme_id}")
        author = info.get("author", "抖音创作者")
        video_url = info.get("video_url") or info.get("music_url")

        print(f"[抖音] 标题/文案: {title} | 作者: {author}")

        transcript = ""
        source_type = "whisper_transcription"

        if video_url:
            temp_audio = os.path.join(TEMP_DIR, f"douyin_{aweme_id}.wav")
            print(f"[抖音] 正在下载音频流: {temp_audio}...")
            ok = self.transcriber.download_audio_with_ffmpeg(video_url, temp_audio)
            if ok:
                print("[抖音] 正在转录音频内容...")
                transcript = self.transcriber.transcribe(temp_audio)
                if os.path.exists(temp_audio):
                    os.remove(temp_audio)
            else:
                transcript = "(音频流下载受限，仅保留视频标题与文案)"
        else:
            transcript = "(未获取到无水印音频流，仅保留文本内容)"

        result = {
            "platform": "douyin",
            "video_id": aweme_id,
            "title": title,
            "author": author,
            "description": title,
            "url": info.get("source_url", share_url),
            "source_type": source_type,
            "transcript": transcript,
            "transcript_obsidian": f"**0:00** · {transcript.strip()}" if transcript.strip() else "",
            "processed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }

        result["ai_summary"] = self.summarize_transcript_with_ai(result)
        self.save_to_knowledge_base(result)
        self.save_to_obsidian_clippings(result)
        return result

    def process(self, input_text: str) -> Dict[str, Any]:
        """统一分发处理"""
        platform = self.identify_platform(input_text)
        if platform == "bilibili":
            return self.process_bilibili(input_text)
        elif platform == "douyin":
            return self.process_douyin(input_text)
        else:
            raise ValueError("无法识别的链接，请传入 B 站或抖音的链接/口令")

    def save_to_knowledge_base(self, data: Dict[str, Any]) -> str:
        """将归档知识沉淀为标准 Markdown 文档，供全域 Agent 共享检索"""
        safe_title = sanitize_filename(data["title"], max_len=40)
        filename = f"{data['platform']}_{data['video_id']}_{safe_title}.md"
        filepath = os.path.join(KNOWLEDGE_BASE_DIR, filename)

        summary_section = f"\n## AI 核心速览\n{data['ai_summary']}\n" if data.get("ai_summary") else ""
        md_content = f"""# {data['title']}

- **平台**: {data['platform'].upper()}
- **作者/UP主**: {data['author']}
- **视频ID**: `{data['video_id']}`
- **原链接**: [{data['url']}]({data['url']})
- **入库时间**: {data['processed_at']}
- **文本来源**: {data['source_type']}

## 视频简介 / 文案
{data['description']}
{summary_section}
---

## 逐字稿 / 字幕全文内容
```text
{data['transcript']}
```
"""
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(md_content)

        print(f"\n[知识库] 数据已成功沉淀入个人知识中枢: {filepath}")
        return filepath

    def save_to_obsidian_clippings(self, data: Dict[str, Any], overwrite: bool = False) -> Optional[str]:
        """按 Obsidian 库规范写入 00 Inbox/Clippings/<原标题>--<YYYY.M.D>.md"""
        vault_dir = os.path.expanduser((self.cfg.get("obsidian_vault_dir") or "").strip())
        if not vault_dir or not os.path.isdir(vault_dir):
            return None

        clippings_subdir = self.cfg.get("obsidian_clippings_subdir") or os.path.join("00 Inbox", "Clippings")
        clippings_dir = os.path.join(vault_dir, clippings_subdir)
        os.makedirs(clippings_dir, exist_ok=True)

        pub_ts = data.get("pubdate")
        if pub_ts:
            try:
                dt = datetime.fromtimestamp(int(pub_ts))
                date_suffix = f"{dt.year}.{dt.month}.{dt.day}"
            except (TypeError, ValueError, OSError):
                dt = datetime.now()
                date_suffix = f"{dt.year}.{dt.month}.{dt.day}"
        else:
            now_dt = datetime.now()
            date_suffix = f"{now_dt.year}.{now_dt.month}.{now_dt.day}"

        safe_title = sanitize_filename(data["title"], max_len=80)
        filename = f"{safe_title}--{date_suffix}.md"
        filepath = os.path.join(clippings_dir, filename)

        if os.path.exists(filepath) and not overwrite:
            print(f"[Obsidian] 剪藏已存在，跳过覆盖: {filepath}")
            return filepath

        iso_now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S+08:00")
        clip_date = datetime.now().strftime("%Y-%m-%d")
        safe_alias = (data.get("title") or "").replace('"', '\\"')
        safe_author = (data.get("author") or "未知UP主").replace('"', '\\"')

        embed_html = ""
        if data.get("platform") == "bilibili":
            embed_html = (
                f'<iframe width="560" height="315" '
                f'src="https://player.bilibili.com/player.html?bvid={data["video_id"]}&page=1&high_quality=1&danmaku=0" '
                f'title="Bilibili video player" frameborder="0" allowfullscreen></iframe>\n\n'
            )

        summary_block = f"## AI 核心速览\n\n{data['ai_summary']}\n\n---\n\n" if data.get("ai_summary") else ""
        transcript_block = data.get("transcript_obsidian") or data.get("transcript") or ""

        md_content = f"""---
tags: [来源/网页剪藏]
alias: "{safe_alias}"
date: {iso_now}
source: "{data['url']}"
author: "{safe_author}"
bvid: "{data['video_id']}"
---

# {data['title']}

> [原文链接]({data['url']}) · 作者：{data['author']} · 剪藏于 {clip_date}

{embed_html}{summary_block}## Transcript

{transcript_block}
"""
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(md_content)

        print(f"[Obsidian] 已同步写入剪藏收件箱: {filepath}")
        return filepath


if __name__ == "__main__":
    hub = VideoKnowledgeHub()
    # 支持命令行参数输入，例如: python video_hub.py "https://www.bilibili.com/video/BV1GJ411x7h7"
    if len(sys.argv) > 1:
        target = sys.argv[1]
        hub.process(target)
    else:
        print("Video Knowledge Hub 就绪。用法: python video_hub.py <视频链接或口令>")
