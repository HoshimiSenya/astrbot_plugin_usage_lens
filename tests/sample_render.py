"""渲染 README 用的预览图与样例图片。

跑法（在 AstrbotProject 目录下）：
    python -m astrbot_plugin_usage_lens.tests.sample_render
"""

from pathlib import Path

from astrbot_plugin_usage_lens.insight import quota_facts, usage_facts
from astrbot_plugin_usage_lens.render_quotas import render_quotas
from astrbot_plugin_usage_lens.render_usage import render_usage
from astrbot_plugin_usage_lens.tests.fixtures import (
    FIXED_NOW,
    quota_accounts,
    usage_report,
)

OUT = Path(__file__).resolve().parent.parent / "docs"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    targets = (
        ("preview.png", render_usage(usage_facts(usage_report(1)))),
        ("preview-trend.png", render_usage(usage_facts(usage_report(7)), trend=True)),
        (
            "preview-quotas.png",
            render_quotas(quota_facts(quota_accounts(), now=FIXED_NOW)),
        ),
    )
    for name, png in targets:
        path = OUT / name
        path.write_bytes(png)
        print(f"{name}: {len(png):,} bytes")


if __name__ == "__main__":
    main()
