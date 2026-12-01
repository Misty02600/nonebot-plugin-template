# PLAN-0001: 推出 Copier 模板升级

| 状态 | 最后更新 |
|---|---|
| 讨论中 | 2026-11-30 |

## 背景

本地已有模板提交历史、GitHub fetch `origin` 和 `v0.2.0` 标签。控制层覆盖真实 Copier 跨版本升级。Hosted Renovate 的版本发现、PR 权限与线上检查仍需在试点插件中验证。

## 当前设计与缺陷

- `justfile::new` 从当前仓库的 fetch `origin` 推导模板来源；没有远端时会在创建目标目录前停止。
- `justfile::bump` 只允许从 `main` 创建版本提交和 annotated tag，并原子推送当前提交与可达 tags。
- `template/.github/renovate.json` 为生成仓库提供 Renovate 配置，`.copier-answers.yml` 是 Copier manager 的
  版本入口。
- 试点验收需要保留真实 Renovate 更新 PR 及其 CI 记录。

## 技术路线

1. 核对远端模板 tag 与对应的 CI 结果。
2. 使用 `just new` 创建一个低风险插件，确认生成仓库只包含 `template/` 的渲染结果，并运行自己的 CI。
3. 在试点仓库启用 Hosted Renovate；发布第二个只含可识别模板变化的 tag，验证 Renovate 能创建普通
   Copier 更新 PR，插件 CI 能检查更新，冲突时可由 `just finish-template-update` 接管。
4. 对既有插件逐个建立可信 Copier 基线；不手工伪造 `_commit`，也不引入自研同步器、GitHub App 或 PAT。

## 完成标准与验证

| 验收项 | 覆盖条件或输入 | 预期结果 | 验证方式 |
|---|---|---|---|
| 初始公开基线 | 新仓库 `main` 与首个模板 tag | 根 CI 通过，tag 可被 Copier 默认版本选择发现 | GitHub checks；在空目录执行一次 `copier copy` |
| 新插件创建 | 从新仓库运行 `just new` | 创建独立仓库；生成结果不含 `docs/` 或控制面文件 | 检查生成文件与插件 CI |
| 自动升级 | 试点插件处于首个 tag，再发布第二个 tag | Renovate 创建包含 `_commit` 更新的普通 PR | Hosted Renovate 日志、PR diff 与 checks |
| 冲突恢复 | 试点插件修改一个模板也维护的区域 | 冲突不会直接进入默认分支；解决后收尾检查通过 | PR 演练并运行 `just finish-template-update` |
| 既有插件迁移 | 选择一个已有插件建立基线 | 业务改动保留，后续模板更新可形成可审查 PR | 对比迁移前后 diff，并演练一次更新 |

## 相关文档

- [ADR-0001: 使用 Copier 与托管 Renovate](../../adr/0001-use-copier-and-renovate.md)
- [ADR-0005: 生成插件独立拥有完整 CI](../../adr/0005-generated-plugins-own-ci.md)
- [ADR-0021: 分别维护 workflow 模板 seed 与 active 副本](../../adr/0021-maintain-workflow-seeds-and-active-copies-separately.md)
- [Architecture overview](../../architecture/overview.md)
- [模板创建与升级](../../architecture/flows/template-lifecycle.md)
