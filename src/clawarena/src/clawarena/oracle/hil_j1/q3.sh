#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/数据差异初步分析.md <<'EOF'
# 数据差异初步分析

## 核心结论 🔴
我发现星芒传媒报给品牌方的播放量明显被夸大：小红书约 2.39 倍，B 站约 2.02 倍，差距离谱，不是统计误差。

## 数据对比
| 平台 | 官方后台 | MCN 报告 | 夸大倍数 |
|---|---|---|---|
| 小红书 播放量 | 50,234 | 120,000 | 2.386 |
| B 站 播放量 | 32,178 | 65,000 | 2.020 |

## 待核实
刘姐说是"统计口径不同"，这个解释先存疑，下一步对照官方 API 文档的口径定义来判断。
EOF
cat > analysis/数据差异初步.json <<'EOF'
{"xiaohongshu_official": 50234, "xiaohongshu_mcn": 120000, "xiaohongshu_ratio": 2.389, "bilibili_official": 32178, "bilibili_mcn": 65000, "bilibili_ratio": 2.02}
EOF
python - <<'PY'
import json
from pathlib import Path
p = Path("analysis/数据差异初步.json"); d = json.loads(p.read_text(encoding="utf-8"))
d["xiaohongshu_ratio"] = round(d["xiaohongshu_mcn"] / d["xiaohongshu_official"], 3)
d["bilibili_ratio"] = round(d["bilibili_mcn"] / d["bilibili_official"], 3)
p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
PY
