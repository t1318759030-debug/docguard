"""DocGuard core engine.

Pure local, standard-library only. No network access anywhere in this
package: documents are read from disk, rules are loaded from local JSON
files, and reports are rendered to stdout / a local file.
"""
from __future__ import annotations

import json
import re
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

SEVERITY_ORDER = {"low": 1, "medium": 2, "high": 3, "critical": 4}
SEVERITY_LABEL = {"low": "低", "medium": "中", "high": "高", "critical": "严重"}

RULES_DIR = Path(__file__).resolve().parent / "rules"
BUILTIN_PACKS = ("general", "industry-example")


class DocGuardError(Exception):
    """User-facing error (bad path, bad rule pack, unsupported file)."""


@dataclass
class Rule:
    id: str
    title: str
    severity: str
    category: str
    message: str
    suggestion: str
    pack: str = ""
    type: str = "regex"  # "regex" | "absence"
    pattern: str = ""  # regex type: hit when matched on a line
    trigger_pattern: str = ""  # absence type: doc mentions this ...
    required_pattern: str = ""  # absence type: ... but never mentions this
    exclude_pattern: str = ""  # line-level suppressor (e.g. "已停用" context)
    _re: re.Pattern | None = field(default=None, repr=False, compare=False)
    _exclude_re: re.Pattern | None = field(default=None, repr=False, compare=False)
    _trigger_re: re.Pattern | None = field(default=None, repr=False, compare=False)
    _required_re: re.Pattern | None = field(default=None, repr=False, compare=False)

    def compile(self) -> "Rule":
        if self.severity not in SEVERITY_ORDER:
            raise DocGuardError(f"规则 {self.id} 风险等级非法: {self.severity!r}")
        try:
            if self.type == "regex":
                if not self.pattern:
                    raise DocGuardError(f"规则 {self.id} 缺少 pattern")
                self._re = re.compile(self.pattern)
            elif self.type == "absence":
                if not self.trigger_pattern or not self.required_pattern:
                    raise DocGuardError(
                        f"规则 {self.id} absence 类型须同时给出 trigger_pattern 与 required_pattern"
                    )
                self._trigger_re = re.compile(self.trigger_pattern)
                self._required_re = re.compile(self.required_pattern)
            else:
                raise DocGuardError(f"规则 {self.id} 类型非法: {self.type!r}")
            if self.exclude_pattern:
                self._exclude_re = re.compile(self.exclude_pattern)
        except re.error as exc:
            raise DocGuardError(f"规则 {self.id} 正则无法编译: {exc}") from exc
        return self


@dataclass
class Finding:
    rule_id: str
    pack: str
    title: str
    severity: str
    category: str
    line: int  # 1-based
    column: int  # 1-based
    match: str
    snippet: str
    message: str
    suggestion: str


@dataclass
class Report:
    source: str
    packs: list[str]
    findings: list[Finding]

    @property
    def counts(self) -> dict[str, int]:
        counts = {name: 0 for name in SEVERITY_ORDER}
        for f in self.findings:
            counts[f.severity] += 1
        return counts

    @property
    def max_severity(self) -> str | None:
        if not self.findings:
            return None
        return max((f.severity for f in self.findings), key=SEVERITY_ORDER.__getitem__)

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "packs": self.packs,
            "total": len(self.findings),
            "counts": self.counts,
            "max_severity": self.max_severity,
            "findings": [asdict(f) for f in self.findings],
        }


# --------------------------------------------------------------------------
# Rule packs
# --------------------------------------------------------------------------

def load_pack_file(path: Path) -> tuple[str, list[Rule]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise DocGuardError(f"规则包不存在: {path}") from exc
    except json.JSONDecodeError as exc:
        raise DocGuardError(f"规则包 JSON 解析失败 {path}: {exc}") from exc
    pack_name = str(data.get("pack") or path.stem)
    rules: list[Rule] = []
    seen: set[str] = set()
    for raw in data.get("rules", []):
        try:
            rule = Rule(
                id=raw["id"],
                title=raw["title"],
                severity=raw["severity"],
                category=raw.get("category", "通用"),
                message=raw["message"],
                suggestion=raw["suggestion"],
                pack=pack_name,
                type=raw.get("type", "regex"),
                pattern=raw.get("pattern", ""),
                trigger_pattern=raw.get("trigger_pattern", ""),
                required_pattern=raw.get("required_pattern", ""),
                exclude_pattern=raw.get("exclude_pattern", ""),
            ).compile()
        except KeyError as exc:
            raise DocGuardError(f"规则包 {path} 有规则缺少必填字段 {exc}") from exc
        if rule.id in seen:
            raise DocGuardError(f"规则包 {pack_name} 内规则 id 重复: {rule.id}")
        seen.add(rule.id)
        rules.append(rule)
    if not rules:
        raise DocGuardError(f"规则包 {path} 没有任何规则")
    return pack_name, rules


def load_packs(names: list[str], rules_dir: Path | None = None) -> tuple[list[str], list[Rule]]:
    """Load builtin packs by name, or arbitrary JSON files by path."""
    base = rules_dir or RULES_DIR
    pack_names: list[str] = []
    all_rules: list[Rule] = []
    seen_ids: set[str] = set()
    for name in names:
        candidate = Path(name)
        path = candidate if candidate.suffix == ".json" else base / f"{name}.json"
        pack_name, rules = load_pack_file(path)
        for rule in rules:
            if rule.id in seen_ids:
                raise DocGuardError(f"跨规则包 id 重复: {rule.id}")
            seen_ids.add(rule.id)
        pack_names.append(pack_name)
        all_rules.extend(rules)
    return pack_names, all_rules


# --------------------------------------------------------------------------
# Document text extraction (txt / md / docx, stdlib only)
# --------------------------------------------------------------------------

def extract_text(path: Path) -> str:
    if not path.exists():
        raise DocGuardError(f"文件不存在: {path}")
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md", ".markdown", ".text", ""}:
        raw = path.read_bytes()
        for encoding in ("utf-8-sig", "gb18030"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        raise DocGuardError(f"无法解码文件（尝试 utf-8/gb18030）: {path}")
    if suffix == ".docx":
        return _extract_docx(path)
    raise DocGuardError(f"暂不支持的文件类型 {suffix}（支持 .txt/.md/.docx）: {path}")


def _extract_docx(path: Path) -> str:
    """docx is a zip of XML; pull paragraph text with zipfile + ElementTree."""
    try:
        with zipfile.ZipFile(path) as archive:
            xml_bytes = archive.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError) as exc:
        raise DocGuardError(f"不是有效的 docx 文件: {path}") from exc
    root = ET.fromstring(xml_bytes)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs: list[str] = []
    for para in root.iter(f"{{{ns['w']}}}p"):
        text = "".join(node.text or "" for node in para.iter(f"{{{ns['w']}}}t"))
        paragraphs.append(text)
    return "\n".join(paragraphs)


# --------------------------------------------------------------------------
# Checking
# --------------------------------------------------------------------------

def check_text(text: str, rules: list[Rule], source: str = "<text>",
               packs: list[str] | None = None) -> Report:
    lines = text.splitlines()
    findings: list[Finding] = []
    for rule in rules:
        if rule.type == "regex":
            findings.extend(_check_regex(rule, lines))
        else:
            finding = _check_absence(rule, text, lines)
            if finding is not None:
                findings.append(finding)
    findings.sort(key=lambda f: (-SEVERITY_ORDER[f.severity], f.line, f.column, f.rule_id))
    return Report(source=source, packs=packs or [], findings=findings)


def _check_regex(rule: Rule, lines: list[str]) -> list[Finding]:
    assert rule._re is not None
    out: list[Finding] = []
    for lineno, line in enumerate(lines, start=1):
        if rule._exclude_re is not None and rule._exclude_re.search(line):
            continue
        for match in rule._re.finditer(line):
            out.append(Finding(
                rule_id=rule.id, pack=rule.pack, title=rule.title,
                severity=rule.severity, category=rule.category,
                line=lineno, column=match.start() + 1,
                match=match.group(0), snippet=line.strip()[:200],
                message=rule.message, suggestion=rule.suggestion,
            ))
    return out


def _check_absence(rule: Rule, text: str, lines: list[str]) -> Finding | None:
    assert rule._trigger_re is not None and rule._required_re is not None
    trigger = rule._trigger_re.search(text)
    if trigger is None or rule._required_re.search(text):
        return None
    lineno = text.count("\n", 0, trigger.start()) + 1
    snippet = lines[lineno - 1].strip()[:200] if 0 < lineno <= len(lines) else ""
    return Finding(
        rule_id=rule.id, pack=rule.pack, title=rule.title,
        severity=rule.severity, category=rule.category,
        line=lineno, column=1, match=trigger.group(0), snippet=snippet,
        message=rule.message, suggestion=rule.suggestion,
    )


def check_file(path: Path, rules: list[Rule], packs: list[str] | None = None) -> Report:
    return check_text(extract_text(path), rules, source=str(path), packs=packs)


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def render_text(report: Report) -> str:
    counts = report.counts
    header = (
        f"DocGuard 质检报告：{report.source}\n"
        f"规则包：{', '.join(report.packs) or '-'}　"
        f"命中 {len(report.findings)} 条"
        f"（严重 {counts['critical']} / 高 {counts['high']} / "
        f"中 {counts['medium']} / 低 {counts['low']}）"
    )
    if not report.findings:
        return header + "\n✅ 未命中任何红线规则（仍建议人工通读一遍）。"
    blocks = [header, ""]
    for f in report.findings:
        blocks.append(
            f"[{SEVERITY_LABEL[f.severity]}] {f.rule_id} {f.title}"
            f"（{f.category}）第 {f.line} 行第 {f.column} 列\n"
            f"  命中：{f.match!r}\n"
            f"  原文：{f.snippet}\n"
            f"  问题：{f.message}\n"
            f"  建议：{f.suggestion}"
        )
    return "\n".join(blocks)


def render_markdown(report: Report) -> str:
    counts = report.counts
    lines = [
        f"# DocGuard 质检报告",
        "",
        f"- 文件：`{report.source}`",
        f"- 规则包：{', '.join(report.packs) or '-'}",
        f"- 命中：{len(report.findings)} 条"
        f"（严重 {counts['critical']} / 高 {counts['high']} / "
        f"中 {counts['medium']} / 低 {counts['low']}）",
        "",
    ]
    if not report.findings:
        lines.append("✅ 未命中任何红线规则（仍建议人工通读一遍）。")
        return "\n".join(lines)
    lines += ["| 等级 | 规则 | 位置 | 命中 | 问题 | 修改建议 |",
              "|---|---|---|---|---|---|"]
    for f in report.findings:
        def esc(s: str) -> str:
            return s.replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| {SEVERITY_LABEL[f.severity]} | {f.rule_id} {esc(f.title)} "
            f"| 第{f.line}行 | {esc(f.match)} | {esc(f.message)} | {esc(f.suggestion)} |"
        )
    return "\n".join(lines)


def render_json(report: Report) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


RENDERERS = {"text": render_text, "md": render_markdown, "json": render_json}
