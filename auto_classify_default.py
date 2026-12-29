import os
import sys
import json
import time
import shutil
import argparse
import subprocess
from typing import Dict, Any, List, Optional

from bilibili_folder_manager import BilibiliFolderManager
from config import ConfigManager


def invoke_ai_backend(prompt: str, cfg: Dict[str, Any], timeout: int = 90) -> str:
    """按 ai_backend 配置调用 API 或本机 Codex CLI，返回原始文本；失败返回空串"""
    backend = (cfg.get("ai_backend") or "auto").lower()
    if backend == "off":
        return ""

    api_key = (cfg.get("api_key") or "").strip()
    if backend in ("auto", "api") and api_key:
        try:
            from openai import OpenAI
            client = OpenAI(
                api_key=api_key,
                base_url=cfg.get("base_url", "https://api.deepseek.com/v1"),
                timeout=45.0,
            )
            resp = client.chat.completions.create(
                model=cfg.get("model", "deepseek-chat"),
                messages=[{"role": "user", "content": prompt}],
                temperature=0.1,
            )
            return (resp.choices[0].message.content or "").strip()
        except Exception as e:
            print(f"[自动分类] API 调用失败，尝试回退: {e}")

    if backend in ("auto", "codex"):
        codex_bin = shutil.which("codex")
        if codex_bin:
            try:
                cmd = [codex_bin, "exec", "--skip-git-repo-check", "--ephemeral", "-s", "read-only", "-"]
                proc = subprocess.run(
                    cmd, input=prompt, text=True, encoding="utf-8",
                    capture_output=True, timeout=timeout,
                )
                if proc.returncode == 0:
                    return (proc.stdout or "").strip()
            except Exception as e:
                print(f"[自动分类] Codex CLI 调用跳过: {e}")
    return ""


def classify_with_llm_or_codex(videos: List[Dict[str, Any]], target_folders: List[str]) -> Optional[Dict[str, str]]:
    """优先用 API 或本机 Codex CLI 对新视频做语义归类，返回 {bvid: folder_name}"""
    if not videos or not target_folders:
        return None

    cfg = ConfigManager.load_config()
    folders_text = "\n".join([f"- {name}" for name in target_folders])
    items_text = "\n".join([
        f"{i}. [{v['bvid']}] UP:{v['owner']} | 标题:{v['title']} | 简介:{v['intro'][:60]}"
        for i, v in enumerate(videos, 1)
    ])

    prompt = (
        "请把下面 B 站视频逐条归类到最贴合的一个目标收藏夹中。\n"
        "严格要求：只能从下面给定的目标收藏夹名称中选择，不要自创分类；"
        "只输出严格 JSON 对象，格式为 {\"BV号\": \"目标收藏夹名称\"}，不要任何 markdown 代码块或额外解释。\n\n"
        f"目标收藏夹列表：\n{folders_text}\n\n"
        f"待分类视频：\n{items_text}"
    )

    raw_text = invoke_ai_backend(prompt, cfg)
    if not raw_text:
        return None

    # 剥离可能出现的代码块包裹
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        cleaned = "\n".join(lines[1:-1] if lines[-1].strip().startswith("```") else lines[1:]).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            valid_set = set(target_folders)
            return {k: v for k, v in parsed.items() if v in valid_set}
    except Exception as e:
        print(f"[自动分类] AI 返回 JSON 解析失败，回退规则分类: {e}")
    return None


def auto_classify_and_move(dry_run: bool = False):
    mgr = BilibiliFolderManager()
    if not mgr.ensure_login():
        print("[自动分类] 登录态无效，跳过")
        return

    folders = mgr.sync_client.get_favorite_folders()
    if not folders:
        print("[自动分类] 未获取到收藏夹")
        return

    default_folder = mgr.get_default_folder()
    if not default_folder:
        print("[自动分类] 未找到默认收藏夹")
        return

    target_map = {f["title"]: f["id"] for f in folders if f["id"] != default_folder["id"]}
    target_names = list(target_map.keys())
    if not target_names:
        print("[自动分类] 没有可用的目标分类收藏夹，跳过")
        return

    # 拉取默认收藏夹内的有效视频
    videos = []
    page = 1
    while True:
        url = f"https://api.bilibili.com/x/v3/fav/resource/list?media_id={default_folder['id']}&pn={page}&ps=20"
        resp = mgr.sync_client.session.get(url, timeout=10).json()
        data = resp.get("data") or {}
        medias = data.get("medias") or []
        if not medias:
            break
        for m in medias:
            title = m.get("title") or ""
            if not m.get("id") or title == "已失效视频":
                continue
            videos.append({
                "aid": m["id"],
                "bvid": m.get("bvid", ""),
                "title": title,
                "owner": (m.get("upper") or {}).get("name", ""),
                "intro": (m.get("intro") or "").replace("\n", " "),
            })
        if not data.get("has_more"):
            break
        page += 1
        time.sleep(0.1)

    if not videos:
        print("[自动分类] 默认收藏夹已清空，无新视频需要分类。")
        return

    print(f"[自动分类] 默认收藏夹待分类有效视频共 {len(videos)} 条，开始匹配...")
    ai_map = classify_with_llm_or_codex(videos, target_names)

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for v in videos:
        cat = (ai_map or {}).get(v["bvid"])
        if not cat or cat not in target_map:
            tags = mgr.get_video_tags(v["aid"])
            cat = mgr.classifier.classify(v["title"], v["intro"], v["owner"], tags=tags)
            if cat not in target_map:
                cat = "综合知识与备忘" if "综合知识与备忘" in target_map else target_names[0]
        grouped.setdefault(cat, []).append(v)
        print(f"  - [{cat}] {v['title'][:40]} ({v['bvid']})")

    if dry_run:
        print("[自动分类] 当前为 --dry-run 预览模式，未执行移动。")
        return

    for cat, vids in grouped.items():
        tar_id = target_map[cat]
        aids = [v["aid"] for v in vids]
        for i in range(0, len(aids), 20):
            chunk = aids[i:i + 20]
            resources_str = ",".join([f"{aid}:2" for aid in chunk])
            resp = mgr.sync_client.session.post(
                "https://api.bilibili.com/x/v3/fav/resource/move",
                data={
                    "src_media_id": default_folder["id"],
                    "tar_media_id": tar_id,
                    "mid": mgr.sync_client.mid,
                    "resources": resources_str,
                    "csrf": mgr.csrf,
                },
                timeout=10,
            ).json()
            if resp.get("code") == 0:
                print(f"[自动分类] 已移动 {len(chunk)} 条至【{cat}】")
            else:
                print(f"[自动分类] 移动至【{cat}】失败: {resp.get('message')}")
            time.sleep(0.2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="自动分类并移动默认收藏夹中的新视频")
    parser.add_argument("--dry-run", action="store_true", help="仅预览分类结果，不实际移动")
    args = parser.parse_args()
    auto_classify_and_move(dry_run=args.dry_run)
