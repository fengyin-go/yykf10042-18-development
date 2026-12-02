# 航标巡检调度中心

接收巡检任务请求，分配可过期的航道巡检租约并核对完成回执与设备状态上报。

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
| 航标登记 | `beacon` | 航标 | 航标编号、航标类型、安装位置 |
| 航段划分 | `waterway` | 航段 | 航段名称、起点坐标、终点坐标 |
| 巡检路线 | `route` | 巡检路线 | 路线名称、包含航段、巡检周期 |
| 巡检排期 | `schedule` | 巡检排期 | 计划日期、巡检路线、船员班组 |
| 船员档案 | `crew` | 船员 | 船员姓名、技术等级、证书编号 |
| 巡检报告 | `inspection` | 巡检报告 | 报告日期、巡检路线、巡检结果 |
| 维修记录 | `maintenance` | 维修记录 | 维修日期、维修内容、更换部件 |
| 故障上报 | `fault` | 故障上报 | 故障时间、故障现象、影响范围 |
| 备件管理 | `sparepart` | 备件 | 备件名称、规格型号、现有数量 |
| 气象记录 | `weather` | 气象记录 | 记录日期、风速风向、浪高等级 |
| 船舶轨迹 | `vessel` | 船舶轨迹 | 船舶名称、轨迹时间、途经航段 |
| 航行通告 | `notice` | 航行通告 | 通告编号、发布单位、发布时间 |
| 灯光检测 | `light` | 灯光检测 | 检测日期、光强读数、闪烁频率 |
| 电源状态 | `power` | 电源状态 | 航标编号、电池电压、太阳能板功率 |
| 信号测试 | `signal` | 信号测试 | 测试时间、信号频率、信号强度 |
| 浮标定位 | `position` | 浮标定位 | 浮标编号、当前经度、当前纬度 |
| 塔台巡检 | `tower` | 塔台巡检 | 塔台编号、结构评估、防腐状态 |
| 电池日志 | `battery` | 电池日志 | 电池编号、安装日期、预期寿命 |
| 太阳能板 | `panel` | 太阳能板 | 板体编号、额定功率、清洁日期 |
| 通信检查 | `commcheck` | 通信检查 | 检查时间、通信设备、信号质量 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 现场灯检表格导入 → 航标灯检验收入册 → 航标登记办理

灯光检测除逐条登记（`POST /api/light`）外，提供按航标在表格中批量导入现场灯检的入口：

- `POST /api/light/import`（别名 `/api/light/import-file`、`/api/light/batch-import`）
  兼容 JSON 行/包裹结构、原始 CSV/TSV 文本与 `multipart` 文件上传（字段名 `file`，
  依赖 `python-multipart`）。表头支持「航标编号、采样编号、光强读数、灯器型号/预审灯型、
  检测日期」等别名。
- 每行导入结果注明 **原读数** 与 **航标所用型号**（导入时航标档案型号快照），
  并写入 `light` 灯检待办与 `light_book`（航标灯检验收入册）台账。
- 幂等：以「航标编号 + 采样编号」（无采样号时用 航标+日期+读数）为采样幂等键，
  重复导入同一次采样只返回/保留一项有效验收，不新增灯检或收入册行。
- `GET /api/light/intake-book?batch_id=...&航标编号=...` 读取收入册；
  `POST /api/light/intake-book/process` 由航标登记按**当前可用航标资料**逐行核验型号：
  一致→合格（灯检行回写 `已确认/合格`），不符→返检（灯检行 `status=返检`、
  `检验结论=返检`），型号不明→待核（原文件读数仍保留可供复核）。
- `POST /api/beacon/{id}/model-correction` 提交航标档案型号更正（如 B9 的 A→B），
  航标行内 `型号更正记录` 留痕。
- `POST /api/recheck/orders` 发出返检委托（返检单，模块 `recheck`），关联航标与采样，
  记录 `原灯型/原读数` 与 `办理灯型`（以档案当前型号为准），并回链灯检行与收入册行；
  `GET /api/recheck/orders?航标编号=B9` 打开关联航标的返检单核对在办灯具。
- 型号闸门：对带航标关联的导入行执行 `确认检测`/`收录验收` 时，若行内保留的原灯型
  与航标档案当前型号不一致（A 行遇到档案更正为 B），动作被拒绝并提示按返检单办理，
  旧 A 行不能验收 B 型；L22 的原读数 80 与原型号 A 始终保留。

`scripts/run_s11_scenario.py` 是上述 S11 场景的可重复验收驱动
（B9/L22=80、B8/L23=60、重复传文件、A→B 更正与返检同送、结论回写与闸门核对，
42 项断言）。

