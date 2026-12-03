# 岩土工程勘察数据管理系统

岩土工程师、钻探技师和试验员共同管理勘察钻孔数据，记录岩土样品试验结果，核验地层分层后按勘察规范编制报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/depth.py     深度确认台账接口（签发/撤回/更正/回执）
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   ├── app/services/depth_parsing.py  深度米值共用解析（不缓存）
│   ├── app/services/depth_ledger.py   深度确认与数值更正台账
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 项目登记 | `project_register` | 勘察项目 | 项目编号、项目名称、工程地点 |
| 钻孔记录 | `borehole_record` | 钻孔档案 | 钻孔编号、所属项目、钻孔深度 |
| 地层划分 | `stratum_layer` | 地层记录 | 所属钻孔、层序编号、层底深度 |
| 土样采集 | `soil_sample` | 土样档案 | 样品编号、取样钻孔、取样深度 |
| 室内试验 | `lab_test` | 试验记录 | 试验编号、样品编号、试验项目 |
| 原位测试 | `in_situ_test` | 测试记录 | 测试编号、测试钻孔、测试类型 |
| 岩样鉴定 | `rock_sample` | 岩样档案 | 岩样编号、取样钻孔、岩石名称 |
| 水文观测 | `groundwater_obs` | 水文记录 | 钻孔编号、初见水位、稳定水位 |
| 钻探日志 | `drilling_log` | 钻探记录 | 钻孔编号、钻进回次、进尺深度 |
| 测绘布点 | `survey_point` | 测点档案 | 测点编号、所属项目、坐标X |
| 剖面图编绘 | `profile_section` | 剖面资料 | 剖面编号、所属项目、剖面起点 |
| 承载力分析 | `bearing_capacity` | 分析结果 | 分析对象、持力层深度、承载力特征值 |
| 物探测试 | `seismic_survey` | 物探数据 | 测线编号、测试方法、测线长度 |
| 参数统计 | `parameter_stat` | 统计成果 | 统计范围、参数名称、样本数量 |
| 勘察报告 | `survey_report` | 报告编制 | 报告编号、所属项目、报告章节 |
| 质量审查 | `quality_check` | 审查记录 | 审查对象、审查类型、审查标准 |
| 仪器标定 | `equipment_calib` | 标定记录 | 仪器名称、仪器编号、标定日期 |
| 数据归档 | `data_archive` | 归档档案 | 归档对象、归档类型、数据量 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 深度确认台账

- 深度米值解析统一收拢在 `app/services/depth_parsing.py`：钻探累计进尺、地层区间共用同一口径，
  不缓存解析结果，每次查询按实际读到的原记录现场解析。
- 深度确认（凭据）与数值更正的台账在 `app/services/depth_ledger.py`，
  持久化在保留模块名 `depth_confirmation` / `depth_correction` 下，不计入业务模块概览。
- 数值更正核准后只改现行值，不撤销已出具的旧确认；原记录原文不改写，可回查。
- 分层复核保存实际确认回执，重投只返回当时实际接收的原文和回次；
  剖面审核关联本次采用的深度凭据，批准前查清凭据的撤回结果，已批准的剖面不重放。
- 主管查实串孔可撤回已出具的确认（须说明原因）：撤回先在分层台账生效，
  尚待审批的剖面不得再采用该凭据，重新办理确认后可继续。

新增接口：

| 接口 | 说明 |
| --- | --- |
| `POST /api/depth/confirmations` | 签发深度确认（按签发时现行值快照各回次） |
| `GET /api/depth/confirmations/{id}` | 查询确认（含撤回结果） |
| `POST /api/depth/confirmations/{id}/withdraw` | 撤回确认（须说明原因） |
| `POST /api/depth/corrections` | 登记数值更正（待核准） |
| `GET /api/depth/corrections/{id}` | 查询更正 |
| `POST /api/depth/corrections/{id}/approve` | 核准更正 |
| `GET /api/drilling_log/{id}/footage` | 进尺详情（原记录+核准更正+现行值） |
| `GET /api/stratum_layer/{id}/review_receipt` | 分层复核回执（原接收是否已提交） |
| `POST /api/profile_section/{id}/receive_confirmation` | 剖面接件/更换凭据 |
| `GET /api/profile_section/{id}/approval_basis` | 回查剖面审核依据（当时深度） |

验收脚本：`cd backend && .venv/bin/python tests/test_depth_workflow.py`
