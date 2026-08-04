# FH6 Tuner / FH6 调车工具

Forza Horizon 6 vehicle tuning generator — powered by the real in-game physics database.
Forza Horizon 6 车辆调校生成器 —— 基于真实车辆物理数据库。

**Version / 版本: 1.1.0**

---

## Features / 功能

**中文**
- 车辆数据库: 651 台车的真实参数（车重/马力/扭矩/红线/胎径/轴距/轮距/滑块范围）
- 引擎与部件: 引擎移植、凸轮轴/气门/涡轮/进排气/限流器等部件选择，自动联动扭矩曲线/红线/档位数
- 调校计算: 弹簧/阻尼/防倾杆/几何/刹车/差速器/胎压全项输出，齿比由扭矩曲线功率交叉法反推
- 实测校准: 跑一次直线反推功率极限，最高档断油时速精确匹配
- 车身类型: 游戏真实 49 个车身类型（car_buckets.json，来自游戏本地化数据），
  选择后自动估算轴距/轮距；载入车辆时使用数据库真实轴距/轮距
- 车体套件: 支持多车体车辆（如宽体套件），切换后自动更新胎宽/轮距选项
- 单位与游戏一致: 束角外正内负 / 弹簧 kgf/mm / 车高 cm / 差速器 0-100%

**English**
- Vehicle database: real parameters of 651 cars (mass/power/torque/redline/tire diameter/wheelbase/track/slider ranges)
- Engine & parts: engine swaps, camshaft/valves/turbo/intake/exhaust/restrictor selection, auto-linked torque curve/redline/gears
- Tuning calculation: springs/dampers/ARB/alignment/brakes/differential/tire pressure, gear spacing derived from torque-curve power crossover
- Field calibration: one drag run to derive power limit, exact rev-limit top-speed matching
- Units match the game: toe (out + / in -), springs kgf/mm, ride height cm, differential 0-100%

---

## Install & Usage / 安装与使用

```bash
# 1. Download the database (required, ~12.5 MB)
python download_db.py

# 2. Run (Python 3.8+, no third-party dependencies)
python fh6_tuner_gui.py             # GUI / 图形界面
python fh6_tuner.py --json car.json # CLI / 命令行
```

Workflow / 使用流程: Search car -> Load (auto-fill params/ranges/curves) ->
select engine & parts -> select part tiers (Street/Sport/Race) ->
enter upgraded power -> generate tune -> copy into the game.

---

## Notes / 注意事项

- 实测极速时请勿使用"安娜代驾"驾驶辅助——它有时会卡在某一速度，
  导致数据失真（When measuring top speed, avoid using the Anna driver
  assist — it may sometimes get stuck at a speed and distort the data）。

---

## Project Structure / 项目结构

```
fh6_tuner.py       CLI core (algorithm) / 命令行核心（算法）
fh6_tuner_gui.py   GUI (tkinter) / 图形界面
fh6_db.py          Database query module / 数据库查询模块
download_db.py     Database downloader / 数据库下载脚本
```

---

## Data & Algorithm Attribution / 数据与算法来源

**中文**
- 车辆物理数据库 `fh6_db.sqlite`: 从开源项目
  [ForzaHorizon6TuneMaster](https://github.com/saffd96/ForzaHorizon6TuneMaster)
  的公开存储下载，数据库内容版权归原游戏厂商所有
- 调校算法: 参考/移植自上述项目的计算逻辑（弹簧固有频率、功率交叉换挡、
  载荷转移差速器等），代码为本项目独立编写
- 部分参数经实车测试校准（胎温/断油/刹车等）

**English**
- The vehicle physics database `fh6_db.sqlite` is downloaded from the public storage
  of the open-source project
  [ForzaHorizon6TuneMaster](https://github.com/saffd96/ForzaHorizon6TuneMaster).
  The database content is copyrighted by the original game publisher.
- Tuning algorithms reference/port the calculation logic of that project
  (spring natural frequency, power-crossover shift, load-transfer differential, etc.);
  the code in this repository is independently written.
- Some parameters are calibrated through in-game testing (tire temperature, rev-limit, brakes).

---

## Disclaimer / 免责声明

**中文**
- 本工具为**非官方**第三方工具，与 Microsoft / Playground Games 无关
- 数据库与游戏数据仅用于个人学习研究，**请勿用于商业用途**
- 使用本工具产生的任何后果由使用者自行承担
- 如涉及版权问题请联系删除

**English**
- This is an **unofficial** third-party tool, not affiliated with
  Microsoft / Playground Games
- The database and game data are for personal study only;
  **do not use for commercial purposes**
- Use at your own risk
- Contact to remove if any copyright concerns arise

---

## License / 许可证

MIT — see [LICENSE](LICENSE).
