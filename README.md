# 咖啡情报日报 · Coffee Daily Brief

每天早上 **08:00（北京时间）** 自动更新的咖啡情报看板，一页汇总五件事：

1. **搜索量最高的咖啡豆** — 综合热度指数 0–100（搜索热度 + 维基百科浏览量）
2. **新出现的咖啡豆豆种** — 新品种发布、育种进展、品种试验
3. **咖啡豆期货价格** — ICE 阿拉比卡（KC）· 罗布斯塔（RM）· 市场信号
4. **咖啡技术论文** — 最新咖啡科学研究
5. **咖啡行业新闻** — Daily Coffee News / Fresh Cup / Perfect Daily Grind 等

## 文件清单

| 文件 | 作用 |
|---|---|
| `index.html` | 单文件看板。样式、脚本、当期快照全部内嵌，双击即可打开 |
| `data.json` | 结构化数据（每天由 `update.py` 重写；页面优先读它） |
| `update.py` | 抓取脚本。Python 3.9+，**仅标准库**，无需 API Key |
| `.github/workflows/daily.yml` | GitHub Actions：每天 08:00 抓取 → 提交数据 → 发布 GitHub Pages |
| `crontab.example` | NAS / 云服务器 crontab 示例 |
| `archive/` | 每日数据快照（脚本自动生成） |

## 先看一眼（本地）

```bash
cd coffee-daily
python3 -m http.server 8000       # 浏览器打开 http://localhost:8000/
# 或者直接双击 index.html（内嵌快照，离线也能看）
```

## 让它「连网」并每天 08:00 自动更新

> 本项目的页面是纯静态文件，**不需要服务器常开**；下面三种方式任选其一。

### 方案 A（推荐）：GitHub Actions + GitHub Pages —— 免费、常开、不用自己的电脑

1. 在 GitHub 新建仓库，例如 `coffee-daily`，把 `coffee-daily` 目录**里面的内容**（`index.html`、`data.json`、`update.py`、`README.md`、`crontab.example`，以及**隐藏的 `.github` 文件夹**）放到**仓库根目录**——不要多套一层 `coffee-daily/`，也不要漏掉 `.github`（漏掉它 = 定时任务不会存在）。
2. 仓库 **Settings → Pages → Build and deployment → Source** 选 **GitHub Actions**。
3. 仓库 **Settings → Actions → General → Workflow permissions** 选 **Read and write permissions**（工作流要回写 `data.json`）。
4. 在 **Actions** 页启用 `咖啡情报日报 · 每日更新` 工作流，可点 **Run workflow** 立刻跑一次。
5. 完成。站点地址：`https://<你的用户名>.github.io/coffee-daily/`

- 时间：workflow 里有两个 cron —— `30 23 * * *`（UTC 23:30 = **北京时间 07:30**）和 `0 0 * * *`（= **08:00**）。
  GitHub 定时任务常延迟 5–15 分钟，早的一次当缓冲；当天已更新过的话第二次会自动跳过（`data.json` 的 `snapshot_date == 今天`）。
- 工作流每次会：`python update.py` → 提交 `data.json` 与 `archive/` → 把 `index.html + data.json` 发布到 Pages。
- 换域名 / HTTPS：在 Pages 的 Custom domain 填自己的域名即可。

### 方案 B：家里 NAS（群晖 / 威联通）—— 符合“不拿 Mac 当服务器”的习惯

1. 把 `coffee-daily` 目录放到 NAS，如 `/volume1/web/coffee-daily`。
2. **群晖 DSM**：控制面板 → 任务计划 → 新增 → 用户定义的脚本 →
   时间「每天 08:00」→ 命令：`cd /volume1/web/coffee-daily && python3 update.py`
   **威联通 QTS**：控制台 → 任务计划 → 新增计划任务 → 执行命令，同上。
3. 用 NAS 的 Web Station / nginx 把站点根目录指向该目录 → 局域网 IP 访问；
   配合 DDNS + 反向代理即可在外网用域名访问。
4. 命令行等价写法见 `crontab.example`：`0 8 * * * cd ... && python3 update.py >> update.log 2>&1`

### 方案 C：云服务器（1 核小机器即可）

```bash
# 每天 08:00 执行（服务器为 UTC 时写 0 0 * * *）
0 8 * * * cd /var/www/coffee-daily && python3 update.py >> update.log 2>&1
```
nginx: `root /var/www/coffee-daily; index index.html;` —— 配好域名即可公网访问。

## 数据来源与更新逻辑

| 板块 | 数据源（均公开、免费） | 自动更新 |
|---|---|---|
| 期货 | Stooq 日线 CSV（`kc.f` / `rc.f`）；失败则 Yahoo Finance Chart（`KC=F` / `RC=F`） | ✅ `update.py` |
| 新闻 | Google News RSS（coffee industry / coffee prices / coffee research） | ✅ `update.py` |
| 论文 | Crossref Works API（近 90 天、标题含 coffee 的 journal-article） | ✅ `update.py` |
| 搜索热度 | Wikimedia Pageviews API（近 7 日词条浏览量，作为搜索热度代理） | ✅ `update.py` |
| 新豆种 | World Coffee Research、期刊新闻（人工整理） | ✏️ 手工维护 `data.json` |

- 脚本采用**尽力而为**策略：任何一个源失败只打印 `[WARN]`，**不会清空上一期数据**。
- 搜索热度是 0–100 的**相对指数**，不是绝对搜索量（算法见页面「热度速读」脚注）。
- 首期 `data.json` 是 2026-12-15 的**编辑快照**（来自公开来源整理）；接入 Actions 后由脚本按同一口径重算。

## 常用操作

```bash
python3 update.py --dry-run      # 试跑，只打印不写文件
python3 update.py --no-network   # 不联网，只刷新时间戳
python3 update.py                # 正式抓取并写 data.json + archive/日期.json
```

改样式：`index.html` 顶部 `:root { --accent: ...; --bg: ... }` 一组 CSS 变量即可换主题。
改内容：直接编辑 `data.json` 的 `search_heat / varieties / papers / news` 等字段后刷新页面。

## 排查：今天没有更新怎么办？

按顺序检查（30 秒）：

1. **先确认你打开的是哪个页面**。本地那份 `index.html` 里的快照是写死在文件里的，**不会自己变**；要看到自动更新必须访问部署后的网址（GitHub Pages / 自己的域名）。
2. 打开仓库的 **Actions** 页（`github.com/<用户名>/<仓库名>/actions`）：
   - **完全没有运行记录** → workflow 没被识别。确认仓库根目录有 `.github/workflows/daily.yml`（`.github` 是隐藏文件夹，网页上传容易漏）。最快的验证：Actions 页点 **Run workflow** 手动触发。
   - **有红色 ❌** → 点进最近一次，看红色步骤的报错：
     - `git push` 403 / permission denied → **Settings → Actions → General → Workflow permissions → 选 Read and write permissions → Save**
     - `Get Pages site failed` / `Not Found` → **Settings → Pages → Build and deployment → Source → 选 GitHub Actions**
     - `找不到 update.py` → 把 `coffee-daily` 里的内容（含 `.github`）拖到仓库**根目录**，别套子文件夹
   - **有绿色 ✅ 但页面没变** → 等 1–2 分钟（Pages 部署 + CDN 缓存）；`Ctrl+Shift+R` 强刷；看仓库里 `data.json` 的 `snapshot_date` 是否已是今天。
3. **定时任务被停用**：Actions 页有黄色横幅 “scheduled workflow disabled”→ 点 Enable workflow。仓库 60 天无任何活动 GitHub 会禁用 schedule（本流程每天有 commit，不会触发）。
4. **不是 GitHub 部署（NAS / 服务器 cron）**：看 `update.log`；确认时区 —— `0 8 * * *` 要求系统是北京时间，UTC 的机器要写 `0 0 * * *`；确认 crontab 用户对目录有写权限。

页面顶部现在有黄色「⚠ 数据已 N 天未更新」提示条：超过 30 小时没更新就自动出现，并附上次成功更新时间和指引（`index.html` 新加的 `#staleBanner`）。

## 说明

- 页面完全静态：无后端、无数据库、无第三方字体/图片外链，可直接拷给同事。
- 数据快照日期：2026-12-15（北京时间）；仅为公开信息汇总，**不构成投资建议**。
