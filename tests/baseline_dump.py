"""在改动前抓取上游文本格式化器的输出，作为重构等价性的基线。

用法（在 AstrbotProject 目录下）：
    python -m astrbot_plugin_usage_lens.tests.baseline_dump > baseline.txt
"""

from astrbot_plugin_usage_lens.quotas import format_quotas
from astrbot_plugin_usage_lens.text import format_report
from astrbot_plugin_usage_lens.tests.fixtures import (
    FIXED_NOW,
    quota_accounts,
    usage_report,
)


def main() -> None:
    print("### usage-1")
    print(format_report(usage_report(1)))
    print("### usage-7-trend")
    print(format_report(usage_report(7), trend=True))
    print("### usage-empty")
    print(format_report(usage_report(1, empty=True)))
    print("### quotas-all")
    print(format_quotas(quota_accounts(), now=FIXED_NOW))
    print("### quotas-keyword")
    print(format_quotas(quota_accounts(), "codex", now=FIXED_NOW))
    print("### quotas-miss")
    print(format_quotas(quota_accounts(), "zzz", now=FIXED_NOW))
    print("### quotas-empty")
    print(format_quotas([], now=FIXED_NOW))


if __name__ == "__main__":
    main()
