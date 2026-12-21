"""DocGuard command line interface.

Usage:
    python -m docguard check 报价函.md
    python -m docguard check 报价函.docx --rules general,industry-example --format md -o report.md
    python -m docguard check - < draft.txt          # read from stdin
    python -m docguard list-rules

Exit codes: 0 = no finding at/above --fail-on (default: high),
            1 = findings at/above --fail-on, 2 = usage / IO / rule error.
Pure local: no network access, standard library only.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .engine import (
    BUILTIN_PACKS,
    RENDERERS,
    SEVERITY_LABEL,
    SEVERITY_ORDER,
    DocGuardError,
    check_file,
    check_text,
    load_packs,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="docguard",
        description="DocGuard 文档红线质检器：本地检查夸大承诺、证据缺失、"
                    "价格交期乱承诺与敏感信息。不联网、不上传文档。",
    )
    parser.add_argument("--version", action="version", version=f"docguard {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="质检一个文档（.txt/.md/.docx，- 表示 stdin）")
    check.add_argument("file", help="待检文件路径，或 - 从 stdin 读取")
    check.add_argument(
        "--rules", default="general,industry-example",
        help="规则包，逗号分隔：内置名（general/industry-example）或自定义 JSON 路径"
             "（默认 general,industry-example）",
    )
    check.add_argument("--rules-dir", default=None,
                       help="内置规则包所在目录（默认包内 rules/）")
    check.add_argument("--format", choices=sorted(RENDERERS), default="text",
                       help="报告格式（默认 text）")
    check.add_argument("-o", "--output", default=None, help="报告写入文件而非 stdout")
    check.add_argument(
        "--fail-on", choices=[*SEVERITY_ORDER, "never"], default="high",
        help="命中达到该等级时退出码为 1，可用于 CI 闸门（默认 high；never 表示永不失败）",
    )

    listing = sub.add_parser("list-rules", help="列出规则包中的全部规则")
    listing.add_argument("--rules", default="general,industry-example",
                         help="规则包，逗号分隔（默认 general,industry-example）")
    listing.add_argument("--rules-dir", default=None, help="内置规则包所在目录")
    return parser


def _load(args: argparse.Namespace):
    names = [n.strip() for n in args.rules.split(",") if n.strip()]
    if not names:
        raise DocGuardError("--rules 不能为空")
    return load_packs(names, Path(args.rules_dir) if args.rules_dir else None)


def cmd_check(args: argparse.Namespace) -> int:
    pack_names, rules = _load(args)
    if args.file == "-":
        report = check_text(sys.stdin.read(), rules, source="<stdin>", packs=pack_names)
    else:
        report = check_file(Path(args.file), rules, packs=pack_names)
    rendered = RENDERERS[args.format](report)
    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
        print(f"报告已写入 {args.output}（命中 {len(report.findings)} 条）")
    else:
        print(rendered)
        sys.stdout.flush()  # 让 BrokenPipe 在 main 内被捕获，而非退出 flush 时
    if args.fail_on == "never" or report.max_severity is None:
        return 0
    return 1 if SEVERITY_ORDER[report.max_severity] >= SEVERITY_ORDER[args.fail_on] else 0


def cmd_list_rules(args: argparse.Namespace) -> int:
    pack_names, rules = _load(args)
    print(f"规则包：{', '.join(pack_names)}（共 {len(rules)} 条）")
    for rule in rules:
        print(f"  [{SEVERITY_LABEL[rule.severity]}] {rule.id:<10} "
              f"{rule.category:<8} {rule.title}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "check":
            return cmd_check(args)
        if args.command == "list-rules":
            return cmd_list_rules(args)
    except DocGuardError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        # 下游管道（如 `| head`）提前关闭：把 stdout 重定向到 devnull，
        # 避免解释器退出 flush 时再抛 BrokenPipe，静默以 1 退出。
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
