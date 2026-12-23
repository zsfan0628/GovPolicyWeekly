# Collection Performance / 采集性能与核对

## Scope

The bundled `config/sources.yaml` has **703 preset list entries across 30 sites**.
After applying `config/crawl_scope.yaml`, URL overrides and deduplication,
`core_urls()` returns **409 daily entry points** in total. Neither figure counts
every page or column on those sites.

日常不再从每个首页广泛展开。只访问核心入口、符合白名单且位于核心分支内的
子栏目，以及它们的分页。混合的通知公告栏目保留；生活资讯、来信、招标中标、
单个项目环评公示等不在核心栏目白名单中。核心栏目仍可能包含非目标文章，
正文分类规则和模型复判继续生效。没有栏目名称资料的自定义站点保留原发现方式。

## Date Windows

逐页处理候选。可靠的期外列表日期通常可跳过详情，但起止边界外各两天内的
正式文件、任免类标题会额外核对，统计期不扩大。仅凭 URL 或标题中的日期不能跳过正文。

日期停止翻页依据运行中观察到的排序，不是网站提供的完整性保证：

- 同一分页链至少连续读取三页，每页至少两条非置顶候选。
- 所有普通候选均有可靠日期，页内及跨页保持倒序。
- 连续至少两页普通候选全部早于缓冲起点（开始日期减两天），才不再请求下一页。
- 置顶条目仍检查，但不用于判断列表是否已越过日期窗口。
- 日期缺失或普通候选不足两条会重新计数；发现日期乱序则该链不再按日期提前停止。
- 重复分页保护仍保留，并继续支持 JCMS 首组衔接。

**重复空目录**：同一静态分页链沿唯一下一页连续三页仅有相同目录，去掉翻页控件后文字和链接均相同，
且无文章、附件或新子栏目时，日常任务停止该链，记录 `repeated_directory` 待核查。
链接数相同不足以触发。官网明确标注暂无记录、跳回首页或特定动态列表接口不按此规则处理。

「深度核验」（`--no-cache --verify-dates`）和 `--full-scan` 遇到上述情况仍记录待核查，但不因此停翻。
前者核对已发现候选的详情日期，不扩大入口范围；后者使用完整预设范围、关闭日期停翻。
两者仍有重复文章分页保护，不能保证发现所有页面或访问受限内容。

## Concurrency and Cache

默认同时采集最多三个站点。每个采集线程独立持有 HTTP 会话和浏览器上下文；
同一配置主机的任务串行，单站请求间隔仍有效。模型请求最多两个并发。
最终按配置站点顺序合并，避免完成先后改变去重保留顺序。

缓存位于输出根目录的 `.cache/`，不随日期范围重新建立：

- 新任务仍请求列表，仅在地址和内容均未变化时复用链接解析结果。断点恢复可复用已完成页面。
- 正文快照保存在 SQLite 中，仅保存成功提取、正文至少 80 字且有日期的文章。
- 发布不足 48 小时、缺失日期或快照已满七天的文章重新抓取。
- 每次仍重新检查日期和规则；不是把上一次报告原样复制到新日期。
- 模型缓存键包含模型、接口、提示词、结构、正文和规则初判。
- 网络失败和模型调用失败不保存为长期排除结果。缓存不可写时继续正常采集。

较旧文章在七天内的更正可能暂时不被发现；需要最新正文时使用 `--no-cache`。
缓存包含公开文章内容和模型判断，也应按本地报告资料保管，不要上传至仓库。

## Attachments and Progress

桌面端每次启动默认关闭批量下载，命令行需显式传入 `--download-attachments`。
关闭不删除旧附件；原始链接仍保留。[手动预览](retrieval-quality.md)会另行联网，不受此开关控制。

1. 先在任务目录内暂存 PDF、Word、Excel 和 JSON，此时本次 PDF 尚未就绪。
2. 如已开启下载，再处理收录条目的附件。成功文件使用相对路径，同名文件不覆盖；单个下载失败会警告并保留链接，`local_path` 留空。结果写入 `attachment_downloads.json` 和 `data.json`。
3. 检查导出文件、日志和摘要后，备份并替换本次任务的报告文件，最后放入 PDF，才发出 `report_ready`。这是本地保存，不是上传。

导出失败不发布半套报告；替换失败会尝试回滚。若文件被占用导致恢复受阻，保留 `.review-publish-*` 备份目录，关闭占用程序后[恢复同一任务](task-recovery.md)。任务断点与已发布报告分别保存。

界面和 `runtime_summary.json` 分别统计列表、正文、模型及附件数量、耗时、
缓存命中和错误。并行阶段显示累计任务耗时，不能简单相加当作总运行时长。

## Verification

在项目根目录用已安装依赖的环境运行离线检查（macOS / Linux）：

```bash
export QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software
python -B -m unittest discover -s tests -p 'test_crawl_performance.py' -v
python -B -m unittest discover -s tests -p 'test_pagination_evidence.py' -v
python -B -m unittest discover -s tests -p 'test_report_publication.py' -v
python -B desktop_app.py --smoke-test --artifacts release-check/performance-desktop
```

本地分页对照样例中，核心模式与完整遍历均收录同样两篇目标文章，访问次数从
14 次减至 5 次；这只是可重复的离线测试，不是对真实三十站的测速承诺。
桌面集成检查使用本地 HTTP 和模型服务，不调用真实用户的付费 API。

本次升级仅在本地源码中，尚未发布；旧版 Windows exe 不会自动获得这些改动。
