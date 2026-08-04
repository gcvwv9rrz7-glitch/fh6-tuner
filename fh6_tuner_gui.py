# -*- coding: utf-8 -*-
"""
FH6 调车工具 - GUI 版
用法: python fh6_tuner_gui.py  (或直接运行打包后的 exe)
"""
import os
import sys
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext

import fh6_tuner as core
from fh6_tuner import DEFAULTS, generate_tune

KW_TO_HP = 1.341  # 1 kW = 1.341 HP

# 车身类型 -> 轴距/轮距估算值 (mm), 游戏内不显示这些数据, 按车型估算
# 后备方案 (car_buckets.json 读取失败时使用)
BODY_TYPES = {
    "紧凑型": {"wheelbase": 2500, "front_track": 1530, "rear_track": 1530},
    "轿车": {"wheelbase": 2750, "front_track": 1570, "rear_track": 1570},
    "跑车": {"wheelbase": 2650, "front_track": 1600, "rear_track": 1600},
    "超级跑车": {"wheelbase": 2700, "front_track": 1640, "rear_track": 1640},
    "SUV": {"wheelbase": 2900, "front_track": 1600, "rear_track": 1600},
    "皮卡/越野": {"wheelbase": 3100, "front_track": 1620, "rear_track": 1620},
}

# 游戏真实车身类型 (CarBuckets.str, 49 个 bucket)
# 载入车辆后轴距/轮距自动用数据库真实值, 此估算仅用于手动选择/未载入时
BUCKETS = []
BUCKET_EST = {}
# 实测映射: {car_id: [bucket名...]} — 用户在游戏内实测校准 (car_bucket_map.json)
BUCKET_MAP = {}


def load_buckets(base_dir):
    """加载 car_buckets.json (游戏 49 个车身类型) + car_bucket_map.json (实测映射)"""
    global BUCKETS, BUCKET_EST, BUCKET_MAP
    path = os.path.join(base_dir, "car_buckets.json")
    try:
        with open(path, encoding="utf-8") as f:
            import json as _json
            BUCKETS = _json.load(f)
        BUCKET_EST = {b["name"]: (b["wheelbase"], b["front_track"], b["rear_track"])
                      for b in BUCKETS if not b.get("hidden")}
    except Exception:
        BUCKETS, BUCKET_EST = [], {}
    # 实测映射 (游戏内实测校准数据, 键为车辆 ID)
    BUCKET_MAP = {}
    try:
        with open(os.path.join(base_dir, "car_bucket_map.json"), encoding="utf-8") as f:
            import json as _json
            BUCKET_MAP = {int(k): v for k, v in _json.load(f).items()}
    except Exception:
        pass
    return bool(BUCKETS)


def visible_bucket_names():
    """GUI 下拉用的类型列表: 隐藏父类 + 同名去重 (游戏 UI 实际显示 37 个)"""
    seen, out = set(), []
    for b in BUCKETS:
        if b.get("hidden"):
            continue
        n = b["name"]
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out

# ── 结果格式化 (复用 CLI 版逻辑, 输出为字符串) ─────────────────────────────
def format_tune(tune, c):
    w = 26
    lines = []
    lines.append("=" * 66)
    lines.append(f"  {tune['车辆']}  调校方案  ({c['drive']} / {c['discipline']} / {c['power_hp']:.0f} HP / {c['mass_kg']:.0f} kg)")
    if c.get("bucket_name"):
        lines.append(f"  车身类型: {c['bucket_name']}")
    lines.append("=" * 66)
    s = tune["风格"]
    lines.append(f"\n风格: rotation {s['rotation']:+.1f} (愿入弯, 略转向过度) | aero {s['aero_balance']:+.1f} (最大抓地)")
    lines.append("")

    def sec(title, items):
        lines.append(f"── {title} " + "─" * max(2, 40 - len(title)))
        for k, v in items:
            lines.append(f"  {k:<{w}} {v}")

    tp = tune["轮胎"]
    sec("轮胎", [("前胎压", f"{tp['前胎压 bar']} bar ({tp['前胎压 psi']} psi)"),
                 ("后胎压", f"{tp['后胎压 bar']} bar ({tp['后胎压 psi']} psi)")])
    g = tune["几何"]
    sec("几何", [("前外倾角 Camber", f"{g['前外倾角']}°"),
                 ("后外倾角 Camber", f"{g['后外倾角']}°"),
                 ("前束角 Toe", f"{g['前束角']}°"),
                 ("后束角 Toe", f"{g['后束角']}°"),
                 ("主销后倾角 Caster", f"{g['主销后倾角']}°")])
    su = tune["悬挂"]
    sec("悬挂", [("前弹簧", f"{su['前弹簧 kgf/mm']} kgf/mm ({su['前弹簧 lb/in']} lb/in)"),
                 ("后弹簧", f"{su['后弹簧 kgf/mm']} kgf/mm ({su['后弹簧 lb/in']} lb/in)"),
                 ("前车高", f"{su['前车高 cm']} cm"),
                 ("后车高", f"{su['后车高 cm']} cm"),
                 ("前回弹 Rebound", su['前回弹']),
                 ("后回弹 Rebound", su['后回弹']),
                 ("前压缩 Bump", su['前压缩']),
                 ("后压缩 Bump", su['后压缩']),
                 ("前防倾杆", su['前防倾杆']),
                 ("后防倾杆", su['后防倾杆'])])
    sec("空力", [("前下压力", tune["空力"]["前下压力"]), ("后下压力", tune["空力"]["后下压力"])])
    sec("刹车", [("前后平衡 (滑块直接填此值, 0后~100前)", tune["刹车"]["前后平衡(前%)"]),
                 ("制动压力 %", tune["刹车"]["制动压力%"])])
    lines.append("  提示: 高速车(350+)制动力不足时, 制动压力手动拉到 140-160%")
    if "抓地分析" in tune:
        ga = tune["抓地分析"]
        sec("抓地分析", [("估算最大横向 G", ga["估算最大横向 G"]),
                         ("前轴载荷占比(过弯)", ga["前轴载荷占比(过弯)"])])
        lines.append(f"  {ga['说明']}")
    sec("差速器", [(k, v) for k, v in tune["差速器"].items()])
    tr = tune["传动"]
    sec("传动", [("终传比", tr["终传比"]),
                 ("目标极速", f"{tr['目标极速 km/h']} km/h"),
                 ("换挡后转速", f"{tr['换挡后转速 rpm']} rpm"),
                 ("各档极速 km/h", " / ".join(str(v) for v in tr["各档极速 km/h"]))])
    if tr.get("速度依据"):
        lines.append(f"  速度依据: {tr['速度依据']}")
    lines.append(f"\n  档位齿比: {', '.join(str(r) for r in tr['档位齿比'])}")
    lines.append("=" * 66)
    lines.append("前轴抓地优先 → 愿入弯; 后轴偏硬+低decel → 略转向过度; 低车高+高下压力 → 抓地")
    lines.append("提示: 弹簧/车高/防倾杆范围按默认范围计算, 若游戏内滑块范围不同请按实际微调。")
    lines.append("=" * 66)
    return "\n".join(lines)

# ── 主界面 ──────────────────────────────────────────────────────────────────
class TunerApp:
    def __init__(self, root):
        self.root = root
        root.title("FH6 调车工具")
        root.geometry("1320x800")
        root.minsize(980, 680)

        main = ttk.Panedwindow(root, orient="horizontal")
        main.pack(fill="both", expand=True, padx=8, pady=8)

        # ── 左侧: 输入面板 ──
        left = ttk.Frame(main)
        main.add(left, weight=0)

        canvas = tk.Canvas(left, width=520)
        self.canvas = canvas
        scroll = ttk.Scrollbar(left, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas, width=500)   # 固定宽度, 防止下拉展开时横向跳动
        inner.pack_propagate(False)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=(0, 0, 500, canvas.bbox("all")[3] if canvas.bbox("all") else 400)))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.vars = {}
        pad = (8, 3)

        row = 0
        def add(label, key, default, unit="", combo=None):
            nonlocal row
            ttk.Label(inner, text=f"{label} {unit}".strip(), width=18).grid(row=row, column=0, sticky="w", padx=6, pady=3)
            if combo:
                var = tk.StringVar(value=default)
                ttk.Combobox(inner, textvariable=var, values=combo, width=16, state="readonly").grid(
                    row=row, column=1, sticky="w", padx=6, pady=3)
            else:
                var = tk.StringVar(value=str(default))
                ttk.Entry(inner, textvariable=var, width=16).grid(row=row, column=1, sticky="w", padx=6, pady=3)
            self.vars[key] = var
            row += 1

        ttk.Label(inner, text="── 车辆数据库 (自动读取真实参数) ──", font=("Microsoft YaHei UI", 9, "bold")).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6, pady=(4, 2))
        row += 1
        ttk.Label(inner, text="数据库文件", width=18).grid(row=row, column=0, sticky="w", padx=6)
        # 默认数据库路径: exe 所在目录 (PyInstaller 下 __file__ 指向临时解压目录, 必须用 sys.executable)
        if getattr(sys, "frozen", False):
            _base_dir = os.path.dirname(sys.executable)
        else:
            _base_dir = os.path.dirname(os.path.abspath(__file__))
        load_buckets(_base_dir)   # 游戏 49 个车身类型 (car_buckets.json)
        self._suppress_body = False   # db_load 期间禁止车身类型联动覆盖轴距/轮距
        _default_db = os.path.join(_base_dir, "fh6_db.sqlite")
        self.db_path_var = tk.StringVar(value=_default_db)
        ttk.Entry(inner, textvariable=self.db_path_var, width=24).grid(row=row, column=1, sticky="w", padx=6)
        row += 1
        ttk.Label(inner, text="搜索车名", width=18).grid(row=row, column=0, sticky="w", padx=6)
        self.db_kw_var = tk.StringVar(value="M4")
        ttk.Entry(inner, textvariable=self.db_kw_var, width=16).grid(row=row, column=1, sticky="w", padx=6)
        ttk.Button(inner, text="搜索", width=6, command=self.db_search).grid(row=row, column=2, sticky="w")
        row += 1
        self.db_list = tk.Listbox(inner, height=5, font=("Consolas", 9))
        self.db_list.grid(row=row, column=0, columnspan=3, sticky="ew", padx=6)
        row += 1
        ttk.Button(inner, text="载入选中车辆", command=self.db_load).grid(row=row, column=0, columnspan=3, sticky="ew", padx=6, pady=2)
        row += 1
        self.db_status = ttk.Label(inner, text="", width=44, anchor="w", foreground="gray",
                                  font=("Microsoft YaHei UI", 8))
        self.db_status.grid(row=row, column=0, columnspan=3, sticky="w", padx=6)
        row += 1

        # ── 部件等级 (载入车辆后填充; 每部件独立等级) ──
        def fixed_combo(parent, var, width_px=150, height_px=30):
            """固定像素宽高的 Combobox 容器 (文本变化不改变布局宽度)"""
            f = tk.Frame(parent, width=width_px, height=height_px)
            f.pack_propagate(False)
            cb = ttk.Combobox(f, textvariable=var, width=13)
            cb.pack(fill="both", expand=True)
            return f, cb
        self._fixed_combo = fixed_combo

        ttk.Label(inner, text="── 部件改装等级 (决定滑块范围) ──", font=("Microsoft YaHei UI", 9, "bold")).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6, pady=(6, 2))
        row += 1
        ttk.Label(inner, text="载入车辆后选择, 范围自动切换", foreground="gray",
                  font=("Microsoft YaHei UI", 8)).grid(row=row, column=0, columnspan=3, sticky="w", padx=6)
        row += 1
        self.part_level_vars = {}
        self.part_level_combos = {}
        self.part_levels_data = {}
        for label, key in [("悬挂", "spring"), ("前防倾杆", "arb_f"), ("后防倾杆", "arb_r"),
                           ("尾翼", "wing"), ("轮胎", "tire"), ("刹车", "brake"), ("差速器", "diff")]:
            ttk.Label(inner, text=f"{label}等级", width=18).grid(row=row, column=0, sticky="w", padx=6)
            var = tk.StringVar(value="原厂")
            f, cb = fixed_combo(inner, var)
            f.grid(row=row, column=1, sticky="w", padx=6)
            cb.bind("<<ComboboxSelected>>", lambda e, k=key: self.apply_part_level(k))
            self.part_level_vars[key] = var
            self.part_level_combos[key] = cb
            self.part_levels_data[key] = []
            row += 1
        ttk.Separator(inner, orient="horizontal").grid(row=row, column=0, columnspan=3, sticky="ew", pady=4)
        row += 1

        # ── 引擎与部件 (载入车辆后可用) ──
        ttk.Label(inner, text="── 引擎与部件 (影响曲线/红线/档位) ──", font=("Microsoft YaHei UI", 9, "bold")).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6, pady=(6, 2))
        row += 1
        ttk.Label(inner, text="引擎", width=18).grid(row=row, column=0, sticky="w", padx=6)
        self.engine_var = tk.StringVar(value="")
        ef, self.engine_combo = fixed_combo(inner, self.engine_var)
        ef.grid(row=row, column=1, sticky="w", padx=6)
        self.engine_combo.bind("<<ComboboxSelected>>", lambda e: self.apply_engine())
        row += 1
        ttk.Label(inner, text="增压方式", width=18).grid(row=row, column=0, sticky="w", padx=6)
        self.boost_var = tk.StringVar(value="自然吸气")
        bf, self.boost_combo = fixed_combo(inner, self.boost_var)
        bf.grid(row=row, column=1, sticky="w", padx=6)
        self.boost_combo.bind("<<ComboboxSelected>>", lambda e: self.apply_boost())
        row += 1
        self.part_vars = {}
        self.part_combos = {}
        self.part_data = {}
        # 前翼/尾翼 (车身空力, 独立下拉)
        ttk.Label(inner, text="前翼", width=18).grid(row=row, column=0, sticky="w", padx=6)
        self.aero_f_var = tk.StringVar(value="原厂")
        af, self.aero_f_combo = fixed_combo(inner, self.aero_f_var)
        af.grid(row=row, column=1, sticky="w", padx=6)
        self.aero_f_combo.bind("<<ComboboxSelected>>", lambda e: self.apply_aero_parts())
        row += 1
        ttk.Label(inner, text="尾翼", width=18).grid(row=row, column=0, sticky="w", padx=6)
        self.aero_r_var = tk.StringVar(value="原厂")
        ar, self.aero_r_combo = fixed_combo(inner, self.aero_r_var)
        ar.grid(row=row, column=1, sticky="w", padx=6)
        self.aero_r_combo.bind("<<ComboboxSelected>>", lambda e: self.apply_aero_parts())
        row += 1
        self._aero_parts = {"前翼": [], "尾翼": []}
        for label, key in [("限流器", "限流器"), ("活塞/压缩比", "活塞/压缩比"), ("进气歧管", "进气歧管"),
                           ("机油冷却", "机油冷却"), ("凸轮轴", "凸轮轴"), ("气门", "气门"),
                           ("单涡轮", "单涡轮"), ("双涡轮", "双涡轮"), ("四涡轮", "四涡轮"),
                           ("机械增压", "机械增压"), ("离心增压", "离心增压"),
                           ("中冷器", "中冷器"), ("进气系统", "进气系统"), ("排气系统", "排气系统"),
                           ("燃油系统", "燃油系统"), ("点火系统", "点火系统"), ("飞轮", "飞轮"),
                           ("排量", "排量"), ("离合器", "离合器"), ("变速箱", "变速箱")]:
            ttk.Label(inner, text=label, width=18).grid(row=row, column=0, sticky="w", padx=6)
            var = tk.StringVar(value="原厂")
            f, cb = fixed_combo(inner, var)
            f.grid(row=row, column=1, sticky="w", padx=6)
            cb.bind("<<ComboboxSelected>>", lambda e, k=key: self.apply_part(k))
            self.part_vars[key] = var
            self.part_combos[key] = cb
            self.part_data[key] = []
            row += 1
        self.parts_status = ttk.Label(inner, text="", width=44, anchor="w", foreground="gray",
                                      font=("Microsoft YaHei UI", 8))
        self.parts_status.grid(row=row, column=0, columnspan=3, sticky="w", padx=6)
        row += 1
        ttk.Separator(inner, orient="horizontal").grid(row=row, column=0, columnspan=3, sticky="ew", pady=4)
        row += 1

        # ── 车身升级 (轮距/胎宽/轮毂, 游戏内"升级轮距"等) ──
        ttk.Label(inner, text="── 车身升级 (自动估算数值) ──", font=("Microsoft YaHei UI", 9, "bold")).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6, pady=(6, 2))
        row += 1
        ttk.Label(inner, text="车体", width=18).grid(row=row, column=0, sticky="w", padx=6)
        self.body_var = tk.StringVar(value="原厂")
        bf, self.body_combo = fixed_combo(inner, self.body_var)
        bf.grid(row=row, column=1, sticky="w", padx=6)
        self.body_combo.bind("<<ComboboxSelected>>", lambda e: self.apply_body())
        self._bodies = []
        row += 1
        self.body_up_selected = {}
        self.body_up_combos = {}
        self.body_up_vars = {}
        for label, key in [("前轮距", "前轮距"), ("后轮距", "后轮距"),
                           ("前胎宽", "前胎宽"), ("后胎宽", "后胎宽"),
                           ("前轮毂", "前轮毂"), ("后轮毂", "后轮毂")]:
            ttk.Label(inner, text=f"{label}升级", width=18).grid(row=row, column=0, sticky="w", padx=6)
            var = tk.StringVar(value="原厂")
            f, cb = fixed_combo(inner, var)
            f.grid(row=row, column=1, sticky="w", padx=6)
            cb.bind("<<ComboboxSelected>>", lambda e: self.apply_body_upgrades())
            self.body_up_selected[key] = var
            self.body_up_combos[key] = cb
            self.body_up_vars[key] = []
            row += 1
        ttk.Separator(inner, orient="horizontal").grid(row=row, column=0, columnspan=3, sticky="ew", pady=4)
        row += 1

        ttk.Label(inner, text="── 车辆基础参数 ──", font=("Microsoft YaHei UI", 9, "bold")).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6, pady=(6, 2))
        row += 1
        add("车辆名称", "name", "My Car")
        add("车重 (kg)", "mass_kg", DEFAULTS["mass_kg"])
        add("马力 (kW)", "power_kw", round(DEFAULTS["power_hp"] / KW_TO_HP))  # 单位 kW!
        add("扭矩 (Nm)", "torque_nm", DEFAULTS["torque_nm"])
        add("前轴重量比 (%)", "weight_dist_front", "", combo=None)  # 留空 = 按引擎位
        ttk.Label(inner, text="(留空则按引擎位置自动推断: 前置55/中置48/后置40)",
                  foreground="gray", font=("Microsoft YaHei UI", 8)).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6)
        row += 1
        add("驱动形式", "drive", DEFAULTS["drive"], combo=["RWD", "FWD", "AWD"])
        add("引擎位置", "engine_pos", DEFAULTS["engine_pos"], combo=["Front", "Mid", "Rear"])
        add("进气类型", "aspiration", DEFAULTS["aspiration"],
            combo=["Natural", "SingleTurbo", "TwinTurbo", "Supercharged", "Electric"])

        ttk.Label(inner, text="── 轮胎与轮毂 ──", font=("Microsoft YaHei UI", 9, "bold")).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6, pady=(6, 2))
        row += 1
        add("前胎宽 (mm)", "tire_width_f", DEFAULTS["tire_width_f"])
        add("后胎宽 (mm)", "tire_width_r", DEFAULTS["tire_width_r"])
        add("轮胎类型", "tire_type", DEFAULTS["tire_type"],
            combo=["Street", "Sport", "SemiSlick", "Slick", "Rally", "Offroad"])
        add("前轮辋直径 (in)", "rim_diameter_f", DEFAULTS["rim_diameter_f"])
        add("后轮辋直径 (in)", "rim_diameter_r", DEFAULTS["rim_diameter_r"])

        ttk.Label(inner, text="── 传动与引擎 ──", font=("Microsoft YaHei UI", 9, "bold")).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6, pady=(6, 2))
        row += 1
        body_combo = visible_bucket_names() or list(BODY_TYPES.keys())
        add("车身类型", "body_type", body_combo[0] if body_combo else "跑车", combo=body_combo)
        ttk.Label(inner, text="(游戏真实分类, 用于估算轴距/轮距, 可再手动改)",
                  foreground="gray", font=("Microsoft YaHei UI", 8)).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6)
        row += 1
        add("档位数", "gears", DEFAULTS["gears"])
        add("断油转速 (rpm)", "redline_rpm", DEFAULTS["redline_rpm"])
        add("红线区终点 (rpm)", "rev_zone_end", "")
        ttk.Label(inner, text="(断油转速=转速表断油点, 齿比按它算)",
                  foreground="gray", font=("Microsoft YaHei UI", 8)).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6)
        row += 1
        add("轴距 (mm, 自动)", "wheelbase", "", )
        add("前轮距 (mm, 自动)", "front_track", "")
        add("后轮距 (mm, 自动)", "rear_track", "")

        ttk.Label(inner, text="── 齿比与实测校准 ──", font=("Microsoft YaHei UI", 9, "bold")).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6, pady=(6, 2))
        row += 1
        ttk.Label(inner, text="用当前设置跑直线, 记录: 实际极速 + 到时转速 (最准)",
                  foreground="gray", font=("Microsoft YaHei UI", 8)).grid(
            row=row, column=0, columnspan=3, sticky="w", padx=6)
        row += 1
        add("当前终传比", "calib_fd", "")
        add("当前最高档齿比", "calib_gt", "")
        add("实测极速 km/h", "calib_v", "")
        add("实测极速时转速 rpm", "calib_rpm", "")
        ttk.Label(inner, text="(未到红线=功率极限; 到红线=档位极限; 填满4项启用)",
                  foreground="gray", font=("Microsoft YaHei UI", 8)).grid(
            row=row, column=0, columnspan=3, sticky="w", padx=6)
        row += 1
        add("目标极速 km/h (可选)", "top_speed_kmh", "")
        ttk.Label(inner, text="(留空自动估算; 填游戏内极速更准)",
                  foreground="gray", font=("Microsoft YaHei UI", 8)).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6)
        row += 1
        add("断油时速 km/h (可选)", "rev_limit_speed_kmh", "")
        ttk.Label(inner, text="(最高档在红线时的车速, 实测一次填入; 填了齿比最准)",
                  foreground="gray", font=("Microsoft YaHei UI", 8)).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6)
        row += 1
        add("最终传动比 (可选)", "final_drive", "")
        ttk.Label(inner, text="(留空自动算; 填你实测最快的值如 4.82)",
                  foreground="gray", font=("Microsoft YaHei UI", 8)).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6)
        row += 1
        ttk.Label(inner, text="齿比间距 (算法反推)", width=24).grid(row=row, column=0, sticky="w", padx=6)
        self.band_label = ttk.Label(inner, text="载入车辆后自动计算", width=20, foreground="gray")
        self.band_label.grid(row=row, column=1, sticky="w", padx=6)
        row += 1
        ttk.Label(inner, text="(优先扭矩曲线功率交叉法; 凸轮轴在部件区选择)",
                  foreground="gray", font=("Microsoft YaHei UI", 8)).grid(
            row=row, column=0, columnspan=3, sticky="w", padx=6)
        row += 1

        ttk.Label(inner, text="── 游戏内滑块范围 (可选, 从游戏调校界面读出) ──",
                  font=("Microsoft YaHei UI", 9, "bold")).grid(
            row=row, column=0, columnspan=3, sticky="w", padx=6, pady=(6, 2))
        row += 1
        self.range_vars = {}
        for label, key, dflt in [
            ("前弹簧 (kgf/mm)", "spring_f", (66.7, 333.3)),
            ("后弹簧 (kgf/mm)", "spring_r", (66.7, 333.3)),
            ("前车高 (cm)", "rh_f", (5.0, 25.0)),
            ("后车高 (cm)", "rh_r", (5.0, 25.0)),
            ("前防倾杆", "arb_f", (0, 100)),
            ("后防倾杆", "arb_r", (0, 100)),
            ("回弹阻尼", "reb", (1, 20)),
            ("压缩阻尼", "bmp", (1, 20)),
            ("前下压力", "aero_f", (0, 300)),
            ("后下压力", "aero_r", (0, 300)),
            ("终传比", "fd", (2.2, 6.0)),
        ]:
            f = ttk.Frame(inner)
            ttk.Label(f, text=label, width=15, anchor="w").pack(side="left")
            lo, hi = dflt
            v_lo = tk.StringVar(value=str(lo))
            v_hi = tk.StringVar(value=str(hi))
            e1 = ttk.Entry(f, textvariable=v_lo, width=6, justify="center")
            e1.pack(side="left", padx=(2, 0))
            ttk.Label(f, text="~", foreground="gray").pack(side="left", padx=1)
            e2 = ttk.Entry(f, textvariable=v_hi, width=6, justify="center")
            e2.pack(side="left", padx=(0, 2))
            f.grid(row=row, column=0, columnspan=3, sticky="w", padx=4, pady=2)
            self.range_vars[key] = (v_lo, v_hi)
            row += 1

        ttk.Label(inner, text="── 使用场景 ──", font=("Microsoft YaHei UI", 9, "bold")).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6, pady=(6, 2))
        row += 1
        add("赛道类型", "discipline", DEFAULTS["discipline"],
            combo=core.DISCIPLINES)
        add("季节", "season", DEFAULTS["season"], combo=core.SEASONS)

        ttk.Label(inner, text="── 调校风格 ──", font=("Microsoft YaHei UI", 9, "bold")).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=6, pady=(6, 2))
        row += 1
        ttk.Label(inner, text="转向风格 (-1稳定 ~ +1敏捷)", width=24).grid(row=row, column=0, sticky="w", padx=6)
        self.rot_var = tk.DoubleVar(value=0.6)
        ttk.Scale(inner, from_=-1.0, to=1.0, variable=self.rot_var, orient="horizontal").grid(
            row=row, column=1, sticky="ew", padx=6)
        self.rot_label = ttk.Label(inner, text="+0.60", width=6, foreground="gray")
        self.rot_label.grid(row=row, column=2, sticky="w")
        row += 1
        ttk.Label(inner, text="空力平衡 (-1抓地 ~ +1速度)", width=24).grid(row=row, column=0, sticky="w", padx=6)
        self.aero_var = tk.DoubleVar(value=-0.5)
        ttk.Scale(inner, from_=-1.0, to=1.0, variable=self.aero_var, orient="horizontal").grid(
            row=row, column=1, sticky="ew", padx=6)
        self.aero_label = ttk.Label(inner, text="-0.50", width=6, foreground="gray")
        self.aero_label.grid(row=row, column=2, sticky="w")
        row += 1
        ttk.Label(inner, text="(默认: 愿入弯 + 略转向过度 + 最大抓地)",
                  foreground="gray", font=("Microsoft YaHei UI", 8)).grid(
            row=row, column=0, columnspan=3, sticky="w", padx=6)
        row += 1

        self.rot_var.trace_add("write", lambda *a: self.rot_label.config(text=f"{self.rot_var.get():+.2f}"))
        self.aero_var.trace_add("write", lambda *a: self.aero_label.config(text=f"{self.aero_var.get():+.2f}"))

        # ── 滑杆键盘操控: ←/→ 步进 0.01, ↑/↓ 步进 0.1, PgUp/PgDn 0.5 ──
        def make_key_handler(var, label_widget):
            def handler(e):
                d = {"Left": -0.01, "Right": 0.01, "Down": -0.1, "Up": 0.1,
                     "Prior": -0.5, "Next": 0.5}.get(e.keysym)
                if d is not None:
                    v = max(-1.0, min(1.0, round(var.get() + d, 3)))
                    var.set(v)
                    label_widget.config(text=f"{v:+.2f}")
                return "break"
            return handler
        for var, lbl in ((self.rot_var, self.rot_label), (self.aero_var, self.aero_label)):
            h = make_key_handler(var, lbl)
            for k in ("Left", "Right", "Up", "Down", "Prior", "Next"):
                self.root.bind(f"<{k}>", h, add="+")

        # 车身类型 -> 自动估算轴距/轮距 (仅手动选择时; 载入车辆用 DB 真实值, 由 _suppress_body 保护)
        def on_body_change(*_a):
            if getattr(self, "_suppress_body", False):
                return
            est = BUCKET_EST.get(self.vars["body_type"].get())
            if est is None:
                est = BODY_TYPES.get(self.vars["body_type"].get())
            if est:
                if isinstance(est, dict):
                    for key, val in est.items():
                        self.vars[key].set(str(val))
                else:
                    wb, ft, rt = est
                    self.vars["wheelbase"].set(str(wb))
                    self.vars["front_track"].set(str(ft))
                    self.vars["rear_track"].set(str(rt))
        self.vars["body_type"].trace_add("write", on_body_change)
        on_body_change()

        btn_frame = ttk.Frame(inner)
        btn_frame.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(10, 4))
        ttk.Button(btn_frame, text="生成调校", command=self.generate).pack(side="left", padx=4)
        ttk.Button(btn_frame, text="复制结果", command=self.copy_result).pack(side="left", padx=4)

        # ── 右侧: 结果显示 ──
        right = ttk.Frame(main)
        main.add(right, weight=1)
        self.result = scrolledtext.ScrolledText(right, font=("Consolas", 10), wrap="none", state="disabled")
        self.result.pack(fill="both", expand=True)
        self.last_text = ""

        # ── 鼠标滚轮: 仅在左侧面板纵向滚动; 下拉菜单区域不干预 ──
        def on_mousewheel(event):
            w = self.result.winfo_containing(event.x_root, event.y_root)
            if w is not None:
                p = str(w).lower()
                if p.startswith(str(self.result).lower()):
                    return                      # 右侧结果区交给 ScrolledText
                if "combobox" in p or "toplevel" in p or "listbox" in p:
                    return                      # 下拉菜单/popdown 区域: 滚轮不干预
            self.canvas.yview_scroll(int(-event.delta / 120), "units")
            self.canvas.xview_moveto(0)         # 防御: 永不横向偏移
        self.root.bind_all("<MouseWheel>", on_mousewheel)

    # ── 车身类型自动判断 (启发式 -> 游戏 bucket 名, 实测校准后可精化) ──
    BODY_LEGACY_TO_BUCKET = {
        "紧凑型": "高性能掀背车",
        "轿车": "轿车",
        "跑车": "现代跑车",
        "超级跑车": "现代超级跑车",
        "SUV": "运动型多功能英雄车",
        "皮卡/越野": "皮卡和四轮驱动车",
    }

    def guess_body_type(self, wheelbase_mm, mass_kg):
        try:
            wb = float(wheelbase_mm); m = float(mass_kg)
        except (TypeError, ValueError):
            legacy = "跑车"
        else:
            if wb <= 2500:
                legacy = "跑车" if m <= 1600 else "紧凑型"
            elif wb <= 2900:
                legacy = "跑车" if m <= 1500 else "轿车"
            else:
                legacy = "SUV" if m >= 2300 else "轿车"
        return self.BODY_LEGACY_TO_BUCKET.get(legacy, legacy)

    def _guess_bucket(self, db, cid, car, body):
        """车身类型三级查找: ①实测映射(car_id) ②车系规则(MediaName 去年份, 同款车不同年份共享)
        ③启发式(轴距+车重)"""
        # ① 精确实测
        bt = (BUCKET_MAP.get(cid) or [None])[0]
        if bt:
            return bt
        # ② 车系规则: 实测过的车系中, 同款车其他年份继承 (已实测验证零冲突)
        try:
            import re as _re
            series = _re.sub(r"_\d{2}$", "", car["name"])
            if not getattr(self, "_bucket_series", None):
                self._bucket_series = {}
                for _cid, _names in BUCKET_MAP.items():
                    _r = db.conn.execute("SELECT MediaName FROM Data_Car WHERE Id=?", (_cid,)).fetchone()
                    if _r:
                        self._bucket_series.setdefault(_re.sub(r"_\d{2}$", "", _r[0]), _names)
            bt = (self._bucket_series.get(series) or [None])[0]
            if bt:
                return bt
        except Exception:
            pass
        # ③ 启发式
        return self.guess_body_type(body["wheelbase_mm"], car["mass_kg"])

    # ── 事件 ──
    def db_search(self):
        """搜索车辆数据库"""
        try:
            from fh6_db import Fh6DB
            db = Fh6DB(self.db_path_var.get().strip())
            kw = self.db_kw_var.get().strip() or "M4"
            cars = db.search(kw)
            self.db_list.delete(0, "end")
            if not cars:
                self.db_status.config(text=f"未找到 \"{kw}\"")
                return
            for cid, mname, gname in cars[:30]:
                self.db_list.insert("end", f"[{cid}] {gname}  ({mname})")
            self.db_status.config(text=f"找到 {len(cars)} 台, 显示前 30")
        except Exception as e:
            messagebox.showerror("数据库", f"无法读取数据库:\n{e}")

    def db_load(self):
        """载入选中车辆: 自动填充参数与滑块范围"""
        sel = self.db_list.curselection()
        if not sel:
            messagebox.showinfo("载入", "请先在列表中选择一辆车")
            return
        line = self.db_list.get(sel[0])
        cid = int(line.split("]")[0].strip("["))
        try:
            from fh6_db import Fh6DB
            db = Fh6DB(self.db_path_var.get().strip())
            car = db.load_car(cid)
            if not car:
                messagebox.showerror("载入", "车辆不存在")
                return
            # 显示游戏名 (car_names.json 映射)
            game_name = db.car_names.get(car["name"], car["name"])
            # 填充基础参数
            self.vars["name"].set(game_name)
            self.vars["mass_kg"].set(str(car["mass_kg"]))
            self.vars["power_kw"].set(str(car["power_kw"]))       # kW (游戏单位)
            self._base_hp = car["power_hp"]                        # 原厂马力 (部件增益计算基准)
            self.vars["torque_nm"].set(str(car["torque_nm"]))
            self.vars["weight_dist_front"].set(str(car["weight_dist_front"]))
            self.vars["drive"].set(car["drive"])
            self.vars["engine_pos"].set(car["engine_pos"])
            self.vars["aspiration"].set(car["aspiration"])
            self.vars["tire_width_f"].set(str(car["tire_width_f"]))
            self.vars["tire_width_r"].set(str(car["tire_width_r"]))
            self.vars["rim_diameter_f"].set(str(car["rim_diameter_f"]))
            self.vars["rim_diameter_r"].set(str(car["rim_diameter_r"]))
            # 实际轮胎直径 (DB 扁平比计算, 齿比关键!) 用后轮或前后均值
            td = car.get("tire_diameter_r") or car.get("tire_diameter_f")
            if td:
                self._tire_diameter = td
            # 记录扁平比 (驱动轮直径重算用)
            try:
                self._tire_aspect = 30.0 if car.get("tire_width_r", 0) > 280 else 35.0
            except Exception:
                self._tire_aspect = 35.0
            self.vars["gears"].set(str(car["gears"]))
            self.vars["redline_rpm"].set(str(car["redline_rpm"]))  # 含游戏断油 ×1.108
            # 极速留空: 由算法按改装后马力估算功率极限 (官方极速只是原厂参考)
            self.vars["top_speed_kmh"].set("")
            # 阻力系数 (极速估算用)
            if car.get("body_drag"):
                self._body_drag = car["body_drag"]
            # 空力 clamp
            self._aero_clamp_f = car["aero_clamp_f"]
            self._aero_clamp_r = car["aero_clamp_r"]
            # 滑块范围 (原厂等级)
            r = db.load_ranges(cid)
            def set_range(key, val):
                if key in self.range_vars and val:
                    self.range_vars[key][0].set(str(val[0]))
                    self.range_vars[key][1].set(str(val[1]))
            set_range("spring_f", r.get("spring_range_f"))
            set_range("spring_r", r.get("spring_range_r"))
            set_range("rh_f", r.get("rh_range_f"))
            set_range("rh_r", r.get("rh_range_r"))
            set_range("reb", r.get("damper_range"))
            set_range("bmp", r.get("damper_range"))
            set_range("arb_f", r.get("arb_range_f"))
            set_range("arb_r", r.get("arb_range_r"))
            aero = r.get("aero_phys")
            if aero:
                lo_f = min(aero["downforce"]); hi_f = max(aero["downforce"])
                set_range("aero_f", [round(lo_f), round(min(hi_f, car["aero_clamp_f"] or hi_f))])
                set_range("aero_r", [round(lo_f), round(min(hi_f, car["aero_clamp_r"] or hi_f))])
            # 差速器
            d = db.load_differential(cid)
            if d:
                self._db_diff = d
            # 车体 (原厂 + 套件; 全库 102 车有多车体, 如 C8 宽体 — 套件改变胎宽/轮距选项)
            self._db = db
            self._db_car_id = cid
            self._bodies = db.list_car_bodies(cid)
            if self._bodies:
                names = [("原厂" if b["is_stock"] else f"车体 L{b['level']}") for b in self._bodies]
                self.body_combo.config(values=names, state="readonly")
                self.body_var.set(names[0])
            else:
                self._bodies = []
                self.body_combo.config(values=["原厂"], state="disabled")
                self.body_var.set("原厂")
            self.apply_body()   # 按原厂车体填轴距/轮距 + 胎宽/轮距/轮毂升级选项
            # 车身类型自动: 实测映射 -> 车系规则 -> 启发式 (基于原厂车体数据)
            if getattr(self, "_body", None):
                bt = self._guess_bucket(db, cid, car, self._body)
                self._suppress_body = True
                self.vars["body_type"].set(bt)
                self._suppress_body = False
            # 弹簧显示系数 (每车实测表 + 车重拟合)
            self._spring_scale = r.get("spring_display_scale", 1.6667)
            # 前翼/尾翼 (独立下拉, 固定空力=不可调)
            self._aero_parts = db.load_body_parts(cid)
            for key, var, combo in (("前翼", self.aero_f_var, self.aero_f_combo),
                                    ("尾翼", self.aero_r_var, self.aero_r_combo)):
                items = self._aero_parts.get(key) or []
                if items:
                    names = ["无"] + [it["name"] + (" (可调)" if it["adjustable"] else " (固定)") for it in items]
                    combo.config(values=names, state="readonly")
                    var.set(names[0])
                else:
                    combo.config(values=["无"], state="readonly")
                    var.set("无")
            self.apply_aero_parts()
            # 引擎与部件
            self._engines = db.load_engine_swaps(cid)
            if self._engines:
                names = [e["name"] for e in self._engines]
                self.engine_combo.config(values=names, state="readonly")
                default = next((e["name"] for e in self._engines if e["is_stock"]), names[0])
                self.engine_var.set(default)
                # 原车传动 ID (变速箱/离合/差速器部件用)
                pc = db.conn.execute("SELECT PowertrainID FROM Data_Car WHERE Id=?", (cid,)).fetchone()
                for e in self._engines:
                    e["drivetrain_id"] = pc["PowertrainID"] if pc else None
                self.apply_engine()
            else:
                self._engines = []
                self.engine_combo.config(values=["无"], state="disabled")
            self.db_status.config(text=f"已载入 {car['name']} ({car['power_hp']:.0f} HP / {car['mass_kg']:.0f} kg / {car['drive']})")
            # 部件等级下拉
            pl = db.list_part_levels(cid)
            for key in self.part_level_vars:
                levels = pl.get(key) or []
                self.part_levels_data[key] = levels
                cb_var = self.part_level_vars[key]
                combo = self.part_level_combos[key]
                if levels:
                    names = [lv[2] for lv in levels]
                    combo.config(values=names, state="readonly")
                    # 默认选原厂
                    default = next((lv[2] for lv in levels if lv[1]), names[0])
                    cb_var.set(default)
                else:
                    combo.config(values=["无"], state="disabled")
                    cb_var.set("无")
            self.apply_part_level(None)
            messagebox.showinfo("载入", f"已载入 {car['name']}\n功率 {car['power_hp']:.0f} HP ({car['power_kw']:.0f} kW)\n"
                                          f"车重 {car['mass_kg']:.0f} kg | 红线 {car['redline_rpm']} rpm\n"
                                          f"原厂 PI: {car.get('pi', '?')}\n"
                                          f"注意: 改装后请更新马力/车重, 并按实际改装等级切换部件等级")
        except Exception as e:
            messagebox.showerror("载入", f"载入失败:\n{e}")

    def apply_part_level(self, changed_key=None):
        """按当前部件等级重新加载滑块范围"""
        if not getattr(self, "_db", None):
            return
        try:
            levels = {}
            for key in self.part_level_vars:
                sel = self.part_level_vars[key].get()
                for lv, st, name in self.part_levels_data.get(key, []):
                    if sel == name:
                        levels[key] = lv
                        break
            r = self._db.load_ranges(self._db_car_id, part_levels=levels)
            def set_range(key, val):
                if key in self.range_vars and val:
                    self.range_vars[key][0].set(str(round(val[0], 2)))
                    self.range_vars[key][1].set(str(round(val[1], 2)))
            set_range("spring_f", r.get("spring_range_f"))
            set_range("spring_r", r.get("spring_range_r"))
            set_range("rh_f", r.get("rh_range_f"))
            set_range("rh_r", r.get("rh_range_r"))
            set_range("reb", r.get("damper_range"))
            set_range("bmp", r.get("damper_range"))
            set_range("arb_f", r.get("arb_range_f"))
            set_range("arb_r", r.get("arb_range_r"))
            aero = r.get("aero_phys")
            car = self._db.load_car(self._db_car_id)
            if aero and car:
                lo = min(aero["downforce"]); hi = max(aero["downforce"])
                cf = car["aero_clamp_f"] or hi; cr = car["aero_clamp_r"] or hi
                set_range("aero_f", [round(lo), round(min(hi, cf))])
                set_range("aero_r", [round(lo), round(min(hi, cr))])
            # 差速器按等级
            d = self._db.load_differential(self._db_car_id)
            if d:
                self._db_diff = d
            parts = " ".join(f"{k}:{v}" for k, v in levels.items()) or "原厂"
            self.db_status.config(text=f"{self._db_car_id} 等级: {parts}")
        except Exception as e:
            messagebox.showerror("等级", f"应用等级失败:\n{e}")

    def apply_engine(self):
        """切换引擎: 刷新部件下拉 + 应用原厂部件"""
        if not getattr(self, "_db", None) or not getattr(self, "_engines", None):
            return
        sel = self.engine_var.get()
        for eng in self._engines:
            if eng["name"] == sel:
                self._engine = eng
                self._drivetrain_id = eng.get("drivetrain_id")
                # 部件下拉
                parts = self._db.load_engine_parts(eng["engine_id"], self._drivetrain_id)
                self._parts = parts
                for label in self.part_vars:
                    items = parts.get(label) or []
                    self.part_data[label] = items
                    cb = self.part_combos[label]
                    if items:
                        names = [it["name"] for it in items]
                        cb.config(values=names, state="readonly")
                        default = next((it["name"] for it in items if it["is_stock"]), names[0])
                        self.part_vars[label].set(default)
                    else:
                        cb.config(values=["无"], state="disabled")
                        self.part_vars[label].set("无")
                # 引擎质量/重量分布参考
                base_car = self._db.load_car(self._db_car_id)
                if base_car:
                    est_mass = base_car["mass_kg"] + eng["mass_diff"]
                    self.parts_status.config(
                        text=f"{eng['name']} | 质量参考 {est_mass:.0f}kg | 换引擎后请填游戏内实际马力")
                # 增压方式
                stock_boost, boost_opts = self._db.load_boost_options(eng["engine_id"])
                available = [n for n, ok in boost_opts if ok]
                self.boost_combo.config(values=available, state="readonly")
                self.boost_var.set(stock_boost if stock_boost in available else (available[0] if available else "自然吸气"))
                self.apply_boost()
                self.apply_all_parts()
                break

    def apply_body(self, *_):
        """按选中车体刷新: 轴距/轮距 (宽体套件轮距不同) + 胎宽/轮距/轮毂升级选项"""
        if not getattr(self, "_db", None) or not getattr(self, "_bodies", None):
            return
        sel = self.body_var.get()
        item = next((b for b in self._bodies
                     if ("原厂" if b["is_stock"] else f"车体 L{b['level']}") == sel), None)
        if item is None:
            return
        bid = item["car_body_id"]
        # 轴距/轮距 (宽体 Data_CarBody 轮距更宽, 如 C8 宽体 1.91m -> 2.075m/2.145m)
        body = self._db.load_body(self._db_car_id, bid)
        if body:
            self._body = body
            self._suppress_body = True
            self.vars["wheelbase"].set(str(body["wheelbase_mm"]))
            self.vars["front_track"].set(str(body["front_track_mm"]))
            self.vars["rear_track"].set(str(body["rear_track_mm"]))
            self._suppress_body = False
        # 升级选项 (宽体胎宽 7 档 vs 原厂 4 档)
        body_up = self._db.load_body_upgrades(self._db_car_id, bid)
        self._body_upgrades = body_up
        for key in ("前轮距", "后轮距", "前胎宽", "后胎宽", "前轮毂", "后轮毂"):
            items = body_up.get(key) or []
            self.body_up_vars[key] = items
            cb = self.body_up_combos[key]
            if items:
                names = [it["name"] for it in items]
                cb.config(values=names, state="readonly")
                default = next((it["name"] for it in items if it["is_stock"]), names[0])
                self.body_up_selected[key].set(default)
            else:
                cb.config(values=["无"], state="disabled")
                self.body_up_selected[key].set("无")
        self.apply_body_upgrades()

    def apply_body_upgrades(self):
        """应用车身升级: 轮距/胎宽/轮毂 → 填对应输入框 + 重算驱动轮直径"""
        if not getattr(self, "_body", None):
            return
        # 轮距: 基础 + 升级间距
        for key, track_key, base in (("前轮距", "front_track", self._body["front_track_mm"]),
                                     ("后轮距", "rear_track", self._body["rear_track_mm"])):
            for it in self.body_up_vars.get(key, []):
                if it["name"] == self.body_up_selected[key].get():
                    self.vars[track_key].set(str(round(base + it["value"] * 1000, 1)))
                    break
        # 胎宽
        for key, tire_key in (("前胎宽", "tire_width_f"), ("后胎宽", "tire_width_r")):
            for it in self.body_up_vars.get(key, []):
                if it["name"] == self.body_up_selected[key].get() and it.get("value"):
                    self.vars[tire_key].set(str(int(it["value"])))
                    break
        # 轮毂: 更新轮辋 + 重算驱动轮直径 (轮毂 + 2×胎宽×扁平比/100)
        for key, rim_key, tire_key in (("前轮毂", "rim_diameter_f", "tire_width_f"),
                                       ("后轮毂", "rim_diameter_r", "tire_width_r")):
            for it in self.body_up_vars.get(key, []):
                if it["name"] == self.body_up_selected[key].get() and it.get("value"):
                    self.vars[rim_key].set(str(int(it["value"])))
                    break
        self._recalc_tire_diameter()

    def _recalc_tire_diameter(self):
        """按当前轮毂+胎宽+扁平比重算驱动轮直径 (自动, 无需手填)"""
        try:
            rim = float(self.vars["rim_diameter_r"].get())
            width = float(self.vars["tire_width_r"].get())
            aspect = getattr(self, "_tire_aspect", 35.0)
            dia = (rim * 25.4 + 2 * width * aspect / 100.0) / 25.4
            self._tire_diameter = round(dia, 1)
        except (ValueError, KeyError):
            pass

    def apply_boost(self):
        """增压方式互斥: 选中类型启用, 其他增压类型置灰"""
        if not getattr(self, "_parts", None):
            return
        boost_map = {"自然吸气": None, "单涡轮": "单涡轮", "双涡轮": "双涡轮",
                     "四涡轮": "四涡轮", "机械增压": "机械增压", "离心增压": "离心增压"}
        active = boost_map.get(self.boost_var.get())
        for label in ("单涡轮", "双涡轮", "四涡轮", "机械增压", "离心增压"):
            items = self.part_data.get(label) or []
            cb = self.part_combos[label]
            if active == label:
                if items:
                    cb.config(state="readonly")
                else:
                    cb.config(state="disabled")
                    self.part_vars[label].set("无")
            else:
                # 非选中增压类型: 置灰 (游戏内互斥)
                cb.config(state="disabled")
                if items:
                    self.part_vars[label].set("无")

    def apply_aero_parts(self):
        """前翼/尾翼选择: 设置可调标志 + 空力范围"""
        if not getattr(self, "_aero_parts", None):
            return
        for key, var, flag in (("前翼", self.aero_f_var, "has_front_aero"),
                               ("尾翼", self.aero_r_var, "has_rear_aero")):
            sel = var.get().replace(" (可调)", "").replace(" (固定)", "")
            adjustable = sel != "无"
            setattr(self, "_" + flag, adjustable)
            # 同步空力范围
            for it in self._aero_parts.get(key, []):
                if it["name"] == sel and adjustable:
                    lo, hi = it["downforce"]
                    rk = "aero_f" if key == "前翼" else "aero_r"
                    if rk in self.range_vars:
                        self.range_vars[rk][0].set(str(int(lo)))
                        self.range_vars[rk][1].set(str(int(hi)))
                    break

    def apply_part(self, changed_key=None):
        """应用当前全部部件选择 (凸轮轴曲线/红线、变速箱档位、缩放参考)"""
        self.apply_all_parts()

    def apply_all_parts(self):
        """汇总应用所有部件: 曲线/红线/档位/马力缩放参考"""
        if not getattr(self, "_parts", None):
            return
        # 凸轮轴: 曲线 + 红线 (优先)
        for it in self.part_data.get("凸轮轴", []):
            if it["name"] == self.part_vars["凸轮轴"].get():
                if it.get("redline"):
                    self.vars["redline_rpm"].set(str(int(it["redline"] * 1.108)))
                if it.get("curve_id"):
                    curve = self._db.load_curve_by_id(it["curve_id"], it.get("curve_max_rpm") or 7500)
                    if curve:
                        self._torque_curve = curve
                        self.band_label.config(text=f"曲线 {curve[0]}rpm")
                break
        # 变速箱: 档位数
        for it in self.part_data.get("变速箱", []):
            if it["name"] == self.part_vars["变速箱"].get() and it.get("gears"):
                self.vars["gears"].set(str(int(it["gears"])))
                break
        # 马力缩放参考
        scale = 1.0
        for label, var in self.part_vars.items():
            if label == "凸轮轴" or label == "变速箱" or var.get() in ("无", "原厂"):
                continue
            for it in self.part_data.get(label, []):
                if it["name"] == var.get() and it.get("scale") and it["scale"] > 0:
                    scale *= it["scale"]
                    break
        # 马力自动计算: 原厂马力 × 部件增益 (写入输入框, 可手动改)
        base_hp = getattr(self, "_base_hp", None)
        if base_hp:
            self.vars["power_kw"].set(str(int(base_hp * scale / 1.341)))

    def _get_float(self, key, label):
        v = self.vars[key].get().strip()
        if not v:
            return None
        try:
            return float(v)
        except ValueError:
            messagebox.showerror("输入错误", f"{label} 必须是数字")
            raise

    def generate(self):
        try:
            c = {}
            c["name"] = self.vars["name"].get().strip() or "My Car"
            c["bucket_name"] = self.vars["body_type"].get()   # 游戏车身类型 (CarBuckets.str)
            c["mass_kg"] = self._get_float("mass_kg", "车重")
            kw = self._get_float("power_kw", "马力")
            c["power_hp"] = round(kw * KW_TO_HP, 1)          # kW → HP
            c["torque_nm"] = self._get_float("torque_nm", "扭矩")
            wd = self._get_float("weight_dist_front", "前轴重量比")
            if wd is not None:
                if not (0 < wd < 100):
                    messagebox.showerror("输入错误", "前轴重量比需在 0-100 之间")
                    return
                c["weight_dist_front"] = wd
            c["drive"] = self.vars["drive"].get()
            c["engine_pos"] = self.vars["engine_pos"].get()
            c["aspiration"] = self.vars["aspiration"].get()
            c["tire_width_f"] = self._get_float("tire_width_f", "前胎宽")
            c["tire_width_r"] = self._get_float("tire_width_r", "后胎宽")
            c["tire_type"] = self.vars["tire_type"].get()
            c["rim_diameter_f"] = self._get_float("rim_diameter_f", "前轮辋直径")
            c["rim_diameter_r"] = self._get_float("rim_diameter_r", "后轮辋直径")
            c["gears"] = int(self._get_float("gears", "档位数"))
            c["redline_rpm"] = self._get_float("redline_rpm", "红线转速")
            # 轴距/轮距: 留空则用车身类型估算值 (已在界面预填) 或默认值
            c["wheelbase"] = self._get_float("wheelbase", "轴距") or DEFAULTS["wheelbase"]
            c["front_track"] = self._get_float("front_track", "前轮距") or DEFAULTS["front_track"]
            c["rear_track"] = self._get_float("rear_track", "后轮距") or DEFAULTS["rear_track"]
            c["discipline"] = self.vars["discipline"].get()
            c["season"] = self.vars["season"].get()
            # 目标极速 (可选)
            ts = self._get_float("top_speed_kmh", "目标极速")
            if ts is not None:
                c["top_speed_kmh"] = ts
            # 断油时速 (可选, 最高档红线=断油时速时加速最快)
            rls = self._get_float("rev_limit_speed_kmh", "断油时速")
            if rls is not None:
                c["rev_limit_speed_kmh"] = rls
            # 实测校准 (4 项全填才启用): 反推功率极限, 最高档红线=功率极限
            cf, cg, cv, cr = (self._get_float("calib_fd", "当前终传比"),
                              self._get_float("calib_gt", "当前最高档齿比"),
                              self._get_float("calib_v", "实测极速"),
                              self._get_float("calib_rpm", "实测转速"))
            if all(x is not None for x in (cf, cg, cv)):
                c["calib"] = {"fd_now": cf, "gear_top_now": cg, "v_actual": cv,
                               "rpm_actual": cr or 0}
            # 终传比 (可选, 用户实测值优先)
            fd_u = self._get_float("final_drive", "最终传动比")
            if fd_u is not None:
                c["final_drive"] = fd_u
            # 驱动轮直径 (可选)
            # 驱动轮直径 (算法/数据库自动)
            td = getattr(self, "_tire_diameter", None)
            if td:
                c["driven_wheel_diameter"] = td
            # 前翼/尾翼可调标志 (固定空力 = 游戏内不可调 = 输出 0)
            c["has_front_aero"] = bool(getattr(self, "_has_front_aero", False))
            c["has_rear_aero"] = bool(getattr(self, "_has_rear_aero", False))
            c["suspension"] = "Standard"   # 悬挂类型下拉已取消 (越野悬挂由部件区选择)
            # 数据库加载的空力 clamp / 差速器参数
            if getattr(self, "_aero_clamp_f", 0):
                c["aero_clamp_f"] = self._aero_clamp_f
                c["aero_clamp_r"] = self._aero_clamp_r
            if getattr(self, "_db_diff", None):
                c.update(self._db_diff)
            # 游戏内滑块范围 (可选)
            rv = self.range_vars
            def rng(key):
                lo = rv[key][0].get().strip()
                hi = rv[key][1].get().strip()
                if lo and hi:
                    return (float(lo), float(hi))
                return None
            sr_f = rng("spring_f") or DEFAULTS["spring_range_f"]
            sr_r = rng("spring_r") or DEFAULTS["spring_range_r"]
            rh_f = rng("rh_f") or DEFAULTS["rh_range_f"]
            rh_r = rng("rh_r") or DEFAULTS["rh_range_r"]
            ar_f = rng("arb_f") or DEFAULTS["arb_range_f"]
            ar_r = rng("arb_r") or DEFAULTS["arb_range_r"]
            fd_r = rng("fd") or core.RANGE["final_drive"]
            reb_r = rng("reb") or core.RANGE["damper"]
            bmp_r = rng("bmp") or core.RANGE["damper"]
            ae_f = rng("aero_f") or core.RANGE["aero"]
            ae_r = rng("aero_r") or core.RANGE["aero"]
            c["spring_range_f"], c["spring_range_r"] = sr_f, sr_r
            # 弹簧显示系数 (每车不同, 用户实测表 + 车重拟合)
            c["spring_display_scale"] = getattr(self, "_spring_scale", 1.6667)
            c["rh_range_f"], c["rh_range_r"] = rh_f, rh_r
            c["arb_range_f"], c["arb_range_r"] = ar_f, ar_r
            c["damper_range"] = (min(reb_r[0], bmp_r[0]), max(reb_r[1], bmp_r[1]))
            c["aero_range_f"] = ae_f
            c["aero_range_r"] = ae_r
            c["fd_range"] = fd_r
            # 扭矩曲线 (齿比间距由算法反推)
            if getattr(self, "_torque_curve", None):
                c["torque_curve"] = (self._torque_curve[0], self._torque_curve[1])
            else:
                c.pop("torque_curve", None)
            # 阻力系数 (极速估算)
            if getattr(self, "_body_drag", 0):
                c["body_drag"] = self._body_drag
            rot = round(self.rot_var.get(), 2)
            aero = round(self.aero_var.get(), 2)

            tune, full_car = generate_tune(c, rot=rot, aero_bal=aero)
            # 显示算法反推的 band
            self.band_label.config(text=f"band={tune['传动']['齿比间距']:.2f}")
            self.last_text = format_tune(tune, full_car)
            self.result.config(state="normal")
            self.result.delete("1.0", "end")
            self.result.insert("1.0", self.last_text)
            self.result.config(state="disabled")
        except ValueError:
            pass  # 已在 _get_float 提示

    def copy_result(self):
        if self.last_text:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.last_text)
            messagebox.showinfo("复制", "调校结果已复制到剪贴板")

def main():
    root = tk.Tk()
    try:
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
    except Exception:
        pass
    TunerApp(root)
    root.mainloop()

if __name__ == "__main__":
    main()
