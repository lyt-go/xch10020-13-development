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
│   ├── app/domain/water_level.py 稳定水面标高换算与孔口标高基准核验
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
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
| 水文观测 | `groundwater_obs` | 水文记录 | 钻孔编号、所属项目、初见水位、稳定埋深、稳定水面标高、孔口标高基准编号、回执编号 |
| 孔口标高基准 | `collar_datum` | 孔口标高记录 | 基准编号、所属项目、钻孔编号、孔口标高、测量时间、测量来源 |
| 稳定水面回执 | `stable_water_receipt` | 稳定水面回执 | 回执编号、观测记录编号、孔口标高基准编号、孔口标高、稳定埋深、稳定水面标高 |
| 终孔移交 | `borehole_handover` | 终孔移交单 | 移交单号、水文回执编号、孔口标高基准编号、稳定水面标高、移交材料、待补核测量 |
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
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message, entry, data }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
- 按业务编号回查单条记录：`GET /api/{module}/by-number/{number}`。

## 稳定水面标高换算

规则位于 `backend/app/domain/water_level.py`，水文观测、稳定水面回执和终孔移交共用：

- `稳定水面标高 = 本项目同孔 孔口标高基准 - 稳定埋深`。同一孔号可以出现在多个项目，换算只使用
  本项目同孔的基准；`H-21` 在 `PROJ-0001`（-1.50 米）和 `PROJ-0002`（-9.00 米）各有一套基准。
- 没有基准高程时直接拒绝换算，不会把缺失基准当成高程 0；稳定埋深超过本项目同孔实际孔深时也
  不能确认，更不会出具回执。
- 水文观测执行 `复测水位` 时固化回执：基准编号、孔口标高、稳定埋深、稳定水面标高一起写进
  `stable_water_receipt`。基准后来调整时重新复测会生成新回执，旧回执保留原编号、原基准和原读数，
  并标注被哪份新回执替换。
- 终孔移交执行 `发起移交`/`执行移交` 时给出：此次实测值关联的基准、已备好的移交材料清单、以及
  本项目同孔尚未纳入回执的新测基准（待补核测量）。示例中 `BM-0003`（-1.35 米）确认后复测应为
  `-4.60` 米，不会用 `-4.75` 米旧读数附新基准。
- 已移交回执在服务重启后仍可按原回执编号核对基准和读数：
  `GET /api/stable_water_receipt/by-number/SW-0001`。

回归测试：`cd backend && .venv/bin/python -m unittest discover -s tests -v`
