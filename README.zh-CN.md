# GovPolicyWeekly 政策周报

[English](README.md) | **简体中文**

采集中国政府网站的政策文件与人事任免信息，生成标题可点击跳转原文的 PDF 周报。

## 桌面工作台

Windows 用户可直接[下载安装版或便携版](#windows-下载)。从源码运行请使用 `python desktop_app.py`，或在已安装依赖的 macOS 上双击 `WorkspacePreview.command`。启动不会自动采集。约 5.4 秒的开场默认仅首次播放，可跳过；「偏好设置」中可重播、改为每次播放或启用「减少动态效果」。

- **工作台**：切换历史报告、点击收录趋势按日期筛选、继续阅读或进入待核查队列。暂无报告时，可选择站点或已有报告目录。
- **同周期对照**：按规范化原文网址对照同一统计期相邻两次原始任务，区分新增、共同收录、明确排除和待核查。先核对站点范围，少收一条不代表文件撤回。
- **政策库**：跨期搜索标题、文号、部门或摘要，勾选「同时搜正文」可在本地存档中查找并跳转到命中版本的原句。可将筛选条件保存为专题、收藏文件、写本地批注。可选两版对比存档正文，任一版缺正文时改比双方摘要。文字差异不等于政策修订。
- **站点管理**：地图与列表显示本次进度、最近任务或本期归档，不是实时连通性检测。可查配置入口、核查记录和历史任务，同一期多次采集分别保留。暂无记录不等于零收录。
- **采集中心**：选择日期和站点，按站查看进度、筛选日志、停止或[恢复任务](docs/task-recovery.md)。`ui_preview.py` 是独立的离线外观演示。

## Windows 下载

前往 [GitHub Releases](https://github.com/zsfan0628/GovPolicyWeekly/releases/latest)：

- **安装版：**运行 `GovPolicyWeekly_Setup_*.exe`。
- **便携版：**完整解压 `GovPolicyWeekly_windows_portable.zip`，打开其中的 `GovPolicyWeekly.exe`，不要只复制单个 exe。

支持 Windows 10/11 64 位。已打包的软件无需另外安装 Python 或 LibreOffice。精简的 GitHub 构建使用电脑已安装的 Edge 或 Chrome 进行浏览器兜底。

支持程序更新的 Windows 正式版在检测到新版后会在右上角显示下载箭头，也可以进入「偏好设置」手动检查更新。

桌面端可检查站点、地图与程序更新，需确认后才应用。支持更新的 Windows 版本会下载对应的完整安装包或便携包；没有更新功能的旧版需先手动升级。详见[更新机制与故障处理](docs/software-updates.md)。

## 源码运行

使用 Python 3.10 或更新版本；桌面界面要求 PySide6 6.10 或更新的 6.x 版本。

```bash
python -m venv .venv
# Windows：
.venv\Scripts\activate
# macOS / Linux：
source .venv/bin/activate
python -m pip install -r requirements-windows-build.txt
python desktop_app.py
```

macOS 可以创建可双击的桌面入口：

```bash
python scripts/create_mac_preview_app.py --production
```

该入口依赖当前项目目录与 Python 环境，并不是可单独分发的 macOS 安装包，请保留它们的位置。

旧界面保留在 `qt_app.py` 与 `app.py`（后者需要 Tkinter）。运行 `python ui_preview.py` 可打开离线外观演示。

## 生成周报

1. 进入「采集中心」，选择日期和一个或多个站点。「近 7 天」「近 30 天」均截止到昨天。
2. 选择「仅规则」，或填写 OpenAI 兼容服务的 API 根地址（如 `https://api.deepseek.com`）和自己的密钥，点「获取模型」后选择。「测试实际调用」需要确认，可能产生费用。
3. 选择输出目录与运行选项，点击“开始生成”。
4. 从采集中心或「政策库 > 历史周报」打开 PDF，核对原文链接及文末的访问异常明细。详见[PDF 版式说明](docs/pdf-layout.md)。

**采集范围**：随源码提供的 30 个站点共有 703 个预设列表入口。筛选栏目、应用地址替换并去重后，`core_urls()` 得到 **409 个日常入口**，不是全站栏目或页面总数。默认最多三站并行。日常采集中，符合条件的分页链连续三页仅出现相同空目录时停止该链并标为待核查，不算已确认的零结果。详见[采集性能与核对说明](docs/crawl-performance.md)。

**检索模式**：「标准」复用缓存，按模型设置复判。「仅规则」本次不调用模型；模糊候选默认列为「规则未定」（`unjudged`），不算明确排除或调用失败。可人工核查，或启用模型新建任务。可选的规则兜底不放宽日期要求。「深度核验」新建任务、不复用缓存，对已发现的候选进一步核对详情日期，遇到重复空目录仍继续翻页，不等于全站遍历。

**恢复任务**：在「采集中心」恢复原本启用模型的任务（含「仅重试模型」）时，需在提示中确认本次可能产生的 API 费用，以及沿用的原任务日期复核额度和已用次数。恢复不会覆盖当前采集偏好。

**报告保存**：每次启动默认关闭批量下载附件，原始链接仍保留。程序先暂存 PDF、Word、Excel 和 JSON，处理可选的附件下载，再检查产物，最后将 PDF 放入正式位置。单个附件下载失败会提示警告。替换失败时尝试回滚；如文件占用阻止恢复，请保留备份，关闭占用程序后恢复任务。无需 LibreOffice。

**任务回顾**：请将 `data.json` 与 PDF 保留在同一目录。可核对日期证据、重取缺失正文、编辑或补录条目。重取不会自动收录。「另存修订版」生成独立的各格式报告和 `review_log.json`，保留原报告及断点。

旧版报告有可匹配的正文存档时，可点「另存新版」。程序只对符合条件的旧条目整理相关性、文号、日期及任免原句，用明确的任免原句补齐不完整的人事摘要。不重新访问网站、不调用模型、不覆盖人工分类，也不增删原来的收录。

**附件预览**：即使未开启批量下载，点击「预览」也会单独联网读取公网 `gov.cn` 域名下的附件。本地提取 PDF、DOCX 或 XLSX 文字，单文件上限 16 MiB、12 万字符。不做 OCR，不自动收录；扫描件或截断内容请核对原件。详见[预览限制与采集质量说明](docs/retrieval-quality.md)。

明确命中的内容由规则保留，类别不明确时可交给模型复判。日期有争议且有本期线索时，可用同一模型核对标题和日期引文；无法验证原文则保留待核查。期前弱线索另存 `historical_date_hints.json`。

日期复核默认不限次数。在“模型复判”中勾选“限制日期复核请求”可设置整次任务的上限（CLI：`--date-review-budget N`）。缓存命中不占次数；设为 0 仅使用已有日期复核缓存。此项不限制内容分类请求。

「获取模型」成功不等于生成接口可用。调用失败标为**未完成复判**，不算模型排除。生成请求返回 HTTP 401 时，本次任务暂停后续未缓存的复判。详见[模型连接检查](docs/model-connection.md)。

## 隐私与本地配置

使用者自行提供模型 API 凭证。模型请求会发送至你配置的服务，可能按服务商规则计费。

- 新工作台会遮挡显示 API Key，并在日志中隐藏已知密钥；**本地配置文件并未加密**。
- 专题、收藏、批注、核对标记和阅读位置单独保存在本地 `reading.json`，不写入原报告。
- macOS 配置位于 `~/Library/Application Support/GovPolicyWeekly/`，Windows 位于 `%APPDATA%\GovPolicyWeekly\`，Linux 使用 XDG 配置目录。
- 首次启动可导入应用目录中的旧 `user_settings.json`，不会改写旧文件。
- 允许发布的源码包不包含个人配置、环境文件、报告、日志、缓存、虚拟环境及旧开发 Git 历史。
- 不要把个人配置、凭证、个人路径或生成报告发到公开 issue 或仓库；分享诊断信息前先脱敏。

维护者分发源码前应运行 `python scripts/prepare_github_source.py`。通过 `--upload-dir` 指定**全新、尚不存在的目标路径**可生成经过检查的浏览器上传快照。脚本会检测已知本地凭证、常见令牌格式和个人主目录路径，发现匹配后中止。该检查用于降低风险，不能保证识别任意私人信息。

## 命令行

```bash
python main.py --start-date 2026-10-01 --end-date 2026-10-07
```

在自己的环境中设置 `GOV_REPORT_OPENAI_BASE_URL`、`GOV_REPORT_OPENAI_API_KEY` 和 `GOV_REPORT_OPENAI_MODEL`，不要提交真实值。命令行也支持旧版应用目录配置；新工作台会把保存的配置直接传给独立采集进程。

常用参数包括 `--no-llm`、`--no-browser-fallback`、`--download-attachments`、`--workers 1`、`--no-cache`、`--full-scan` 和 `--allow-rule-fallback`。默认不下载附件，完整列表见 `python main.py --help`。

## 测试与构建

激活环境后在项目根目录运行。macOS / Linux 无窗口测试请先设置环境变量 `QT_QPA_PLATFORM=offscreen` 和 `QT_QUICK_BACKEND=software`。

```bash
python -B -m unittest discover -s tests -v
python -B scripts/test_workbench.py
python -B scripts/test_workbench_interactions.py
python -B desktop_app.py --self-test release-check/desktop-self-test.json
python -B desktop_app.py --smoke-test --artifacts release-check/desktop-integration
python -B ui_preview.py --smoke-test
```

工作台检查使用临时报告或内存样本。桌面集成检查通过本地 HTTP 和模型测试服务运行采集进程和导出流程，不调用付费 API 或真实政府网站。

GitHub Actions 可构建并检查 Windows exe、安装包和便携包。推送版本标签后通过检查才发布 Release，手动运行工作流可生成测试产物。详见 [Windows 构建说明](WINDOWS_BUILD.md)。

## 网站覆盖与素材

最近一次有记录的网站导航检查为 **2026-10-18**，覆盖 30 个站点的公开栏目、分页、按钮、下拉选项与检索入口，不代表验证所有历史页面、登录服务或表单提交。详见[逐站检查报告](docs/site-audit-2026-10-18.md)与[变更记录](CHANGELOG.md)。网站可能在测试后继续更新。

图标采用 Lucide，遵循 ISC 许可。壁纸来源与 Unsplash 许可见[素材说明](ui/preview/assets/ATTRIBUTION.md)。玻璃效果是跨平台 Qt 自定义实现，并非 Apple 原生 Liquid Glass API；动画参考见[界面说明](ui/preview/README.md)。
