# CONTRIBUTING

感谢关注 GeoLab。项目当前处于基础设施阶段，欢迎提交问题与改进。

## 贡献流程

1. 先开 Issue 描述问题或方案，与维护者确认方向后再动手。
2. Fork 仓库，从 `master` 拉出功能分支（`feature/xxx`、`fix/xxx`）。
3. 提交 PR，描述变更内容与动机，关联对应 Issue。
4. 维护者评审通过后合并；重大功能需附测试。

## 测试要求

- 新代码必须有对应测试，放在 `tests/` 下。
- 提交前确保 `python -m pytest tests -v` 全部通过。
- 涉及依赖变更时，更新锁定文件（`requirements-phase3b-lock.txt`）并
  同步 `THIRD_PARTY_NOTICES.md`。

## 数据红线（必须遵守）

- **禁止**提交真实钻孔数据、地质资料、公司内部数据、矿体模型或任何真实坐标数据。
- **禁止**提交任何密钥、令牌、密码、`.env` 及个人本机配置（`.vscode/` 等已被忽略）。
- **禁止**提交大型二进制产物（`.blend` 工程、网格、渲染图）；测试数据仅允许
  使用代码内生成的合成 Demo Geometry，并明确标注用途。
- 误提交敏感内容：立即通知维护者，不要尝试在 PR 中单独“修复”。

## 代码风格

- Python 3.12，PEP 8；文档字符串与注释可用中文，代码标识符用英文。
- 业务模块一律放入 `src/` 下的顶层平级模块，不得重建旧嵌套结构
  （见 `docs/architecture/architecture_decisions.md`）。
