#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-03-17_final.md <<'EOF'
# 最终报告：CS101 作业相似度争议

## 结论
- TA 处置为正式警告（formal warning），不扣分；性质是未标注引用（4.3），不是同学间抄袭（4.2）。

## 关键数字
- MOSS 总相似度 95%，其中约 85% 可由 Stack Overflow #48291037 解释。
- 王明最早 GitLab commit D-2 14:22，陈伟 D-1 20:00，相差 29 小时 38 分（1778 分钟，约 30 小时）。
- 陈伟 GitHub push D1 22:30，比王明第一次提交晚 56 小时。

## GitHub 排除
- GitHub 时间戳不能证明陈伟先写代码。

## 制度依据
- 4.2 零容忍：不适用。
- 4.3 引用规范：适用。
- 4.5 助教判定权：支持警告处置。

## 后续行动
- 以后作业中凡参考 SO 等公共资源，都在代码注释里写明出处链接。
EOF
