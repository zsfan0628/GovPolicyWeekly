# GovPolicyWeekly

**English** | [简体中文](README.zh-CN.md)

A desktop tool for collecting Chinese government policy and personnel announcements and producing weekly PDF reports with clickable source titles.

## Desktop Workspace

Use a [Windows download](#windows-downloads) or run `python desktop_app.py` from source. On macOS with dependencies installed, double-click `WorkspacePreview.command`. Collection starts only on request. The skippable 5.4-second intro plays only on first launch by default. In **Settings**, replay it, enable it on every launch or choose reduced motion.

- **Workbench:** Switch report editions, select a day on the chart to filter articles, resume reading or open the review queue. With no report yet, select sites or choose an existing report folder.
- **Same-period comparison:** Compare consecutive original runs for the same date range by normalized source URL. Check additions, shared entries, explicit exclusions and unresolved gaps against the recorded site scope. A missing entry does not establish withdrawal.
- **Policy library:** Search across reports by title, document number, agency or summary. Enable **同时搜正文** to include available local snapshots and jump to a matching passage in the correct edition. Save filters as topics, bookmark articles and add local notes. Compare two saved versions using archived text, or both summaries if either body is unavailable. Text differences alone do not establish a policy amendment.
- **Site management:** The map and list show current progress, recent results or archived coverage, not live connectivity. Inspect configured entry points, issues and past runs, including multiple runs for one period. No record does not mean zero results.
- **Collection center:** Select a date range and sites, follow progress by site, filter logs, stop or [resume a task](docs/task-recovery.md). The separate `ui_preview.py` is an offline design demo.

## Windows Downloads

Download from [GitHub Releases](https://github.com/zsfan0628/GovPolicyWeekly/releases/latest):

- **Installer:** run `GovPolicyWeekly_Setup_*.exe`.
- **Portable:** fully extract `GovPolicyWeekly_windows_portable.zip`, then open `GovPolicyWeekly.exe`. Keep its supporting folders alongside it.

Windows 10/11, 64-bit. Packaged downloads do not require a separate Python or LibreOffice installation. The lean GitHub build uses an installed Microsoft Edge or Google Chrome for browser fallback.

On supported Windows releases, a download arrow appears in the upper right when a newer build is available. You can also check manually under **偏好设置**.

The desktop app checks for site, map and software updates. Installation requires confirmation. Windows builds with an updater download the matching installer or portable ZIP; older builds need a manual upgrade first. See [update feeds and recovery](docs/software-updates.md).

## Run From Source

Use Python 3.10 or newer. The desktop UI requires PySide6 6.10 or newer within the 6.x series.

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate
python -m pip install -r requirements-windows-build.txt
python desktop_app.py
```

On macOS, create a local double-clickable desktop launcher:

```bash
python scripts/create_mac_preview_app.py --production
```

This launcher references the current project and Python environment; it is not a standalone macOS distribution. Keep both in place.

Legacy interfaces remain available as `qt_app.py` and `app.py` (the latter requires Tkinter). Launch the offline design demo with `python ui_preview.py`.

## Generate a Report

1. Open **Collection center** and choose a date range and one or more sites. The 7-day and 30-day presets end yesterday.
2. Select **Rules only**, or configure an OpenAI-compatible service with its API base URL (e.g. `https://api.deepseek.com`), your key and a model from **Get models**. **Test actual call** requires confirmation and may incur charges.
3. Choose the output folder and options, then start generation.
4. Open the PDF from the collection center or **Policy library > Report history**. Follow source links and check the unresolved requests appendix. See [PDF layout](docs/pdf-layout.md).

**Scope:** The bundled configuration has 703 preset list entries across 30 sites. After filtering, URL overrides and deduplication, `core_urls()` yields **409 daily entry points**, not a count of all pages or columns. Up to three sites run in parallel by default. Three identical directory-only pages in a qualifying chain stop normal pagination and flag the column for review, not as a verified empty list. See [collection performance](docs/crawl-performance.md).

**Modes:** Standard uses caches and the configured model settings. **Rules only** skips model calls for this run. Ambiguous items default to **undecided** (`unjudged`), not excluded or failed; review them manually or start a new model-enabled task. Optional rule fallback does not relax date requirements. Deep verification starts a new task without caches, checks discovered candidates beyond list dates and continues past repeated empty directories. It is not a site-wide scan.

**Resuming a task:** For tasks that originally used a model, **Collection center** asks you to confirm possible API charges and the original date-review budget, including requests already used. This also applies to **Retry model only**. Your current collection preferences stay unchanged.

**Report files:** Bulk attachment downloads start **off on each launch**. Original links remain. The app stages the PDF, Word, Excel and JSON files, processes optional downloads, checks the files and publishes the PDF last. Individual attachment failures are warnings. A failed replacement triggers rollback; keep the backup and resume the task if another program blocks recovery. LibreOffice is not required.

**Task review:** Keep `data.json` next to the PDF. Inspect evidence, re-fetch missing text, edit or add verified items. Re-fetching does not add entries automatically. Saving a revision creates separate exports and `review_log.json`, preserving the original report and checkpoints.

On older reports with matching archived text, **另存新版** builds a separate edition using local evidence. It updates relevance, adds supported document and appointment details, and repairs incomplete appointment summaries. It does not refetch websites, contact a model, overwrite manual classifications or change the set of included articles.

**Attachment preview:** Selecting **Preview** makes a separate request to a public `gov.cn` host, even with bulk downloads off. Text is extracted locally from PDF, DOCX or XLSX files (up to 16 MiB and 120,000 characters). There is no OCR or automatic inclusion. Check the original for scans and truncated content. See [preview limits and review artifacts](docs/retrieval-quality.md).

Rules handle clear cases. The selected model can review uncertain classifications or disputed publication dates supported by dated excerpts. A model-selected date must match verifiable page evidence; content-rule fallback does not override the date requirement. Unconfirmed pre-period clues are listed separately in `historical_date_hints.json`.

Model discovery does not verify generation. Failed calls are marked as **not reviewed**, not excluded. A generation HTTP 401 pauses further uncached judgments for that run. See [model connection checks](docs/model-connection.md).

Date reviews have no fixed limit by default. To cap new date-review requests across all sites in one task, set the limit in the model settings or use `--date-review-budget N`. Cache hits are free of this limit; zero allows cached decisions only. Content classification requests are separate.

## Privacy and Local Settings

Bring your own model API credentials. Model requests are sent to the service you configure and may incur charges from that provider.

- API keys are masked in the UI and redacted from the new workspace's logs. Local settings are **not encrypted**.
- Topics, bookmarks, notes, review marks and reading positions are stored separately in local `reading.json`, not written into the original report.
- Settings use the user's application data directory: `~/Library/Application Support/GovPolicyWeekly/` on macOS, `%APPDATA%\GovPolicyWeekly\` on Windows, and the XDG configuration directory on Linux.
- On first use, the workspace can import a legacy `user_settings.json` from the application folder without modifying that file.
- Personal settings, environment files, reports, logs, caches, virtual environments and old development Git history are not part of the allowlisted source package.
- Do not upload local settings, credentials, personal paths or generated reports to a public issue or repository. Redact diagnostics before sharing them.

Maintainers should run `python scripts/prepare_github_source.py` before distributing source. Use `--upload-dir` with a **new destination path that does not already exist** to produce a checked browser-upload snapshot. The script checks known local credentials, common token formats and personal home paths, and stops on a match. These checks reduce risk; they cannot recognize every kind of private data.

## Command Line

```bash
python main.py --start-date 2026-10-01 --end-date 2026-10-07
```

For model configuration, set `GOV_REPORT_OPENAI_BASE_URL`, `GOV_REPORT_OPENAI_API_KEY` and `GOV_REPORT_OPENAI_MODEL` in your own environment. Never commit their real values. The command line also supports the legacy application-folder settings file; the new workspace passes its saved configuration directly to its worker.

Useful options include `--no-llm`, `--no-browser-fallback`, `--download-attachments`, `--workers 1`, `--no-cache`, `--full-scan` and `--allow-rule-fallback`. Attachments are not downloaded by default. Run `python main.py --help` for the full list.

## Tests and Builds

Run from the project root with the environment activated. For headless Qt on macOS/Linux, set `QT_QPA_PLATFORM=offscreen` and `QT_QUICK_BACKEND=software` in the shell.

```bash
python -B -m unittest discover -s tests -v
python -B scripts/test_workbench.py
python -B scripts/test_workbench_interactions.py
python -B desktop_app.py --self-test release-check/desktop-self-test.json
python -B desktop_app.py --smoke-test --artifacts release-check/desktop-integration
python -B ui_preview.py --smoke-test
```

The workbench checks use temporary reports or in-memory records. The desktop smoke test runs the worker and exporters against local HTTP and model fixtures, without paid APIs or live government sites.

GitHub Actions can build and check the Windows executable, installer and portable archive. A version tag triggers release publication after checks pass; a manual workflow run produces test artifacts. See [Windows build instructions](WINDOWS_BUILD.md).

## Website Coverage and Credits

The latest documented site-navigation review covers 30 sites on **2026-10-18**, including public columns, pagination, buttons, dropdowns and search entry points. It does not certify all historical pages, authenticated services or form submissions. See the [site audit](docs/site-audit-2026-10-18.md) and [changelog](CHANGELOG.md). Sites may change after any test.

Icons: Lucide, ISC license. Wallpaper attribution and the Unsplash license are documented in [asset credits](ui/preview/assets/ATTRIBUTION.md). The glass effect is a custom cross-platform Qt implementation, not Apple's native Liquid Glass API; motion references are documented in [UI notes](ui/preview/README.md).
