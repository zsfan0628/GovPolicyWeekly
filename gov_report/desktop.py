"""Production controller for the Qt Quick workspace."""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import queue
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import requests
import yaml
from PySide6.QtCore import QTimer, Slot
from PySide6.QtWidgets import QFileDialog

from ui_preview import APP_DIR, ROOT, Workspace
from .task_state import TaskState
from .llm_transport import access_diagnostic
from .review import report_period, read_records
from .archive import catalogue


PROGRESS_PREFIX = "@@GOV_PROGRESS "
DEFAULTS = {
    "openai_base_url": "", "openai_api_key": "", "openai_model": "",
    "use_llm": True, "download_attachments": False, "browser_fallback": True,
    "date_review_budget": None,
    "intro_seen": False, "always_intro": False,
    "strict_mode": True, "verify_ssl": True, "allow_rule_fallback": False,
    "sleep_seconds": 0.5, "reduced_motion": False, "reduced_transparency": False,
}


def settings_directory() -> Path:
    if os.getenv("GOV_REPORT_HOME"):
        return Path(os.environ["GOV_REPORT_HOME"]).expanduser()
    if sys.platform == "win32":
        return Path(os.getenv("APPDATA", str(Path.home()))) / "GovPolicyWeekly"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "GovPolicyWeekly"
    return Path(os.getenv("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "GovPolicyWeekly"


class SettingsStore:
    def __init__(self, path: Path | None = None, legacy: Path | None = None):
        self.path = path or settings_directory() / "user_settings.json"
        self.legacy = legacy if legacy is not None else APP_DIR / "user_settings.json"

    def load(self) -> dict:
        path = self.path if self.path.exists() else self.legacy
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                             prefix=".settings-", suffix=".tmp", delete=False) as handle:
                temporary = Path(handle.name)
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)


def normalize_api_url(value: str) -> str:
    parts = urlsplit(value.strip())
    if parts.scheme not in {"http", "https"} or not parts.netloc or parts.username or parts.password:
        raise ValueError("接口地址应为 http:// 或 https:// 开头的服务地址，不能包含账号密码")
    if parts.query or parts.fragment:
        raise ValueError("接口地址不能包含查询参数或片段，请填写服务的 API 根地址")
    path = parts.path.rstrip("/")
    for suffix in ("/chat/completions", "/responses", "/models"):
        if path.endswith(suffix):
            path = path[:-len(suffix)]
            break
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def fetch_model_catalogue(base_url: str, api_key: str, verify_ssl: bool) -> tuple[list[str], str]:
    base = normalize_api_url(base_url)
    if not api_key.strip():
        raise ValueError("请先填写 API Key")
    endpoints = [base + "/models"]
    if not urlsplit(base).path:
        endpoints.append(base + "/v1/models")
    for index, endpoint in enumerate(endpoints):
        try:
            response = requests.get(endpoint, headers={"Authorization": f"Bearer {api_key.strip()}"},
                                    timeout=(10, 30), verify=verify_ssl)
        except requests.exceptions.SSLError:
            raise ValueError("模型列表 TLS 证书校验失败，请检查证书链") from None
        except requests.exceptions.ProxyError:
            raise ValueError("模型列表代理连接失败，请检查系统代理") from None
        except requests.Timeout:
            raise ValueError("获取模型列表超时，请检查网络后重试") from None
        except requests.RequestException:
            raise ValueError("模型列表网络连接失败，未取得服务端响应") from None
        if response.status_code in (404, 405) and index + 1 < len(endpoints):
            continue
        if response.status_code in (401, 402, 403):
            raise ValueError(access_diagnostic(response))
        if response.status_code >= 400:
            raise ValueError(f"模型列表返回 HTTP {response.status_code}，请检查接口路径或稍后重试")
        try:
            payload = response.json()
        except ValueError:
            raise ValueError("模型列表未返回 JSON，请确认填写的是 API 根地址而非网页地址") from None
        values = payload.get("data", payload.get("models", [])) if isinstance(payload, dict) else payload
        if not isinstance(values, list):
            raise ValueError("接口返回的不是模型列表，请确认该服务支持 /models 接口")
        identifiers = set()
        for item in values:
            value = item.get("id") or item.get("name") if isinstance(item, dict) else item
            if isinstance(value, str) and value.strip():
                identifiers.add(value.strip())
        models = sorted(identifiers)
        if not models:
            raise ValueError("接口未返回可用模型，请检查账号权限或联系接口服务商")
        return models, endpoint[:-len("/models")]
    raise ValueError("未找到模型接口")


class DesktopController(Workspace):
    def __init__(self, sources, store: SettingsStore | None = None, resource_dir: Path = ROOT, *, enable_updates=False):
        super().__init__(sources)
        self.store = store or SettingsStore()
        self.archive.configure(self.store.path.parent)
        self.resource_dir = resource_dir
        self.config = {**DEFAULTS, **self.store.load()}
        self.config["download_attachments"] = False
        default_output = Path.home() / "Documents" / "GovPolicyWeekly" / "output" if getattr(sys, "frozen", False) else APP_DIR / "output"
        self.config.setdefault("output_root", str(default_output))
        self._output = str(Path(self.config["output_root"]).expanduser().absolute())
        self._initial_settings = dict(self.config)
        models = self.config.get("model_options", [])
        self._model_options = [value for value in models if isinstance(value, str)] if isinstance(models, list) else []
        selected_model = self.config.get("openai_model", "")
        if selected_model and selected_model not in self._model_options:
            self._model_options.append(selected_model)
        if enable_updates:
            from .update_ui import UpdateUI
            self._updater = UpdateUI(self, self.resource_dir/'config', self.store.path.parent)
            QTimer.singleShot(3500, self._updater.check)
        selected = self.config.get("selected_sources")
        if isinstance(selected, list):
            for row in sources.rows:
                row["selected"] = row["siteName"] in selected
        self.events = queue.Queue()
        self.process = None
        self._reader = None
        self._run_id = None
        self._started_at = None
        self._stopping = False
        self._models_loading = False
        self._closing = False
        self._closed = False
        self._model_request = 0
        self._scan_request = 0
        self._last_pdf = ""
        self._completed_payload = None
        self._errors = 0
        self._known_secrets = {self.config.get("openai_api_key", "")}
        self._pending_model = None
        self._model_testing = False
        self._model_test_result = ""
        self._probe_process = None
        self._task_path = self.config.get("last_task_path", "")
        self._coverage = {}
        self._site_hits = {}
        self._site_errors = {}
        self._attachment_errors = 0
        self._resume_request = None
        self._resume_confirmation = None
        self._refresh_coverage()
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._drain)
        self.timer.start()
        self.add_log("READY", "采集工作台已就绪")
        self.add_log("INFO", "构建：" + self.buildLabel)
        self.add_log("INFO", f"已载入 {sources.total} 个站点；政策与人事核心栏目，最多三站并行")
        self.add_log("INFO", "PDF 可由内置引擎生成，不依赖 LibreOffice")
        self.refreshReports()

    def add_log(self, level, message):
        for secret in getattr(self, "_known_secrets", ()):
            if secret:
                message = str(message).replace(secret, "[已隐藏密钥]")
        super().add_log(level, message)

    def _options(self, options):
        data = dict(options)
        result = dict(self.config)
        for key, default in DEFAULTS.items():
            if key not in data:
                continue
            if isinstance(default, bool):
                result[key] = bool(data[key])
            elif key == "date_review_budget":
                value = data[key]
                if value is not None and (type(value) not in (int, float) or not 0 <= value <= 2147483647 or int(value) != value):
                    raise ValueError("日期复核请求上限必须是非负整数")
                result[key] = None if value is None else int(value)
            elif key == "sleep_seconds":
                value = float(data[key])
                if not math.isfinite(value) or not 0 <= value <= 60:
                    raise ValueError("请求间隔应在 0 到 60 秒之间")
                result[key] = value
            else:
                result[key] = str(data[key]).strip()
        for key in ("start_date", "end_date"):
            if key in data:
                result[key] = str(data[key])
        result["output_root"] = self._output
        if self._task_path and Path(self._task_path).is_file():
            result["last_task_path"] = self._task_path
        result["model_options"] = list(self._model_options)
        result["selected_sources"] = [row["siteName"] for row in self.sources.rows if row["selected"]]
        return result

    @Slot("QVariantMap")
    def saveConfig(self, options):
        try:
            updated = self._options(options)
            self._known_secrets.add(updated.get("openai_api_key", ""))
            if updated != self.config or not self.store.path.exists():
                model_changed = any(updated.get(k) != self.config.get(k) for k in ("openai_base_url", "openai_api_key", "openai_model"))
                self.store.save(updated)
                self.config = updated
                if model_changed and self._model_test_result and not self._model_testing:
                    self._model_test_result = "配置已改变，请重新测试"
                    self.changed.emit()
        except (OSError, ValueError, TypeError) as error:
            self.add_log("ERROR", f"配置保存失败：{error}")
            self.toast.emit("配置未能保存，请检查用户目录的写入权限")

    @Slot(str, str, bool)
    def fetchModels(self, base_url, api_key, verify_ssl=True):
        if self._models_loading or self._running or self._model_testing:
            return
        try:
            normalize_api_url(base_url)
            if not api_key.strip():
                raise ValueError("请先填写 API Key")
        except ValueError as error:
            self.toast.emit(str(error))
            return
        self._known_secrets.add(api_key.strip())
        self._model_request += 1
        request = self._model_request
        self._models_loading = True
        self._pending_model = (base_url.strip(), api_key.strip())
        self.modelsChanged.emit()

        def work():
            try:
                catalogue = fetch_model_catalogue(base_url, api_key, verify_ssl)
                self.events.put(("models", request, catalogue))
            except Exception as error:
                self.events.put(("model_error", request, str(error)))
        threading.Thread(target=work, daemon=True).start()

    @Slot("QVariantMap")
    def testModel(self, options):
        if self._running or self._models_loading or self._model_testing:
            return
        try:
            config = self._options(options)
            config["openai_base_url"] = normalize_api_url(config["openai_base_url"])
            if not config["openai_api_key"] or not config["openai_model"]:
                raise ValueError("请填写 API Key 并选择模型")
        except (ValueError, TypeError) as error:
            self.toast.emit(str(error))
            return
        self.saveConfig(config)
        fingerprint = tuple(config[k] for k in ("openai_base_url", "openai_api_key", "openai_model"))
        self._model_testing = True
        self._model_test_result = "正在测试真实生成接口…"
        self.changed.emit()
        def work():
            try:
                with tempfile.TemporaryDirectory(prefix="gov-model-probe-") as folder:
                    log = Path(folder) / "probe.log"
                    env = os.environ.copy()
                    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
                               GOV_REPORT_OPENAI_BASE_URL=config["openai_base_url"],
                               GOV_REPORT_OPENAI_API_KEY=config["openai_api_key"],
                               GOV_REPORT_OPENAI_MODEL=config["openai_model"])
                    env.pop("GOV_REPORT_WORKER_LOG", None)
                    frozen = getattr(sys, "frozen", False)
                    if frozen:
                        env["GOV_REPORT_WORKER_LOG"] = str(log)
                    command = [sys.executable] + (["--run-cli"] if frozen else ["-u", str(ROOT / "main.py")]) + ["--test-model"]
                    process = subprocess.Popen(command, cwd=APP_DIR, env=env, stdout=subprocess.PIPE,
                                               stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                               creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
                    self._probe_process = process
                    if self._closed:
                        process.kill()
                    try:
                        output, _ = process.communicate(timeout=180)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate()
                        raise ValueError("模型测试超过 180 秒，已停止，请检查网络或服务状态") from None
                    if frozen and log.exists():
                        output = log.read_text(encoding="utf-8", errors="replace")
                    lines = [line[len("@@GOV_MODEL_TEST "):] for line in output.splitlines() if line.startswith("@@GOV_MODEL_TEST ")]
                    if process.returncode != 0 or not lines:
                        raise ValueError("测试进程未返回有效结果，请检查配置或重启软件")
                    result = json.loads(lines[-1])
                    self.events.put(("model_test", fingerprint, result))
            except Exception as error:
                message = str(error) if isinstance(error, ValueError) else f"测试进程异常：{type(error).__name__}"
                self.events.put(("model_test", fingerprint, {"ok": False, "error": message}))
            finally:
                self._probe_process = None
        threading.Thread(target=work, daemon=True).start()

    def _refresh_coverage(self):
        try:
            if self._task_path and Path(self._task_path).is_file():
                self._coverage = TaskState(self._task_path).summary()
            else:
                self._task_path = ""
        except Exception:
            self._task_path = ""

    @Slot(str, "QVariantMap")
    def resumeTask(self, mode, options):
        if self._running or self._model_testing or self._models_loading or mode not in {"resume", "failed", "llm"}:
            return
        self._resume_confirmation = None
        try:
            if not self._task_path or not Path(self._task_path).is_file():
                raise ValueError("没有可恢复的任务")
            task = TaskState(self._task_path)
            meta = task.get("meta", "", "task")
            if not meta:
                raise ValueError("任务记录尚未建立，请重新开始")
            config = self._options(options)
            if mode == "llm" and not meta["use_llm"]:
                self.toast.emit("原任务未启用模型，没有待重试的模型判断")
                return
            if meta["use_llm"]:
                if not all(config[k] for k in ("openai_base_url","openai_model","openai_api_key")):
                    self.toast.emit("原任务启用了模型，请先补全模型配置，或新建仅规则任务")
                    return
                endpoint = urlsplit(normalize_api_url(config["openai_base_url"])).hostname
                limit = meta.get("date_review_budget")
                used = (task.get("budget", "", "date_requests") or {}).get("used", 0)
                budget = "不限" if limit is None else f"{limit} 次"
                warning = ""
                if not config["use_llm"] or options.get("rules_only"):
                    warning = "当前未启用模型，恢复原任务将仅为本次启用。\n"
                if limit != config["date_review_budget"]:
                    warning += "日期复核额度与当前设置不同，恢复时沿用原任务额度。\n"
                message = (f"{meta['start_date']} 至 {meta['end_date']}   ·   {len(meta['sources'])} 个站点\n"
                           f"{endpoint}   /   {config['openai_model']}\n"
                           f"原任务日期复核上限：{budget}，累计已用 {used} 次。\n\n"
                           f"{warning}内容复判不受日期额度限制。继续会向所选服务发送待核内容，"
                           "可能产生 API 费用，不会更改当前采集偏好。")
                self._resume_confirmation = (self._task_path, mode, meta, config)
                self.resumeModelRequested.emit(message)
                return
            self._resume(self._task_path, mode, meta, config)
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            self.toast.emit("无法恢复该任务，记录可能缺失或损坏，请新建任务")

    @Slot(bool)
    def confirmResume(self, accept):
        pending, self._resume_confirmation = self._resume_confirmation, None
        if not accept or not pending or self._running:
            return
        path, mode, meta, config = pending
        try:
            if (path != self._task_path or not Path(path).is_file() or
                    TaskState(path).get("meta", "", "task") != meta):
                self.toast.emit("任务记录已改变，请重新确认")
                return
            self._resume(path, mode, meta, config)
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            self.toast.emit("未能恢复原任务，请检查任务记录")

    def _resume(self, path, mode, meta, config):
        config.update(strict_mode=meta["strict"], use_llm=meta["use_llm"],
                      allow_rule_fallback=meta["allow_rule_fallback"],
                      date_review_budget=meta.get("date_review_budget"))
        self._resume_request = (path, mode, meta)
        try:
            self.start(meta["start_date"], meta["end_date"], config)
        finally:
            self._resume_request = None

    @Slot()
    def chooseOutput(self):
        if self._running:
            return
        folder = QFileDialog.getExistingDirectory(None, "选择输出目录", self._output)
        if folder:
            self._output = folder
            self.saveConfig({})
            self.changed.emit()
            self.refreshReports()

    @Slot()
    def refreshReports(self):
        self._scan_request += 1
        request = self._scan_request
        output = Path(self._output)
        runtime = self.store.path.parent / "runtime"
        checkpoint = self._task_path
        def scan():
            rows = []
            try:
                for path in output.rglob("*.pdf") if output.is_dir() else []:
                    if "attachments" in path.parts or any(p.startswith(".review-") for p in path.parts):
                        continue
                    try:
                        stat = path.stat()
                        reviewable = bool(report_period(path) and (path.parent / "data.json").is_file())
                        search = ""
                        records = []
                        highlights = []
                        fingerprint = ""
                        if reviewable:
                            try:
                                records = read_records(path.parent)
                                fingerprint = ":".join(str(p.stat().st_mtime_ns) if p.exists() else "-"
                                    for p in (path.parent / f for f in ("data.json", "runtime_summary.json",
                                              "coverage_summary.json", "rejected_candidates.json")))
                                search = " ".join(str(r.get(key, "")) for r in records
                                                  for key in ("title", "source_name", "related_directions", "summary"))
                                seen = set()
                                for i, r in enumerate(records):
                                    key = (r.get("title", ""), r.get("source_name", ""), r.get("publish_date", ""))
                                    if key in seen:
                                        continue
                                    seen.add(key)
                                    highlights.append(dict(title=key[0], agency=key[1], date=key[2], uid=i,
                                                           tier=r.get("policy_tier") or r.get("category", "")))
                                    if len(highlights) == 12:
                                        break
                            except (OSError, ValueError, TypeError, AttributeError):
                                reviewable = False
                                highlights = []
                        rows.append(dict(reportName=path.stem, reportPath=str(path),
                                         records=records if reviewable else [], fingerprint=fingerprint,
                                         reviewable=reviewable, revision=(path.parent / "review_log.json").is_file(),
                                         reportSearch=search, highlights=highlights,
                                         reportDate=dt.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                                         reportSize=f"{stat.st_size / 1024:.0f} KB", modified=stat.st_mtime))
                    except OSError:
                        continue
                rows.sort(key=lambda row: row["modified"], reverse=True)
                snapshot = catalogue(rows, runtime=runtime, checkpoint=checkpoint)
                for row in rows:
                    row.pop("records", None)
                self.events.put(("reports", request, (rows, snapshot)))
            except (OSError, TypeError, ValueError, AttributeError) as error:
                self.events.put(("report_error", request, str(error)))
        threading.Thread(target=scan, daemon=True).start()

    @Slot(str, str, "QVariantMap")
    def start(self, start_date, end_date, options=None):
        if self._running or self._models_loading or self._model_testing:
            return
        try:
            start = dt.date.fromisoformat(start_date)
            end = dt.date.fromisoformat(end_date)
            if start > end:
                raise ValueError("开始日期不能晚于结束日期")
            config = self._options(options or {})
            selected = [row for row in self.sources.rows if row["selected"]]
            if self._resume_request:
                names = {s["name"] for s in self._resume_request[2]["sources"]}
                selected = [row for row in self.sources.rows if row["siteName"] in names]
            if not selected:
                raise ValueError("请至少选择一个采集站点")
            rules_only = not self._resume_request and bool((options or {}).get("rules_only"))
            if config["use_llm"] and not rules_only:
                config["openai_base_url"] = normalize_api_url(config["openai_base_url"])
                if not config["openai_api_key"]:
                    raise ValueError("请填写 API Key，或关闭大模型后按规则运行")
                if not config["openai_model"]:
                    raise ValueError("请先获取并选择一个模型")
            run_id = uuid.uuid4().hex
            run_dir = self.store.path.parent / "runtime" / run_id
            run_dir.mkdir(parents=True)
            names = {row["siteName"] for row in selected}
            source_path = run_dir / "sources.yaml"
            source_data = self._resume_request[2]["sources"] if self._resume_request else [row for row in self.sources.source_data if row["name"] in names]
            source_path.write_text(yaml.safe_dump(source_data,
                                                  allow_unicode=True, sort_keys=False), encoding="utf-8")
            out_root = Path(self._output)
            out_root.mkdir(parents=True, exist_ok=True)
            if self._resume_request:
                self._known_secrets.add(config.get("openai_api_key", ""))
            else:
                self._resume_confirmation = None
                self.saveConfig({**config, "start_date": start_date, "end_date": end_date})
            if rules_only:
                config["use_llm"] = False
            command = [sys.executable]
            command += ["--run-cli"] if getattr(sys, "frozen", False) else ["-u", str(ROOT / "main.py")]
            command += ["--start-date", start_date, "--end-date", end_date, "--output-root", str(out_root),
                        "--sources", str(source_path), "--keywords", str(self.resource_dir / "config" / "keywords.yaml"),
                        "--manual-urls", str(self.resource_dir / "input" / "manual_urls.txt"),
                        "--max-channels-per-source", "0", "--max-detail-per-source", "0",
                        "--sleep", str(config["sleep_seconds"]), "--progress-json"]
            task_path = Path(self._resume_request[0]) if self._resume_request else run_dir / "task.sqlite3"
            if self._resume_request:
                command += ["--resume-task", str(task_path), "--retry-mode", self._resume_request[1]]
            else:
                command += ["--task-state", str(task_path)]
                if config["date_review_budget"] is not None:
                    command += ["--date-review-budget", str(config["date_review_budget"])]
                if (options or {}).get("fresh_check"):
                    command.extend(("--no-cache", "--verify-dates"))
            if config["download_attachments"]:
                command.append("--download-attachments")
            for key, flag in (("use_llm", "--no-llm"), ("download_attachments", "--no-download-attachments"),
                              ("browser_fallback", "--no-browser-fallback"), ("strict_mode", "--loose"),
                              ("verify_ssl", "--no-verify-ssl")):
                if not config[key]:
                    command.append(flag)
            if config["allow_rule_fallback"]:
                command.append("--allow-rule-fallback")
            environment = os.environ.copy()
            environment.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
                               GOV_REPORT_OPENAI_API_KEY=config["openai_api_key"],
                               GOV_REPORT_OPENAI_BASE_URL=config["openai_base_url"],
                               GOV_REPORT_OPENAI_MODEL=config["openai_model"])
            environment.pop("GOV_REPORT_WORKER_LOG", None)
            worker_log = None
            if getattr(sys, "frozen", False):
                worker_log = run_dir / "worker.log"
                worker_log.touch()
                environment["GOV_REPORT_WORKER_LOG"] = str(worker_log)
            process = subprocess.Popen(command, cwd=APP_DIR, env=environment,
                                       stdout=subprocess.DEVNULL if worker_log else subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                       start_new_session=os.name != "nt",
                                       creationflags=(subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0)
        except (ValueError, OSError, TypeError) as error:
            self.add_log("ERROR", f"无法启动：{error}")
            self.activity.put("launch-error", "warning", "未能开始采集", "请核对日期、站点与模型配置。", "debug")
            self.toast.emit(str(error))
            return
        self.process = process
        self._task_path = str(task_path)
        self._coverage = {}
        if task_path.is_file():
            self._refresh_coverage()
        self._run_id = run_id
        self._active = selected
        self._running = True
        self._stopping = False
        self._state = "采集中"
        self._current = selected[0]["siteName"]
        self._phase = "准备采集"
        self._done = self._pages = self._hits = self._errors = 0
        self._stage_stats = {}
        self._active_sources = {}
        self._current_column = ""
        self._completed_payload = None
        self._last_pdf = ""
        self._started_at = time.monotonic()
        self._elapsed_seconds = 0
        self._site_hits.clear()
        self._site_errors.clear()
        self._attachment_errors = 0
        self.activity.clear()
        self.siteProgressChanged.emit()
        self.activity.put("start", "started", "已开始整理本期周报",
                          f"{start_date} 至 {end_date}，共选择 {len(selected)} 个站点")
        self.add_log("START", f"任务开始  {start_date} 至 {end_date} · {len(selected)} 个站点")
        self.changed.emit()
        self._reader = threading.Thread(target=self._read_worker, args=(process, run_id, worker_log), daemon=True)
        self._reader.start()

    def _read_worker(self, process, run_id, worker_log):
        try:
            if worker_log:
                with worker_log.open(encoding="utf-8", errors="replace") as stream:
                    while True:
                        line = stream.readline()
                        if line:
                            self.events.put(("line", run_id, line))
                        elif process.poll() is not None:
                            for line in stream.read().splitlines():
                                self.events.put(("line", run_id, line))
                            break
                        else:
                            time.sleep(0.05)
            else:
                for line in process.stdout:
                    self.events.put(("line", run_id, line))
        except Exception as error:
            self.events.put(("line", run_id, f"读取任务日志失败：{error}"))
        finally:
            if process.stdout:
                process.stdout.close()
            self.events.put(("finished", run_id, process.wait()))

    def _progress(self, event):
        kind = event.get("event")
        if kind in {"task_ready", "coverage"}:
            self._coverage = event.get("summary", {})
            if kind == "task_ready":
                # Write only after the CLI has successfully initialized its checkpoint.
                # Mutating self.config here would bypass saveConfig's change detection.
                self.saveConfig({})
        elif kind == "source_started":
            self._current = str(event.get("source", ""))
            self._site_hits[self._current] = 0
            self._phase = "栏目与列表"
            self._active_sources[self._current] = self._phase
            self.activity.put("site:"+self._current, "working", self._current, "正在查找统计周期内的文章")
        elif kind == "page_processed":
            self._pages += 1
            self._phase = "详情提取" if event.get("kind") == "detail" else "栏目与列表"
        elif kind == "stage_started":
            labels = {"list": "栏目与列表", "list_parse": "识别列表", "detail": "详情提取", "llm": "模型判断", "attachment": "附件下载"}
            self._phase = labels.get(event.get("kind"), "采集中")
            self._current = str(event.get("source", self._current))
            self._current_column = str(event.get("column") or event.get("url") or "")
            if self._current:
                self._active_sources[self._current] = self._phase
        elif kind == "stage_finished":
            if event.get("date_budget_skipped"):
                return
            stage = self._stage_stats.setdefault(event.get("kind"), {"count": 0, "seconds": 0, "cache_hits": 0, "errors": 0})
            stage["count"] += 1
            stage["seconds"] += max(0, float(event.get("seconds", 0)))
            stage["cache_hits"] += int(bool(event.get("cache_hit")))
            stage["errors"] += int(bool(event.get("error")))
            stage["deferred"] = stage.get("deferred", 0) + int(bool(event.get("deferred")))
        elif kind == "record_included":
            self._hits += 1
            name = str(event.get("source") or "")
            if name in self._site_hits and name in self._active_sources:
                self._site_hits[name] = self._site_hits.get(name, 0) + 1
                if not self._site_errors.get(name):
                    self.activity.put("site:"+name, "working", name, f"已收录 {self._site_hits[name]} 条，继续检查中")
            self._phase = "分类与汇总"
        elif kind == "issue_resolved":
            name = str(event.get("source") or "")
            known = self._site_errors.get(name, {})
            key = str(event.get("url") or "").partition("#")[0]
            if known.pop(("candidate",key), None) is not None:
                self._errors -= 1
                self._show_site_activity(name)
        elif kind == "source_finished":
            self._done += 1
            name = str(event.get("source", ""))
            self._active_sources.pop(name, None)
            summary = next((s for s in self._coverage.get("sources", []) if s.get("name")==name), {})
            count = summary.get("counts", {}).get("included", self._site_hits.get(name, 0))
            outcome = summary.get("status")
            if outcome == "complete":
                self._errors -= len(self._site_errors.pop(name, {}))
            uncertain = outcome in {"partial","failed","pending"} or (not outcome and bool(self._site_errors.get(name)))
            if uncertain:
                status = "本站采集失败" if outcome == "failed" else "部分内容待核查"
            else:
                status = "已沿用上次结果" if event.get("reused") else "已检查"
            self.activity.put("site:"+name, "warning" if uncertain else "done", name,
                              f"{status} · 收录 {count} 条", "coverage" if uncertain else "")
        elif kind == "error":
            name = str(event.get("source") or "补充链接")
            if event.get("kind") == "attachment":
                self._errors += 1
                self._attachment_errors += 1
                self.activity.put("attachments", "warning", "部分附件未下载",
                                  f"有 {self._attachment_errors} 次下载失败，周报仍保留附件链接。", "debug")
            else:
                stage = event.get("kind", "source")
                group = "candidate" if stage in {"llm","detail"} else stage
                key = (group, str(event.get("url") or "").partition("#")[0])
                known = self._site_errors.setdefault(name, {})
                if key not in known:
                    self._errors += 1
                known[key] = event.get("failure_kind") or stage
                self._show_site_activity(name)
        elif kind == "export_started":
            self._state = "生成报告中"
            self._phase = "PDF 报告"
            self._hits = int(event.get("record_count", self._hits))
            self.activity.put("report", "working", "正在排版本期周报", f"共 {self._hits} 条收录信息")
        elif kind == "manual_started":
            self._current = "手工补充链接"
            self._phase = "详情提取"
        elif kind == "report_ready":
            pdf = Path(event.get("paths", {}).get("pdf", ""))
            if pdf.is_file() and pdf.suffix.lower() == ".pdf":
                self._last_pdf = str(pdf.absolute())
                self.activity.put("report", "done", "周报 PDF 已生成", f"本期收录 {self._hits} 条信息", "report")
                self.add_log("DONE", "PDF 已生成，可立即打开")
                self.refreshReports()
        elif kind == "attachments_started":
            self._state = "正在下载附件"
            self._phase = "附件下载"
            self.activity.put("attachments", "working", "正在检查并下载附件", "完成后一起保存本期报告")
        elif kind == "completed":
            self._completed_payload = event
            self._hits = int(event.get("record_count", self._hits))
        if kind in {"task_ready", "coverage", "source_started", "record_included", "source_finished"}:
            self.siteProgressChanged.emit()
        self.changed.emit()

    def _show_site_activity(self, name):
        issues = self._site_errors.get(name, {})
        scanning = name in self._site_hits and name in self._active_sources
        if not issues:
            self.activity.put("site:"+name, "working" if scanning else "done", name,
                              "已更新核查结果，继续处理中" if scanning else "先前待核查的记录已处理")
            return
        labels = {"content_unparsed":"正文未取得", "date_unverified":"发布日期不明确", "date_conflict":"日期线索冲突",
                  "date_budget_exhausted":"日期复核请求已达上限",
                  "not_found":"页面不存在", "access_blocked":"访问受限", "browser_blocked":"浏览器请求受限",
                  "timeout":"请求超时", "rate_limited":"请求频率受限", "tls":"证书校验失败",
                  "llm_failed":"模型未完成判断", "llm":"模型未完成判断", "list":"栏目请求未成功",
                  "detail":"文章待核查", "source":"站点处理出错"}
        by_url = {url or group: reason for (group,url),reason in issues.items()}
        counts = Counter(labels.get(reason, "请求未成功") for reason in by_url.values())
        detail = "；".join(f"{label} × {n}" for label,n in counts.items())
        prefix = "仍在采集" if scanning and "source" not in issues.values() else "待核查"
        self.activity.put("site:"+name, "warning", name, prefix+" · "+detail)

    def _drain(self):
        for _ in range(200):
            try:
                kind, token, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind in {"line", "finished"} and token == self._run_id:
                if kind == "finished":
                    self._finish(value)
                else:
                    text = value.rstrip("\r\n")
                    if text.startswith(PROGRESS_PREFIX):
                        try:
                            payload = json.loads(text[len(PROGRESS_PREFIX):])
                            if isinstance(payload, dict):
                                self._progress(payload)
                        except (ValueError, TypeError):
                            self.add_log("WARN", "忽略一条无法解析的进度事件")
                    elif text:
                        self.add_log("ERROR" if "[ERROR]" in text or "失败:" in text else "INFO", text)
            elif kind in {"models", "model_error"} and token == self._model_request:
                self._models_loading = False
                current = (self.config.get("openai_base_url", ""), self.config.get("openai_api_key", ""))
                if self._pending_model != current:
                    self.toast.emit("接口配置已改变，请重新获取模型")
                elif kind == "models":
                    models, base_url = value
                    self._model_options = models
                    self.apiBaseResolved.emit(base_url)
                    self.saveConfig({"openai_base_url": base_url})
                    self.add_log("INFO", f"已获取 {len(models)} 个模型")
                    self.activity.put("models", "done", "模型列表已更新", f"可以从 {len(models)} 个模型中选择")
                    self.toast.emit(f"已获取 {len(models)} 个模型")
                else:
                    self.add_log("ERROR", f"获取模型失败：{value}")
                    self.activity.put("models", "warning", "未能取得模型列表", "请检查接口地址、密钥或服务访问权限。", "debug")
                    self.toast.emit("获取模型失败，详情见技术明细")
                self.modelsChanged.emit()
            elif kind == "reports" and token == self._scan_request:
                rows, snapshot = value
                self.reports.replace(rows)
                self.archive.replace(snapshot)
            elif kind == "report_error" and token == self._scan_request:
                self.add_log("WARN", f"报告列表读取失败：{value}")
                self.activity.put("report-list", "warning", "未能读取历史报告", "请检查输出目录是否可访问。", "debug")
            elif kind == "model_test":
                self._model_testing = False
                current = tuple(self.config.get(k, "") for k in ("openai_base_url", "openai_api_key", "openai_model"))
                if current != token:
                    self._model_test_result = "配置已改变，请重新测试"
                elif value.get("ok"):
                    self._model_test_result = f"调用通过 · {value.get('seconds', 0)} 秒 · {value.get('api_style', '')} / {value.get('response_mode', '')}"
                else:
                    self._model_test_result = "调用失败：" + value.get("error", "未返回有效判断")
                for secret in self._known_secrets:
                    if secret:
                        self._model_test_result = self._model_test_result.replace(secret, "[已隐藏密钥]")
                self.add_log("INFO" if value.get("ok") else "ERROR", self._model_test_result)
                if current == token:
                    ok = bool(value.get("ok"))
                    self.activity.put("model-test", "done" if ok else "warning",
                                      "模型调用测试通过" if ok else "模型调用测试失败",
                                      "已使用测试样例验证接口。" if ok else "请核对所选模型和服务权限。", "" if ok else "debug")
                self.changed.emit()
        if self._running:
            seconds = time.monotonic() - self._started_at
            if int(seconds) != int(self._elapsed_seconds):
                self._elapsed_seconds = seconds
                self.changed.emit()

    def _recover_interrupted_export(self):
        if not self._task_path:
            return
        from .task_state import task_lock
        try:
            with task_lock(Path(self._task_path)):
                meta = TaskState(self._task_path).get("meta", "", "task")
                if not meta or not meta.get("output_dir"):
                    return
                folder = Path(meta["output_dir"])
                if not any(folder.glob(".review-publish-*/pending.json")):
                    return
                from .date_utils import resolve_date_range
                from .report import recover_publication
                start,end = resolve_date_range(start_date=meta["start_date"],end_date=meta["end_date"])
                recover_publication(folder,start,end)
                self.refreshReports()
        except (KeyError, TypeError, OSError, ValueError, sqlite3.Error):
            self.add_log("WARN","未能完全恢复上一次导出，请关闭占用文件后继续任务。")

    def _finish(self, code):
        self._refresh_coverage()
        was_stopping = self._stopping
        if was_stopping or code:
            self._recover_interrupted_export()
        self._elapsed_seconds = time.monotonic() - self._started_at
        self._running = False
        self._active_sources = {}
        self.siteProgressChanged.emit()
        self._stopping = False
        payload = self._completed_payload or {}
        pdf = Path(payload.get("paths", {}).get("pdf", ""))
        if was_stopping:
            self._state = "已停止"
            self._phase = "任务已停止"
            self.activity.interrupt("本次检查已停止")
            self.activity.put("end", "paused", "采集已停止", "已记录本次任务的处理进度。", "coverage" if self.hasTask else "")
            self.add_log("STOP", "任务已停止，未完成的报告不会标记为成功")
        elif code == 0 and pdf.is_file() and pdf.suffix.lower() == ".pdf":
            incomplete = any(self._coverage.get(k, 0) for k in ("partial", "failed", "pending"))
            self._state = "报告已生成（采集不完整）" if incomplete else "已完成（有警告）" if self._errors else "已完成"
            self._phase = "报告已生成"
            self._last_pdf = str(pdf.absolute())
            self.activity.put("report", "done", "周报 PDF 已生成", f"本期收录 {self._hits} 条信息", "report")
            if "attachments" in self.activity.index_by_key and not self._attachment_errors:
                self.activity.put("attachments", "done", "附件处理已结束")
            if incomplete or self._errors:
                self.activity.put("end", "warning", "本次采集有待核查项",
                                  "报告已生成，可查看站点覆盖情况和未完成的项目。", "coverage" if self.hasTask else "debug")
            uncertain = self._coverage.get("counts",{}).get("unjudged",0)
            if uncertain:
                self.activity.put("undecided", "warning", f"{uncertain} 条规则未定",
                                  "未启用模型，这些候选可在任务回顾中核查。","report")
            self.add_log("DONE", f"已生成 PDF：{self._last_pdf}")
            self.toast.emit("PDF 报告已生成")
            self.refreshReports()
            if not self._closing:
                self.reportCompleted.emit(self._last_pdf)
        else:
            self._state = "任务失败"
            self._phase = "请查看技术明细"
            self.activity.interrupt("本次任务未能完成")
            self.activity.put("end", "failed", "任务未能正常完成",
                              "请查看失败原因后重试。", "debug")
            self.add_log("ERROR", f"任务未成功生成 PDF，退出码：{code}")
            self.toast.emit("任务未完成，详情见技术明细")
        self.changed.emit()
        if self._closing:
            self.closeReady.emit()

    def _signal_process(self, force=False):
        process = self.process
        if not process or process.poll() is not None:
            return
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=subprocess.CREATE_NO_WINDOW, timeout=10)
            else:
                os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
        except (OSError, subprocess.TimeoutExpired):
            if process.poll() is None:
                process.kill()

    @Slot()
    def stop(self):
        if not self._running or self._stopping:
            return
        self._stopping = True
        self._state = "正在停止"
        self.add_log("STOP", "正在停止采集及其浏览器子进程")
        self.changed.emit()
        threading.Thread(target=self._signal_process, daemon=True).start()
        token = self._run_id
        QTimer.singleShot(5000, lambda: self._signal_process(True) if self._running and self._run_id == token else None)

    @Slot()
    def requestExit(self):
        self._closing = True
        if self._running:
            self.stop()
        else:
            self.closeReady.emit()

    def shutdown(self):
        if getattr(self, '_updater', None):
            self._updater.shutdown()
        self._closed = True
        if self._probe_process and self._probe_process.poll() is None:
            self._probe_process.kill()
        self.timer.stop()
        self._signal_process(True)
        if self.process and self.process.poll() is None:
            self.process.wait(timeout=10)
        if self._reader:
            self._reader.join(timeout=2)
