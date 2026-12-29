# 个人管家 → BilibiliSort 移植与跳过决策记录

日期：2026-12-29
来源仓库：`/home/changbai/ai-hub/workspace/20261206+DeskBox迁移/个人管家`（remote: gitee `bilisort.git`、origin `BilibiliSort.git`；基准提交 `07b2d2e`）
目标仓库：`/home/changbai/ai-hub/workspace/20261211+BilibiliSort跨平台/BilibiliSort`（基准提交 `ffb27fc`，默认远端 `origin` = `https://github.com/changbai-x/BilibiliSort.git`）

旧仓未提交改动：8 个已修改文件（+329/-49 行）与 2 个未跟踪文件。逐项判定如下。

## 一、移植清单（已适配主仓架构）

| 来源 | 移植内容 | 适配方式 |
|---|---|---|
| `config.py` | `enable_ai_summary`、`ai_backend`、`obsidian_vault_dir`、`obsidian_clippings_subdir` 四项默认配置 | Windows 盘符默认值 `D:\柏雯博` 改为跨平台 `~/柏雯博`；子目录用 `os.path.join` 而非写死反斜杠；`load_config` 返回深拷贝避免污染 `DEFAULT_CONFIG` |
| `bilibili_extractor.py` | `format_subtitles_for_obsidian`：按固定时间窗聚合字幕为 `**M:SS** · 文本` 块 | 直接移植，补齐非数字/空值容错 |
| `video_hub.py` | `sanitize_filename` 文件名清理、`enable_ai` 开关、AI 结构化中文速览（API + 本机 Codex CLI 回退）、`pubdate`/`duration`/`transcript_obsidian` 字段、Obsidian 剪藏落盘 | 适配主仓 `ConfigManager` 与 `KNOWLEDGE_BASE_DIR`；剪藏目录用 `os.path.join` 拼接；Codex CLI 仅保留 `codex` 可执行文件分支，去掉 Windows `.ps1`/`.cmd`；写剪藏前校验 vault 存在，不存在则安全跳过 |
| `sync_and_digest.py` | `--folder` 按名称选收藏夹、`--no-ai`、`--force`、按 `bvid` 增量去重与统计 | 主仓已有 `processed_bvids.json`（与 `notebooklm_source_packer.py` 共用），因此复用该文件的字符串列表格式并改用原子写，不另建独立去重状态文件 |
| `notebooklm_source_packer.py` | 补 `import json`（原文件使用 `json` 却未导入，会直接 `NameError`）、`load_processed_bvids` 损坏时从磁盘自愈重建并落盘、`save_processed_bvids` 读-合并-原子写、音频下载补 User-Agent | 扫描目录改为可配置（默认 `~/柏雯博` 与 `NOTEBOOKLM_SOURCES_DIR`），不写死 `D:\` 路径；原子写用临时文件 + `os.replace` |
| `notebooklm_vault_harvester.py` | 自动收割件落 `00 Inbox/Clippings`（库规白名单区）；停用自动 `[[双链]]` 以避免原始转录稿批量产生断链 | `VAULT_ROOT` 默认 `~/柏雯博`，支持 `BILISORT_VAULT_ROOT` 环境变量覆盖；保留 `sanitize_content` 清洗 |
| `auto_classify_default.py`（未跟踪） | 新文件移植：默认收藏夹视频优先用 API / 本机 Codex CLI 语义归类，失败回退 `BilibiliFolderManager` 规则分类并支持 `--dry-run` | 去掉 Windows stdout 重配置与 `.ps1` 调用分支，复用主仓 `config.py` 的 `ai_backend` 设置 |

## 二、跳过清单及理由

| 来源 | 跳过内容 | 理由 |
|---|---|---|
| `auto_sync_task.ps1`（未跟踪） | 整个 PowerShell 定时任务脚本 | 硬编码 `C:\Users\ChangBai\DeskBox\DeskBox\个人管家` 路径，纯 Windows 遗留；主仓已有 n8n 调度 |
| `bilibili_notebooklm_obsidian_workflow.json` | 将 n8n 命令路径从 `Desktop\新建文件夹` 改为 `C:\Users\ChangBai\DeskBox\...` | 仅更新 Windows 绝对路径，迁移价值为零；主仓已有 incremental monitoring 与 n8n 调度 |
| `bilibili_extractor.py` / `notebooklm_source_packer.py` | 音频下载请求头里的 Windows Chrome UA、`G:\我的云端硬盘` 盘符直传 | Windows 专属环境；Ubuntu 侧走 rclone `gdrive:`，不写盘符 |
| `video_hub.py` | Codex CLI 的 `powershell -File *.ps1` 分支 | Windows 专属调用方式，主仓环境为 Ubuntu |
| `sync_and_digest.py` | 新建独立 `processed_bvids.json` 集合并直接覆盖写 | 主仓已有 `notebooklm_source_packer.py` 的同名去重文件，另起一套集合会造成状态冲突；已改为复用列表格式 + 原子写 |
| `.gitignore` | 追加 `publish_release.py` | 主仓没有该 Windows 发布脚本；主仓 `.gitignore` 已有 `*.log`（覆盖 `debug.log`），另补明确条目 `debug.log` |

## 三、验收

- 基线：`.venv/bin/python -m unittest discover -s tests -v` → 17 tests OK。
- 移植后：跑全量现有测试 + 新增移植功能测试用例 + 全部改动模块 `py_compile` 语法检查。
