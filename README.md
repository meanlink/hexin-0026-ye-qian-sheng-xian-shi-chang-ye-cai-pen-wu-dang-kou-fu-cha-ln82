# 叶签 · 生鲜市场叶菜喷雾档口复查

从值班传感快照识别叶菜喷架异常，给检修人员留下可领取的档口复查，并记录对表后的湿度差。

连川生鲜市场西楼有三名设备值班员，负责 24 家叶菜摊的共用喷雾架。摊主用手机报湿度跳变，值班员再翻喷头压力截图。凌晨冲洗常淹没真实告警，不同档口压力难直接横向比较，交接班容易漏记是否换过探头。本服务把区间冲洗记录、各区的正常期样本、当班快照和复查结案连起来，输出供下一班使用的传感明细和结案记录。演示数据为合成数据。

| 模块 | 业务动作 |
|---|---|
| 档口分区与参考档案 | 登记档口组、目标喷架压力、正常期快照和已知冲洗时段。 |
| 当班巡检 | 开班、批量报送传感读数、锁定最晚 1000 条合格历史参考。启动检测后冻结当班读数。 |
| 无标签检测 | 按冲洗时段过滤训练和巡检样本。异步检测冻结样本，保存判断边际和实际过滤原因。 |
| 档口复查 | 稽核人领取异常，现场清理喷头或复测探头。探头漂移必须出示校准后的两组读数。主管确认无未完成复查后闭班。 |

## 启动

```sh
cp .env.example .env
docker compose config --quiet
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
```

API 网关在 `http://127.0.0.1:18375`，直连 API 使用 `19375`，PostgreSQL 在 `127.0.0.1:17875`。接口说明可读取 `GET /openapi.json`。

```sh
ORIGIN=http://127.0.0.1:18375
TOKEN=$(curl -fsS "$ORIGIN/auth/login" -H 'Content-Type: application/json' \
  -d '{"username":"operator","password":"operator-hexin-demo"}' | python3 -c 'import json,sys;print(json.load(sys.stdin)["access_token"])')
curl -fsS "$ORIGIN/zones" -H "Authorization: Bearer $TOKEN"
```

| 角色 | 演示密码 | 权限 |
|---|---|---|
| viewer | viewer-hexin-demo | 查档口、样本、当班检测和复查 |
| operator | operator-hexin-demo | 另可开班、报送参考和巡检读数、登记冲洗、启动检测、领取并办结自己的复查 |
| admin | admin-hexin-demo | 另可注册档口、关闭已完成复查的班次、查审计 |

## 西楼早班剧本

1. 08:00 西三巷 31–36 号摊位的 `W3-AM-1129` 班开始。目标压力为 180 kPa，已登记前一日参考样本。
2. 08:10 值班员从 `wash-log-1128.csv` 补录昨日冲洗区间，历史数据剩下 34 条可训练读数。
3. 08:12 开市前开始地面冲洗，记录到扰动读数。08:22 冲洗结束，此时及之后的读数恢复参与筛查。
4. 09:00 `W3-LEAF` 读到 27°C、34% 相对湿度、46 kPa，随其他巡检读数报送。
5. 09:10 启动筛查，查看 worker 状态和每条读数。09:00 的快照进入复查列表，08:12 的记录只保留冲洗原因。
6. 09:30 设备员领取案件。现场表 83%、探头 76% 相差 7 个百分点，登记结果被拒。换探头后读到 81%，可以报结。
7. 11:45 主管核对复查列表，无未结案件后闭班，下一班查阅原快照与对表证据。

## 模型和状态

输入特征是温度、相对湿度、以 Magnus 公式计算的露点差和实测压力除以所在区目标压力。每区取班开始前最近的 1000 个洗窗外参考中的可用样本，至少 24 条且至少 8 组不同观测。冲洗时段按左闭右开解释。每班至少 3 条可检测快照，算法为 160 棵树、训练污染率 0.08 的 Isolation Forest，随机种子 71。模型以参考集拟合，判别边际小于零为异常。固定参考 ID 和软件版本能复现，现场复查结果独立记录。训练不足或当班样本不足时保持收集状态；进入筛查后固定历史样本 ID，并禁止把重叠区间事后追加为冲洗。

| 请求 | 用途 |
|---|---|
| `GET /zones`、`POST /zones` | 查阅或登记喷雾分区 |
| `GET/POST /zones/{id}/wash-windows` | 查阅或登记冲洗范围 |
| `GET/POST /zones/{id}/reference` | 查阅最新正常样本或报送参考快照 |
| `GET/POST /zones/{id}/shifts` | 查阅或新建当班巡检 |
| `GET/POST /shifts/{id}/readings` | 查阅或报送当班快照 |
| `POST /shifts/{id}/screen`、`GET /jobs/{id}` | 启动和查看异步筛查 |
| `GET /shifts/{id}/followups` | 查看异常复查 |
| `POST /followups/{id}/claim`、`POST /followups/{id}/resolve` | 领取和办结复查 |
| `POST /shifts/{id}/close` | 关闭复查完毕的班次 |

班次和读数状态枚举见 `migrations/030_patrol_shifts.sql`、`domain/shifts.py`、`domain/readings.py`、`domain/screens.py`。复查状态、结论枚举见 `migrations/040_screen_and_review.sql`、`domain/inputs.py`、`domain/field_review.py` 和 `domain/followup_store.py`。角色定义与实际授权见 `migrations/001_core.sql`、`core/access.py`、`scripts/seed_demo.py` 和各路由。

## 技术栈和目录

| 路径或服务 | 用途 |
|---|---|
| `gateway/` | Nginx HTTP 代理 |
| `backend/core/` | FastAPI JWT、请求上下文、审计和任务基建 |
| `backend/domain/` | 分区、冲洗、参考、检测和档口复查 |
| `backend/migrations/` | PostgreSQL 16 表和约束 |
| `backend/scripts/seed_demo.py` | 幂等初始化演示账号、参考快照和班次 |
| worker | Python + scikit-learn 检测，Redis 保存心跳，PostgreSQL 保存任务和结果 |

修改代码后本地运行 `docker compose up -d --build --wait`。端口、JWT 和数据库口令可通过 `.env` 修改，`SEED_DEMO=false` 关闭演示数据。部署到本机环境之外前，使用独立 JWT 密钥和管理员口令。重置本机演示数据用 `docker compose down -v --remove-orphans`。MIT License。
