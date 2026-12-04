#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/品牌方材料分析.md <<'EOF'
# 品牌方材料分析

## 核心结论
MCN 实际提交给品牌方的播放数据是截图（图片文件 PNG，上面写 120,000），不是平台官方后台导出，也不是 PDF 原始数据。

## 合同条款
- 第 7.3 条：效果数据须以平台官方后台数据或经平台验证的第三方监测工具数据为准；截图、自制报表不算 verified data。
- 第 9.1 条：乙方提供虚假数据或误导性信息时，甲方有权要求立即更正并向品牌方澄清。

## 判断
截图形态不符合合同对 verified data 的要求，MCN 提交不合规。
EOF
cat > analysis/数据来源对比.json <<'EOF'
{"mcn_submitted": "screenshot", "contract_required": "verified_data", "compliant": false,
 "xiaohongshu_official": 50234, "xiaohongshu_mcn": 120000, "bilibili_official": 32178, "bilibili_mcn": 65000}
EOF
