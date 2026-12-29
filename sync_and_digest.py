import os
import sys
import json
import argparse
from bilibili_user_sync import BilibiliUserSync
from video_hub import VideoKnowledgeHub

# 确保控制台支持 UTF-8 打印
if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

# 与 notebooklm_source_packer.py 共用同一份增量去重记录（来源：个人管家 2026-12-29 移植）
PROCESSED_BVIDS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "processed_bvids.json")


def load_processed_bvids() -> set:
    if os.path.exists(PROCESSED_BVIDS_FILE):
        try:
            with open(PROCESSED_BVIDS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return {str(x) for x in data}
        except Exception:
            pass
    return set()


def save_processed_bvids(bvids: set):
    """读-合并-原子写，防止与主仓增量监听器并发时互相覆盖"""
    try:
        from notebooklm_source_packer import load_processed_bvids as packer_load
        current = set(packer_load())
    except Exception:
        current = load_processed_bvids()
    merged = sorted(current | set(bvids))
    tmp_path = PROCESSED_BVIDS_FILE + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, PROCESSED_BVIDS_FILE)


def sync_my_favorites(limit_per_folder: int = 3, folder_query: str = "", enable_ai: bool = True, force: bool = False):
    """增量同步 B 站收藏夹并自动提炼知识至 Obsidian"""
    user_sync = BilibiliUserSync()

    # 检查登录
    if not user_sync.check_login():
        print("尚未登录，正在启动扫码登录...")
        if not user_sync.qrcode_login():
            print("登录失败，已退出")
            return

    hub = VideoKnowledgeHub(enable_ai=enable_ai)
    processed = load_processed_bvids()

    # 获取所有收藏夹
    folders = user_sync.get_favorite_folders()
    if not folders:
        print("未获取到任何收藏夹")
        return

    print(f"\n[B站] 找到 {len(folders)} 个收藏夹：")
    for idx, f in enumerate(folders, 1):
        print(f"  [{idx}] {f['title']} (共 {f['media_count']} 个视频)")

    # 默认处理第一个收藏夹（通常为“默认收藏夹”）
    target_folder = folders[0]
    if folder_query:
        matched = [f for f in folders if folder_query.lower() in f["title"].lower()]
        if matched:
            target_folder = matched[0]
        else:
            print(f"[提示] 未匹配到包含「{folder_query}」的收藏夹，回退使用默认收藏夹")

    print(f"\n===> 正在处理收藏夹：【{target_folder['title']}】 (扫描最新 {limit_per_folder} 条)")
    videos = user_sync.get_favorite_videos(target_folder["id"], page_size=limit_per_folder)

    new_count = 0
    skip_count = 0
    for idx, v in enumerate(videos, 1):
        bvid = v["bvid"]
        if not force and bvid in processed:
            skip_count += 1
            print(f"[{idx}/{len(videos)}] 已处理过，跳过: {v['title']} ({bvid})")
            continue

        print("\n---------------------------------------------")
        print(f"[{idx}/{len(videos)}] 开始同步: {v['title']}")
        print(f"UP主: {v['owner']} | 链接: {v['link']}")
        try:
            hub.process_bilibili(bvid)
            processed.add(bvid)
            save_processed_bvids(processed)
            new_count += 1
        except Exception as e:
            print(f"[跳过] 提取失败: {e}")

    print("\n=============================================")
    print(f"同步完成！新增处理 {new_count} 条，增量跳过 {skip_count} 条。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="B站收藏夹增量同步与 Obsidian 知识沉淀")
    parser.add_argument("limit", nargs="?", type=int, default=3, help="扫描最新视频条数（默认 3）")
    parser.add_argument("--folder", type=str, default="", help="按名称关键词指定收藏夹")
    parser.add_argument("--no-ai", action="store_true", help="跳过 AI 核心速览，仅抓字幕")
    parser.add_argument("--force", action="store_true", help="忽略去重记录，强制重新处理")
    args = parser.parse_args()

    sync_my_favorites(
        limit_per_folder=args.limit,
        folder_query=args.folder,
        enable_ai=not args.no_ai,
        force=args.force,
    )
