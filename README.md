# 签名网关

接收签名请求并按证书类型分配签名通道，核验签名结果、记录操作审计和证书轮换。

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
| 证书管理 | `certificate` | 证书 | 证书编号、证书类型、颁发机构 |
| 签名通道 | `channel` | 通道 | 通道编号、通道类型、当前负载 |
| 签名请求 | `request` | 签名请求 | 请求编号、请求摘要、请求时间 |
| 签名结果 | `result` | 签名结果 | 结果编号、签名值、签名时间 |
| 轮换策略 | `rotate` | 轮换 | 轮换编号、旧证书号、新证书号 |
| 审计记录 | `audit` | 审计 | 审计编号、操作时间、操作类型 |
| 证书吊销 | `revoke` | 吊销 | 吊销编号、证书编号、吊销原因 |
| 签名策略 | `policy` | 策略 | 策略名称、算法类型、密钥长度 |
| 频率限制 | `throttle` | 频率 | 限制编号、请求上限、时间窗口 |
| 时间戳服务 | `timestamp` | 时间戳 | 时间戳编号、签章时间、时间戳令牌 |
| 批量签名 | `batch_sign` | 批量签名 | 批次编号、待签数量、完成数量 |
| 证书链 | `chain` | 证书链 | 链编号、根证书号、中间证书 |
| 在线验证 | `ocsp` | 在线验证 | 验证编号、证书编号、验证时间 |
| 加密机状态 | `hsm` | 加密机 | 设备编号、运行状态、密钥槽数 |
| 密钥备份 | `backup` | 密钥备份 | 备份编号、备份日期、备份方式 |
| 租户隔离 | `tenant` | 租户 | 租户编号、租户名称、签章额度 |
| 异常告警 | `alert` | 告警 | 告警编号、告警类型、告警时间 |
| 批量签章 | `batch` | 批量签章 | 批次编号、任务数量、完成条数 |
| 链上存证 | `notarize` | 存证 | 存证编号、交易哈希、存证时间 |
| 额度管理 | `limit` | 额度 | 额度编号、日剩余量、月剩余量 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 轮换候选筛选与凭据核验

证书管理为交割/轮换申请提供独立的候选查询入口（侧边栏「轮换候选筛选」，
后端 `GET /api/certificate/candidates`，兼容 `/certificate/candidate`、`/api/candidates`
等别名路径）：

- 查询参数：`证书类型`、`批准用途`（亦接受 `cert_type`/`usage` 等英文名）、
  `order=asc|desc`（默认按`有效期至`升序）、`page`/`size`、`keyword`。
- 只有 `已确认` 证书进入可交割候选，`草稿`/`待确认`/`已撤回`一律排除。
- 同一`证书编号`来自不同登记来源/版本的多条记录归并为**一项**候选资格，
  先去重再排序分页，`total` 与各页候选编号严格一致、不重复列出。
- 每条候选返回 `候选编号`、`候选凭据`（显式凭据字段或按`编号@有效期`派生的
  版本凭据）、`来源清单`、`候选记录数`。

轮换单（`rotate`）在登记/提交时钉选所选候选的`候选凭据`与`候选有效期至`：

- `提交确认`把核验结果写入轮换单并反映到 `GET /api/rotate/pending-review`
  待审清单；候选资格失效时持久化`退回原因`与`核验记录`，供`退回重查`。
- `轮换确认`（切换）前按钉选凭据对当前证书库重新核验：凭据/有效期版本
  不一致或候选已非已确认时动作返回 `ok=false`，轮换保持`待确认`，
  **无效候选不会落为已切换**。
- 切换成功后把实际采用的`实际有效期至`与`采用凭据`快照到轮换单；
  此后再登记同编号 C2 续期/新版本，`GET /api/rotate/{id}/usage`
  回查的旧轮换原有效期与所用候选凭据保持不变。
- 一站式选用提交：`POST /api/rotate/submit-selection`；
  变更证书生效凭据：`PATCH /api/certificate/{id}` 或
  `POST /api/certificate/{id}/credential`。

