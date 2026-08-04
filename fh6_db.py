# -*- coding: utf-8 -*-
"""
fh6_db.py — FH6 车辆物理数据库查询模块 (fh6_db.sqlite)

数据库来源: ForzaHorizon6TuneMaster 项目远程数据库 (Supabase, 12.5MB, 60 表)
包含: 651 台车的真实参数 + 全部改装等级的滑块范围。

用法:
    db = Fh6DB("fh6_db.sqlite")           # 数据库文件路径 (任意位置)
    cars = db.search("M4")                 # 按车名搜索
    car = db.load_car(4199)                # 车辆参数 (自动换算单位)
    ranges = db.load_ranges(4199)          # 原厂滑块范围
    levels = db.list_upgrade_levels(4199)  # 悬挂改装等级列表
"""
import os
import sqlite3

DRIVE_NAMES = {1: "FWD", 2: "RWD", 3: "AWD"}
ENGINE_POS = {1: "Front", 2: "Mid", 3: "Rear"}
ASPIRATION = {1: "Natural", 2: "SingleTurbo", 3: "TwinTurbo", 5: "Supercharged", 6: "Electric", 8: "Centrifugal"}
GAME_REDLINE_SCALE = 1.108   # 游戏断油转速 = 数据红线 × 1.108 (引擎行为, 源码验证)
RAD_TO_RPM = 60.0 / (2 * 3.141592653589793)
DECI_KW_TO_HP = 0.1341       # SimPeakPower 单位: 0.1kW -> HP
SPRING_DISPLAY_SCALE = 1.6667  # 默认弹簧显示系数 (DB N/mm → 游戏值), 每车实测不同

# 弹簧显示系数: 用户实测 (游戏弹簧显示 = DB N/mm × 系数)
# 实测: E63 1.667 / Giulia 1.51 / Corvette C8 1.41 / Golf R 1.28
SPRING_SCALE_KNOWN = {
    3250: 1.667,   # MER_E63SAMG_18
    2542: 1.51,    # ALF_Giulia_16
    3369: 1.41,    # CHE_Corvette_20
    3413: 1.28,    # VW_GolfR_19
}

def spring_display_scale(car_id=None, mass_kg=None):
    """弹簧显示系数: 已知车用实测值, 其他用车重拟合 (实测点: 1450kg→1.28, 2048kg→1.667)"""
    if car_id and car_id in SPRING_SCALE_KNOWN:
        return SPRING_SCALE_KNOWN[car_id]
    if mass_kg:
        # 线性拟合实测点 (1450→1.28, 2048→1.667): 系数 = 0.342 + 0.000647×mass
        return round(0.342 + 0.000647 * mass_kg, 3)
    return SPRING_DISPLAY_SCALE

# ── 改装等级 → 游戏内名称 (源码 PartDisplayNameResolver.cs 验证) ──────────
# 悬挂/防倾杆/刹车/尾翼: Level 1=街道 2=运动 3=竞技; 悬挂另有 4=拉力 5=漂移
PART_LEVEL_NAMES = {
    "spring": {0: "原厂悬挂", 1: "街车版悬挂", 2: "跑车版悬挂", 3: "赛车版悬挂", 4: "拉力悬挂", 5: "漂移悬挂"},
    "arb_f":  {0: "原厂前防倾杆", 1: "街车版前防倾杆", 2: "跑车版前防倾杆", 3: "赛车版前防倾杆"},
    "arb_r":  {0: "原厂后防倾杆", 1: "街车版后防倾杆", 2: "跑车版后防倾杆", 3: "赛车版后防倾杆"},
    "wing":   {0: "原厂尾翼", 1: "街车版尾翼", 2: "跑车版尾翼", 3: "赛车版尾翼"},
    "brake":  {0: "原厂刹车", 1: "街车版刹车", 2: "跑车版刹车", 3: "赛车版刹车"},
    "diff":   {0: "原厂差速器", 1: "街车版差速器", 2: "跑车版差速器", 3: "赛车版差速器",
               5: "拉力差速器", 6: "漂移差速器", 7: "越野差速器"},
}
# 轮胎: 不看 Level, 按 TireModelName 映射 (源码 TireCompoundNameIds 验证)
TIRE_MODEL_NAMES = {
    "Stock": "原厂轮胎", "Street": "街道轮胎", "Sport": "运动轮胎",
    "Semi_Slick": "半热熔", "Semi_Slick_Horizon": "地平线半热熔", "Semi_Slick_ToyoProxes": "半热熔",
    "Semi_Slick_YellowWall": "复古半热熔", "Slick": "全热熔", "Slick_Drag": "直线轮胎",
    "Slick_F1": "全热熔", "Slick_Dunlop": "全热熔", "Slick_Goodyear": "全热熔", "Slick_Michelin": "全热熔",
    "Rally": "拉力轮胎", "Offroad": "越野轮胎", "Snow": "雪地轮胎",
    "Vintage": "复古轮胎", "Vintage_Race": "复古竞速胎", "Vintage_WhiteWall": "复古白边胎",
    "Drag": "直线轮胎", "Drift": "漂移轮胎", "Offroad_Performance": "越野性能胎",
    "All_Terrain": "全地形胎", "Off_Road_Mud": "越野泥地胎", "MonsterTruck": "怪兽卡车胎",
}


class Fh6DB:
    def __init__(self, db_path):
        if not os.path.isfile(db_path):
            raise FileNotFoundError(f"数据库不存在: {db_path}")
        self.conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row
        # 车名映射 (游戏显示名, 与数据库同目录 car_names.json)
        self.car_names = {}
        names_path = os.path.join(os.path.dirname(os.path.abspath(db_path)), "car_names.json")
        if os.path.isfile(names_path):
            try:
                import json as _json
                self.car_names = _json.load(open(names_path, encoding="utf-8"))
            except Exception:
                pass

    def close(self):
        self.conn.close()

    # ── 车辆搜索 ──────────────────────────────────────────────
    def search(self, keyword, limit=50):
        """按空格分词搜索: 每个词都需匹配 (如 'eclipse gsx' → Eclipse + GSX)"""
        terms = [t for t in keyword.strip().split() if t]
        if not terms:
            return []
        rows = self.conn.execute("SELECT Id, MediaName, MakeName FROM Data_Car").fetchall()
        out = []
        for r in rows:
            mname = r["MediaName"]
            gname = self.car_names.get(mname, mname)
            hay = f"{mname} {gname} {r['MakeName']}".lower()
            if all(t.lower() in hay for t in terms):
                out.append((r["Id"], mname, gname))
            if len(out) >= limit:
                break
        return out

    # ── 车辆参数 (单位已换算) ─────────────────────────────────
    def load_car(self, car_id):
        r = self.conn.execute("SELECT * FROM Data_Car WHERE Id=?", (car_id,)).fetchone()
        if r is None:
            return None
        return {
            "name": r["MediaName"],
            "mass_kg": round(r["CurbWeight"] * 100.0, 1),            # ×100 -> kg
            "weight_dist_front": round(r["WeightDistribution"] * 100.0, 1),  # 0.51 -> 51%
            "power_hp": round(r["SimPeakPower"] * DECI_KW_TO_HP, 1), # 0.1kW -> HP
            "power_kw": round(r["SimPeakPower"] * 0.1, 1),           # 0.1kW -> kW
            "torque_nm": round(r["SimPeakTorque"] * 100.0, 1),       # centi-Nm -> Nm
            "redline_rpm": round(r["SimRedlineAngVel"] * RAD_TO_RPM * GAME_REDLINE_SCALE),  # 游戏断油转速
            "data_redline": round(r["SimRedlineAngVel"] * RAD_TO_RPM),
            "gears": r["NumGears"],
            "drive": DRIVE_NAMES.get(r["DriveTypeID"], "AWD"),
            "engine_pos": ENGINE_POS.get(r["EnginePlacementID"], "Front"),
            "aspiration": ASPIRATION.get(r["AspirationTypeId"], "Natural"),
            "tire_width_f": r["FrontTireWidthMM"],
            "tire_width_r": r["RearTireWidthMM"],
            "rim_diameter_f": r["FrontWheelDiameterIN"],
            "rim_diameter_r": r["RearWheelDiameterIN"],
            # 实际轮胎直径 (轮辋 + 2×胎宽×扁平比), 齿比计算的正确依据
            "tire_diameter_f": round((r["FrontWheelDiameterIN"]*25.4 + 2*r["FrontTireWidthMM"]*r["FrontTireAspect"]/100.0)/25.4, 1),
            "tire_diameter_r": round((r["RearWheelDiameterIN"]*25.4 + 2*r["RearTireWidthMM"]*r["RearTireAspect"]/100.0)/25.4, 1),
            "top_speed_kmh": round(r["TopSpeed-mph"] * 1.60934),     # 官方标称极速
            "aero_clamp_f": r["FrontDownforceClampKG"] or 0,
            "aero_clamp_r": r["RearDownforceClampKG"] or 0,
            "game_drag_scale": r["GameDragScale"] or 1.0,
            "game_df_scale": r["GameDownforceScale"] or 1.0,
            "body_drag": r["BodyAeroLongitudinalDrag"] or 0,
            "traction_road": r["Traction_Road"] or 0.7,
            "traction_offroad": r["Traction_OffRoad"] or 0.5,
            "traction_snow": r["Traction_Snow"] or 0.4,
            "class_id": r["ClassID"],
            "pi": r["PerformanceIndex"],
        }

    # ── 车身数据 (轴距/轮距, 可指定车体含套件) ─────────────────
    def list_car_bodies(self, car_id):
        """该车可选车体: [(car_body_id, level, is_stock, price)] — 原厂 + 套件 (全库 102 车有多车体)"""
        rows = self.conn.execute(
            "SELECT CarBodyID, Level, IsStock, Price FROM List_UpgradeCarBody WHERE Ordinal=? ORDER BY Level",
            (car_id,)).fetchall()
        return [{"car_body_id": r["CarBodyID"], "level": r["Level"],
                 "is_stock": bool(r["IsStock"]), "price": r["Price"]} for r in rows]

    def load_body(self, car_id, car_body_id=None):
        """轴距/轮距 (m→mm): 指定车体(含宽体套件) → Data_CarBody; 默认原厂"""
        if car_body_id is None:
            row = self.conn.execute(
                "SELECT CarBodyID FROM List_UpgradeCarBody WHERE Ordinal=? AND IsStock=1 LIMIT 1",
                (car_id,)).fetchone()
            if not row:
                return None
            car_body_id = row["CarBodyID"]
        b = self.conn.execute(
            "SELECT Wheelbase, ModelFrontTrackOuter, ModelRearTrackOuter FROM Data_CarBody WHERE Id=?",
            (car_body_id,)).fetchone()
        if not b:
            return None
        return {"wheelbase_mm": round(b["Wheelbase"] * 1000, 1),
                "front_track_mm": round(b["ModelFrontTrackOuter"] * 1000, 1),
                "rear_track_mm": round(b["ModelRearTrackOuter"] * 1000, 1)}

    # ── 车身升级 (轮距/胎宽/轮毂, 按车体) ─────────────────────
    def load_body_upgrades(self, car_id, car_body_id=None):
        """轮距/胎宽/轮毂升级等级: {类别: [(level, is_stock, 名称, 值)]}; 默认原厂车体"""
        row = self.conn.execute(
            "SELECT CarBodyID FROM List_UpgradeCarBody WHERE Ordinal=? AND IsStock=1 LIMIT 1",
            (car_id,)).fetchone()
        body_id = car_body_id or (row["CarBodyID"] if row else None)
        out = {}
        if not body_id:
            return out
        def grab(tbl, val_col, key_col="CarBodyID", kid=None):
            rows = self.conn.execute(
                f"SELECT Level, IsStock, {val_col} FROM {tbl} WHERE {key_col}=? ORDER BY Level",
                (kid if kid is not None else body_id,)).fetchall()
            return [{"level": r["Level"], "is_stock": bool(r["IsStock"]),
                     "name": {0: "原厂", 1: "街车版", 2: "跑车版", 3: "赛车版"}.get(
                         0 if r["IsStock"] else r["Level"], f"L{r['Level']}"),
                     "value": r[val_col]} for r in rows]
        out["前轮距"] = grab("List_UpgradeCarBodyTrackSpacingFront", "Spacing")
        out["后轮距"] = grab("List_UpgradeCarBodyTrackSpacingRear", "Spacing")
        out["前胎宽"] = grab("List_UpgradeCarBodyTireWidthFront", "FrontTireWidth")
        out["后胎宽"] = grab("List_UpgradeCarBodyTireWidthRear", "RearTireWidth")
        out["前轮毂"] = grab("List_UpgradeRimSizeFront", "FrontWheelDiameter", "Ordinal", car_id)
        out["后轮毂"] = grab("List_UpgradeRimSizeRear", "RearWheelDiameter", "Ordinal", car_id)
        # 车体自身的轮距基准 (宽体套件轮距不同, Data_CarBody 已含)
        out["_body_track"] = None
        # 胎宽/轮毂显示具体数值 (不写街车/赛车等名称)
        for k, unit in (("前胎宽", " mm"), ("后胎宽", " mm"), ("前轮毂", " in"), ("后轮毂", " in")):
            for it in out.get(k, []):
                it["name"] = f"{it['value']}{unit}"
        return out

    # ── 引擎 ID 解析 (TuneMaster 同逻辑: 优先 List_UpgradeEngine 原厂行) ──
    def _resolve_engine_id(self, car_id):
        r = self.conn.execute(
            "SELECT EngineID FROM List_UpgradeEngine WHERE Ordinal=? AND IsStock=1 LIMIT 1",
            (car_id,)).fetchone()
        if r and r["EngineID"]:
            return r["EngineID"]
        c = self.conn.execute("SELECT EngineConfigID FROM Data_Car WHERE Id=?", (car_id,)).fetchone()
        return c["EngineConfigID"] if c and c["EngineConfigID"] else None

    # ── 凸轮轴等级 (影响红线与扭矩曲线) ───────────────────────
    def load_camshafts(self, car_id):
        engine_id = self._resolve_engine_id(car_id)
        if not engine_id:
            return []
        rows = self.conn.execute(
            "SELECT Id, Level, IsStock, RedlineRPM, TorqueCurveFullThrottleID, TorqueCurveMaxRPM "
            "FROM List_UpgradeEngineCamshaft WHERE EngineID=? ORDER BY Level", (engine_id,)).fetchall()
        names = {0: "原厂凸轮轴", 1: "街道凸轮轴", 2: "运动凸轮轴", 3: "竞速凸轮轴"}
        out = []
        for r in rows:
            lv = r["Level"]
            out.append({"level": lv, "is_stock": bool(r["IsStock"]),
                        "name": names.get(0 if r["IsStock"] else lv, f"凸轮轴 L{lv}"),
                        "redline": r["RedlineRPM"] or 0,
                        "curve_id": r["TorqueCurveFullThrottleID"],
                        "curve_max_rpm": r["TorqueCurveMaxRPM"] or 0})
        return out

    # ── 扭矩曲线 (按凸轮轴等级, 默认原厂) ─────────────────────
    def load_torque_curve(self, car_id, cam_level=None, points=96):
        """返回 (max_rpm, torque_nm[points]) — 指定凸轮轴等级的扭矩曲线"""
        cams = self.load_camshafts(car_id)
        if not cams:
            return None
        cam = None
        if cam_level is not None:
            for cc in cams:
                if cc["level"] == cam_level:
                    cam = cc
                    break
        if cam is None:
            cam = next((cc for cc in cams if cc["is_stock"]), cams[0])
        curve_id = cam["curve_id"]
        max_rpm = cam["curve_max_rpm"] or cam["redline"] or 7500
        tc = self.conn.execute("SELECT * FROM List_TorqueCurve WHERE TorqueCurveID=?", (curve_id,)).fetchone()
        if not tc or tc["NumTorqueValues"] < 2 or tc["TorqueScale"] <= 0:
            return None
        n = int(tc["NumTorqueValues"])
        vals = [tc[f"v{i}"] for i in range(n)]
        scale = tc["TorqueScale"]
        import math
        out = []
        for i in range(points):
            rpm = max_rpm * i / (points - 1)
            idx = rpm / max_rpm * (n - 1)
            i0 = int(math.floor(idx))
            i1 = min(i0 + 1, n - 1)
            frac = idx - i0
            tq = (vals[i0] + (vals[i1] - vals[i0]) * frac) * scale
            out.append(round(tq, 1))
        return (int(max_rpm), out, cam)

    # ── 引擎移植列表 ─────────────────────────────────────────
    def load_engine_swaps(self, car_id):
        """该车可换的引擎: [(level, is_stock, engine_id, engine_name, mass, wd_diff)]"""
        rows = self.conn.execute(
            "SELECT u.Level, u.IsStock, u.EngineID, u.MassDiff, u.WeightDistDiff, "
            "e.EngineName, e.\"EngineMass-kg\" "
            "FROM List_UpgradeEngine u JOIN Data_Engine e ON e.EngineID = u.EngineID "
            "WHERE u.Ordinal=? ORDER BY u.Level", (car_id,)).fetchall()
        return [{"level": r["Level"], "is_stock": bool(r["IsStock"]),
                 "engine_id": r["EngineID"], "name": r["EngineName"],
                 "mass_diff": r["MassDiff"] or 0.0, "wd_diff": r["WeightDistDiff"] or 0.0,
                 "engine_mass": r["EngineMass-kg"] or 0.0} for r in rows]

    # ── 引擎部件列表 (按引擎 ID 与传动 ID) ────────────────────
    ENGINE_PART_TABLES = [
        ("List_UpgradeEngineRestrictorPlate", "限流器", "EngineID", {"scale": "TorqueScale"}),
        ("List_UpgradeEnginePistonsCompression", "活塞/压缩比", "EngineID", {"scale": "TorqueScale"}),
        ("List_UpgradeEngineManifold", "进气歧管", "EngineID", {"scale": "TorqueScale"}),
        ("List_UpgradeEngineOilCooling", "机油冷却", "EngineID", {"scale": "TorqueScale"}),
        ("List_UpgradeEngineCamshaft", "凸轮轴", "EngineID", {"curve": True, "redline": True}),
        ("List_UpgradeEngineValves", "气门", "EngineID", {"scale": "TorqueScale"}),
        ("List_UpgradeEngineTurboSingle", "单涡轮", "EngineID", {"dropoff": True}),
        ("List_UpgradeEngineTurboTwin", "双涡轮", "EngineID", {"dropoff": True}),
        ("List_UpgradeEngineTurboQuad", "四涡轮", "EngineID", {"dropoff": True}),
        ("List_UpgradeEngineCSC", "机械增压", "EngineID", {"dropoff": True}),
        ("List_UpgradeEngineDSC", "离心增压", "EngineID", {"dropoff": True}),
        ("List_UpgradeEngineIntercooler", "中冷器", "EngineID", {"scale": "MaxScaleScale"}),
        ("List_UpgradeEngineIntake", "进气系统", "EngineID", {"scale": "TorqueScale"}),
        ("List_UpgradeEngineExhaust", "排气系统", "EngineID", {"scale": "TorqueScale"}),
        ("List_UpgradeEngineFuelSystem", "燃油系统", "EngineID", {"scale": "TorqueScale"}),
        ("List_UpgradeEngineIgnition", "点火系统", "EngineID", {"scale": "TorqueScale"}),
        ("List_UpgradeEngineFlywheel", "飞轮", "EngineID", {"scale": "TorqueScale"}),
        ("List_UpgradeEngineDisplacement", "排量", "EngineID", {"scale": "TorqueScale"}),
        ("List_UpgradeDrivetrainClutch", "离合器", "DrivetrainID", {}),
        ("List_UpgradeDrivetrainTransmission", "变速箱", "DrivetrainID", {"gears": "NumGears"}),
    ]

    def load_engine_parts(self, engine_id, drivetrain_id=None):
        """该引擎可装的部件等级: {部件名: [(level, is_stock, 显示名, 数据)]}"""
        existing = {r[0] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        out = {}
        for tbl, label, key, meta in self.ENGINE_PART_TABLES:
            if tbl not in existing:
                continue   # 表不存在 (trim 后移除) 则跳过
            kid = engine_id if key == "EngineID" else (drivetrain_id or engine_id)
            rows = self.conn.execute(
                f"SELECT * FROM {tbl} WHERE {key}=? ORDER BY Level", (kid,)).fetchall()
            items = []
            for r in rows:
                lv = r["Level"]
                key = 0 if r["IsStock"] else lv
                name = {0: "原厂", 1: "街车版", 2: "跑车版", 3: "赛车版"}.get(key, f"L{lv}")
                if label == "限流器" and not r["IsStock"]:
                    name = f"移除限流器 L{lv}"   # 游戏内叫"移除限流器" (TorqueScale 提升)"
                data = {"level": lv, "is_stock": bool(r["IsStock"]), "name": name}
                if "scale" in meta and meta["scale"] in r.keys():
                    data["scale"] = r[meta["scale"]]
                if meta.get("curve"):
                    data["curve_id"] = r["TorqueCurveFullThrottleID"]
                    data["curve_max_rpm"] = r["TorqueCurveMaxRPM"] or 0
                    data["redline"] = r["RedlineRPM"] or 0
                if meta.get("gears") and meta["gears"] in r.keys():
                    data["gears"] = r[meta["gears"]]
                items.append(data)
            out[label] = items
        return out

    def load_curve_by_id(self, curve_id, max_rpm, points=96):
        """按曲线 ID 加载 (max_rpm, torque_nm[points])"""
        tc = self.conn.execute("SELECT * FROM List_TorqueCurve WHERE TorqueCurveID=?", (curve_id,)).fetchone()
        if not tc or tc["NumTorqueValues"] < 2 or tc["TorqueScale"] <= 0:
            return None
        import math
        n = int(tc["NumTorqueValues"])
        vals = [tc[f"v{i}"] for i in range(n)]
        scale = tc["TorqueScale"]
        out = []
        for i in range(points):
            rpm = max_rpm * i / (points - 1)
            idx = rpm / max_rpm * (n - 1)
            i0 = int(math.floor(idx))
            i1 = min(i0 + 1, n - 1)
            frac = idx - i0
            tq = (vals[i0] + (vals[i1] - vals[i0]) * frac) * scale
            out.append(round(tq, 1))
        return (int(max_rpm), out)

    # ── 增压方式选项 (涡轮/机械增压互斥) ─────────────────────
    def load_boost_options(self, engine_id):
        """该引擎可选的增压方式: [(名称, 可用)]"""
        existing = {r[0] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        def has(tbl):
            if tbl not in existing:
                return False
            return self.conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE EngineID=?", (engine_id,)).fetchone()[0] > 0
        asp = self.conn.execute("SELECT AspirationID_Stock FROM Data_Engine WHERE EngineID=?", (engine_id,)).fetchone()
        stock = {1: "自然吸气", 2: "单涡轮", 3: "双涡轮", 5: "机械增压", 8: "离心增压"}.get(
            asp["AspirationID_Stock"] if asp else None, "自然吸气")
        opts = [("自然吸气", True), ("单涡轮", has("List_UpgradeEngineTurboSingle")),
                ("双涡轮", has("List_UpgradeEngineTurboTwin")),
                ("四涡轮", has("List_UpgradeEngineTurboQuad")),
                ("机械增压", has("List_UpgradeEngineCSC")),
                ("离心增压", has("List_UpgradeEngineDSC"))]
        return stock, opts

    # ── 车身空力部件 (前翼/尾翼, 分开) ───────────────────────
    def load_body_parts(self, car_id):
        """前翼/尾翼等级: {'前翼': [...], '尾翼': [...]} (含可调标志)"""
        out = {"前翼": [], "尾翼": []}
        body = self.conn.execute(
            "SELECT CarBodyID FROM List_UpgradeCarBody WHERE Ordinal=? AND IsStock=1 LIMIT 1",
            (car_id,)).fetchone()
        body_id = body["CarBodyID"] if body else None
        # 前翼 (前保险杠空力)
        rows = self.conn.execute(
            "SELECT b.Level, b.IsStock, a.Downforce0, a.Downforce1, a.Drag0, a.Drag1 "
            "FROM List_UpgradeCarBodyFrontBumper b JOIN List_AeroPhysics a ON a.AeroPhysicsID=b.AeroPhysicsID "
            "WHERE b.CarBodyID=? ORDER BY b.Level", (body_id,)).fetchall()
        for r in rows:
            adjustable = r["Downforce1"] > 10   # 有实际下压力即可调 (用户实测: Corvette 原厂固定值可拖)
            out["前翼"].append({"level": r["Level"], "is_stock": bool(r["IsStock"]),
                                "name": {0: "原厂", 1: "街车版", 2: "跑车版", 3: "赛车版"}.get(
                                    0 if r["IsStock"] else r["Level"], f"L{r['Level']}"),
                                "adjustable": adjustable,
                                "downforce": [r["Downforce0"], r["Downforce1"]]})
        # 尾翼
        rows = self.conn.execute(
            "SELECT w.Level, w.IsStock, a.Downforce0, a.Downforce1, a.Drag0, a.Drag1 "
            "FROM List_UpgradeRearWing w JOIN List_AeroPhysics a ON a.AeroPhysicsID=w.AeroPhysicsID "
            "WHERE w.Ordinal=? ORDER BY w.Level", (car_id,)).fetchall()
        for r in rows:
            adjustable = r["Downforce1"] > 10
            out["尾翼"].append({"level": r["Level"], "is_stock": bool(r["IsStock"]),
                                "name": {0: "原厂", 1: "街车版", 2: "跑车版", 3: "赛车版"}.get(
                                    0 if r["IsStock"] else r["Level"], f"L{r['Level']}"),
                                "adjustable": adjustable,
                                "downforce": [r["Downforce0"], r["Downforce1"]]})
        return out

    # ── 悬挂改装等级 ──────────────────────────────────────────
    def list_upgrade_levels(self, car_id):
        rows = self.conn.execute(
            "SELECT DISTINCT Level, IsStock FROM List_UpgradeSpringDamper WHERE Ordinal=? ORDER BY Level",
            (car_id,)).fetchall()
        out = []
        for r in rows:
            out.append({"level": r["Level"], "is_stock": bool(r["IsStock"])})
        return out

    # ── 各部件可用等级 (每车每部件独立, 含游戏内名称) ─────────
    def list_part_levels(self, car_id):
        out = {}
        def levels(tbl, key, val, name_map, name_col=None):
            if name_col:
                rows = self.conn.execute(
                    f"SELECT DISTINCT Level, IsStock, {name_col} FROM {tbl} WHERE {key}=? ORDER BY Level",
                    (val,)).fetchall()
                out_rows = []
                for r in rows:
                    model = r[name_col].strip()
                    base = model[:-3] if model.endswith("_FE") else model   # Forza Edition 后缀
                    out_rows.append((r["Level"], bool(r["IsStock"]),
                                     TIRE_MODEL_NAMES.get(base, model)))
                return out_rows
            rows = self.conn.execute(
                f"SELECT DISTINCT Level, IsStock FROM {tbl} WHERE {key}=? ORDER BY Level", (val,)).fetchall()
            return [(r["Level"], bool(r["IsStock"]),
                     name_map.get(0 if r["IsStock"] else r["Level"], f"L{r['Level']}"))
                    for r in rows]
        out["spring"] = levels("List_UpgradeSpringDamper", "Ordinal", car_id, PART_LEVEL_NAMES["spring"])
        out["arb_f"] = levels("List_UpgradeAntiSwayFront", "Ordinal", car_id, PART_LEVEL_NAMES["arb_f"])
        out["arb_r"] = levels("List_UpgradeAntiSwayRear", "Ordinal", car_id, PART_LEVEL_NAMES["arb_r"])
        out["wing"] = levels("List_UpgradeRearWing", "Ordinal", car_id, PART_LEVEL_NAMES["wing"])
        out["brake"] = levels("List_UpgradeBrakes", "Ordinal", car_id, PART_LEVEL_NAMES["brake"])
        out["tire"] = levels("List_UpgradeTireCompound", "Ordinal", car_id, None, name_col="TireModelName")
        d = levels("List_UpgradeDrivetrainDifferential", "DrivetrainID", car_id, PART_LEVEL_NAMES["diff"])
        if not d:
            c = self.conn.execute("SELECT PowertrainID FROM Data_Car WHERE Id=?", (car_id,)).fetchone()
            if c:
                d = levels("List_UpgradeDrivetrainDifferential", "DrivetrainID", c["PowertrainID"], PART_LEVEL_NAMES["diff"])
        out["diff"] = self._diff_levels(car_id)
        return out

    def _diff_levels(self, car_id):
        """差速器等级: 车→List_UpgradeDrivetrain→DrivetrainID→差速器 (651/651 覆盖)"""
        dt = self.conn.execute(
            "SELECT DrivetrainID FROM List_UpgradeDrivetrain WHERE Ordinal=? AND IsStock=1 LIMIT 1",
            (car_id,)).fetchone()
        candidates = []
        if dt:
            candidates.append(dt["DrivetrainID"])
        c = self.conn.execute("SELECT PowertrainID FROM Data_Car WHERE Id=?", (car_id,)).fetchone()
        if c:
            candidates.append(c["PowertrainID"])
        candidates.append(car_id)
        for did in candidates:
            rows = self.conn.execute(
                "SELECT DISTINCT Level, IsStock FROM List_UpgradeDrivetrainDifferential WHERE DrivetrainID=? ORDER BY Level",
                (did,)).fetchall()
            if rows:
                return [(r["Level"], bool(r["IsStock"]),
                         PART_LEVEL_NAMES["diff"].get(0 if r["IsStock"] else r["Level"], f"L{r['Level']}"))
                        for r in rows]
        return []

    # ── 滑块范围 (按部件等级, 默认原厂) ───────────────────────
    def load_ranges(self, car_id, part_levels=None):
        part_levels = part_levels or {}
        def pick(tbl, key, val, level=None, order="IsStock DESC, Level DESC"):
            if level is not None:
                row = self.conn.execute(
                    f"SELECT * FROM {tbl} WHERE {key}=? AND Level=? ORDER BY {order} LIMIT 1",
                    (val, level)).fetchone()
                if row:
                    return row
            return self.conn.execute(
                f"SELECT * FROM {tbl} WHERE {key}=? ORDER BY {order} LIMIT 1", (val,)).fetchone()

        # 悬挂 (弹簧/车高/阻尼/静态几何)
        row = pick("List_UpgradeSpringDamper", "Ordinal", car_id, part_levels.get("spring"))
        out = {"spring_level": row["Level"] if row else None,
               "spring_display_scale": spring_display_scale(car_id)}
        if row:
            def phys(col):
                return self.conn.execute(
                    "SELECT * FROM List_SpringDamperPhysics WHERE SpringDamperPhysicsID=?",
                    (row[col],)).fetchone()
            f = phys("FrontSpringDamperPhysicsID")
            rr = phys("RearSpringDamperPhysicsID")
            if f and rr:
                sc = out["spring_display_scale"]
                out["spring_range_f"] = [round(f["MinSpringRate"] * sc, 1), round(f["MaxSpringRate"] * sc, 1)]
                out["spring_range_r"] = [round(rr["MinSpringRate"] * sc, 1), round(rr["MaxSpringRate"] * sc, 1)]
                out["rh_range_f"] = [round(f["MinRideHeight"] * 100.0, 1), round(f["MaxRideHeight"] * 100.0, 1)]   # m -> cm
                out["rh_range_r"] = [round(rr["MinRideHeight"] * 100.0, 1), round(rr["MaxRideHeight"] * 100.0, 1)]
                out["damper_range"] = [f["MinDampenReboundRate"], f["MaxDampenReboundRate"]]
                out["static_camber_f"], out["static_camber_r"] = f["StaticCamber"], rr["StaticCamber"]
                out["static_toe_f"], out["static_toe_r"] = f["StaticToe"], rr["StaticToe"]
                out["caster_default"] = f["Caster"]
        # 防倾杆
        for side, key, part in (("Front", "arb_range_f", "arb_f"), ("Rear", "arb_range_r", "arb_r")):
            a = pick(f"List_UpgradeAntiSway{side}", "Ordinal", car_id, part_levels.get(part))
            if a:
                p = self.conn.execute("SELECT * FROM List_AntiSwayPhysics WHERE AntiSwayPhysicsID=?",
                                      (a["AntiSwayPhysicsID"],)).fetchone()
                if p:
                    out[key] = [p["MinSwaybarStiffness"], p["MaxSwaybarStiffness"]]
        # 空力
        w = pick("List_UpgradeRearWing", "Ordinal", car_id, part_levels.get("wing"))
        if w:
            p = self.conn.execute("SELECT * FROM List_AeroPhysics WHERE AeroPhysicsID=?",
                                  (w["AeroPhysicsID"],)).fetchone()
            if p:
                out["aero_phys"] = {"downforce": [p["Downforce0"], p["Downforce1"]], "drag": [p["Drag0"], p["Drag1"]]}
        return out

    # ── 差速器 (AWD 中央分配参考) ─────────────────────────────
    def load_differential(self, car_id):
        """按正确关联取差速器: 车→List_UpgradeDrivetrain(原厂)→DrivetrainID→差速器升级"""
        def pick(rows):
            for r in rows:
                if (r["RearLimitedSlipTorqueAccel"] > 0.01 or r["FrontLimitedSlipTorqueAccel"] > 0.01):
                    return r
            return rows[0] if rows else None
        d = None
        # 正确关联: List_UpgradeDrivetrain 原厂行
        dt = self.conn.execute(
            "SELECT DrivetrainID FROM List_UpgradeDrivetrain WHERE Ordinal=? AND IsStock=1 LIMIT 1",
            (car_id,)).fetchone()
        if dt:
            rows = self.conn.execute(
                "SELECT * FROM List_UpgradeDrivetrainDifferential WHERE DrivetrainID=? ORDER BY IsStock DESC, Level DESC",
                (dt["DrivetrainID"],)).fetchall()
            if rows:
                d = pick(rows)
        # 回退: PowertrainID / 车 ID
        if d is None:
            c = self.conn.execute("SELECT PowertrainID FROM Data_Car WHERE Id=?", (car_id,)).fetchone()
            if c:
                rows = self.conn.execute(
                    "SELECT * FROM List_UpgradeDrivetrainDifferential WHERE DrivetrainID=? ORDER BY IsStock DESC, Level DESC",
                    (c["PowertrainID"],)).fetchall()
                if rows:
                    d = pick(rows)
        if d is None:
            rows = self.conn.execute(
                "SELECT * FROM List_UpgradeDrivetrainDifferential WHERE DrivetrainID=? ORDER BY IsStock DESC, Level DESC",
                (car_id,)).fetchall()
            if rows:
                d = pick(rows)
        if d:
            out = {"rear_torque_split": d["RearToqueSplit"]}
            for key, col in (("diff_rear_accel_max", "RearLimitedSlipTorqueAccel"),
                             ("diff_rear_decel_max", "RearLimitedSlipTorqueDecel"),
                             ("diff_front_accel_max", "FrontLimitedSlipTorqueAccel"),
                             ("diff_front_decel_max", "FrontLimitedSlipTorqueDecel")):
                v = d[col]
                out[key] = (v * 100.0 if 0 < v <= 1.0 else v) if v > 0 else 100.0   # 0/空 -> 默认 100%
            return out
        return None

    # ── 轮胎化合物 (胎压基准) ─────────────────────────────────
    def load_tire_compound(self, car_id):
        t = self.conn.execute(
            "SELECT * FROM List_UpgradeTireCompound WHERE Ordinal=? ORDER BY IsStock DESC, Level DESC LIMIT 1",
            (car_id,)).fetchone()
        if t:
            return {"front_pressure": t["FrontTirePressure"], "rear_pressure": t["RearTirePressure"],
                    "compound_id": t["TireCompoundID"]}
        return None


if __name__ == "__main__":
    import sys
    import os
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "fh6_db.sqlite")
    db = Fh6DB(path)
    kw = sys.argv[2] if len(sys.argv) > 2 else "M4"
    print(f"搜索 \"{kw}\":")
    for cid, name in db.search(kw)[:10]:
        print(f"  [{cid}] {name}")
    cid = int(input("输入车辆 ID: ")) if sys.stdin.isatty() else db.search(kw)[0][0]
    car = db.load_car(cid)
    print("\n车辆:", car["name"])
    for k, v in car.items():
        print(f"  {k}: {v}")
    r = db.load_ranges(cid)
    print("\n滑块范围 (等级", r.get("spring_level"), "):")
    for k, v in r.items():
        if k != "spring_level":
            print(f"  {k}: {v}")
