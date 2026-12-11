# 叶签 · 生鲜市场叶菜喷雾档口复查

从值班传感快照识别叶菜喷架异常，给检修人员留下可领取的档口复查，并记录对表后的湿度差。

连川生鲜市场西楼有三名设备值班员，负责 24 家叶菜摊的共用喷雾架。摊主用手机报湿度跳变，值班员再翻喷头压力截图。凌晨冲洗常淹没真实告警，不同档口压力难直接横向比较，交接班容易漏记是否换过探头。本服务把区间冲洗记录、各区的正常期样本、当班快照和复查结案连起来，输出供下一班使用的传感明细和结案记录。演示数据为合成数据。

| 模块 | 业务动作 |
|---|---|
| 档口分区与参考档案 | 登记档口组、目标喷架压力、正常期快照和已知冲洗时段。 |
| 当班巡检 | 开班、批量报送传感读数、锁定最晚 1000 条合格历史参考。启动检测后冻结当班读数。 |
| 无标签检测 | 按冲洗时段过滤训练和巡检样本。异步检测冻结样本，模型只打分；复查名额由确定性压降事件产生。 |
| 压力事件派单 | 断压（压力归零）必入选，其余名额按压降深度×时长给最严重的一处，一班至多两张复查单。 |
| 冲洗补登 | 评审期补登冲洗窗口，撤回未领取的复查并按回执幂等补发替补单；已领取单据归属不变。 |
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

输入特征是温度、相对湿度、以 Magnus 公式计算的露点差和实测压力除以所在区目标压力。每区取班开始前最近的 1000 个洗窗外参考中的可用样本，并按 30 秒时间桶各保留一条，避免某个正常期因采样更密（如每分钟 20 条对每分钟 1 条）而垄断参考集；至少 24 条且至少 8 组不同观测。冲洗时段按左闭右开解释。每班至少 3 条可检测快照，算法为 160 棵树、训练污染率 0.08 的 Isolation Forest，随机种子 71。模型对每条快照给出判别边际，已拟合的森林按冻结参考 ID 缓存（同区连续班次复用同一基线，分数与重新拟合逐位一致，最近 8 组 LRU 淘汰），但复查单不再由模型计数产生：`domain/pressure_events.py` 把连续零压识别为一个断压事件、把低于目标压力 90% 的连续段识别为压降事件，按深度（kPa）×时长（秒）排序；一班最多两张单，断压永远入选，余下名额给最严重的一处压降，正常读数不占名额。训练不足或当班样本不足时保持收集状态；进入筛查后固定历史样本 ID，并禁止把重叠区间事后追加为冲洗（补登走专门接口）。

评审期可通过 `POST /shifts/{id}/wash-backfills` 凭客户端回执键补登冲洗窗口：覆盖到的未领取复查转为 `withdrawn` 并记录冲洗时段，系统按当前无冲洗读数重新计算事件，把空出的名额补发给最严重且尚无单据的压降，旧单经 `superseded_by` 指向替补单；同一回执重试只返回首次结果，不重复建窗或派单。已领取或已办结的单据不受补登影响，领单人保持不变。撤单记录长期保留，按原单号仍能查到撤单原因与冲洗时段。

| 请求 | 用途 |
|---|---|
| `GET /zones`、`POST /zones` | 查阅或登记喷雾分区 |
| `GET/POST /zones/{id}/wash-windows` | 查阅或登记冲洗范围 |
| `GET/POST /zones/{id}/reference` | 查阅最新正常样本或报送参考快照 |
| `GET/POST /zones/{id}/shifts` | 查阅或新建当班巡检 |
| `GET/POST /shifts/{id}/readings` | 查阅或报送当班快照 |
| `POST /shifts/{id}/screen`、`GET /jobs/{id}` | 启动和查看异步筛查 |
| `POST /shifts/{id}/wash-backfills` | 评审期凭回执补登冲洗，撤回未领单并补发替补单 |
| `GET /shifts/{id}/followups` | 查看异常复查（`?include_withdrawn=false` 只看在场单） |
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
