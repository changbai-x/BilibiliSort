# 抖音收藏学习整理实施计划

以本地收藏档案作为批量入口，以手动复制的收藏分享链接作为补充入口。用作品编号去重，优先使用字幕或用户提供的可靠原文。笔记保留作品链接、学习重点及原文依据。

- [x] 在 `tests/test_douyin_study.py` 验证收藏与点赞区分、作品编号去重、字幕优先和重点证据核验。用 `python -m unittest discover -s tests -p test_douyin_study.py -v` 复现功能缺失。
- [x] 在 `douyin_study.py` 实现 `prepare`、`summarize` 和 `export`。前者读取收藏档案或分享链接，后两者读取同一个待处理文件。模型可复用仓库的 DeepSeek 配置，也可由现有 AI 会话提交结构化摘要。导出前逐条核验原文引用。
- [x] 在 `README.md` 记录批量收藏导入、字幕和本地素材接入、摘要结构及 Markdown 导出操作。公开样本从导入到生成 Markdown 已验证，17 项测试通过。账号收藏、在线模型和本地音频转写需要实际输入与配置。
