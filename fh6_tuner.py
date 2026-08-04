# -*- coding: utf-8 -*-
"""
fh6_tuner.py — Forza Horizon 6 车辆调校生成器 (Python 版)

移植自开源项目 ForzaHorizon6TuneMaster (github.com/saffd96/ForzaHorizon6TuneMaster)
的调校算法，针对 FH6 游戏内调校滑块的参数范围。

用法:
    python fh6_tuner.py                  # 交互式输入车辆参数
    python fh6_tuner.py --json car.json  # 从 JSON 读取车辆参数
    python fh6_tuner.py --json car.json --save tune_out.json --rotation 0.4 --aero-balance -0.5

风格参数:
    --rotation <值>    驾驶风格: -1(稳定/转向不足) ~ +1(敏捷/愿入弯)，默认 0.4
    --aero-balance <值> 空力取向: -1(最大下压力/抓地) ~ +1(低阻力/极速)，默认 -0.5

输出: 终端完整调校表(中文说明) + 可选 JSON 存档
"""
import argparse
import json
import math
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ── 物理常量与经验基准 (来自 PhysicsConstants.cs) ──────────────────────────
NMM_TO_NM = 1000.0          # N/mm -> N/m
NMM_TO_LBSIN = 5.710        # N/mm -> lb/in
PSI_TO_BAR = 0.0689476
BAR_TO_PSI = 14.5038
GRAVITY = 9.81
AIR_DENSITY = 1.225
HP_TO_WATT = 745.7
INCH_TO_M = 0.0254
MS_TO_KMH = 3.6
PTW_REF = 0.25              # 功率重量比参考值 HP/kg
REF_MASS = 1500.0           # 参考车重 kg
REV_LIMIT_FRACTION = 0.95
SPRING_DISPLAY_SCALE = 1.6667   # 游戏弹簧显示 = DB N/mm × 5/3 (实测: DB 40-200 → 游戏 66.7-333)
TARGET_SPEED_CAP = 700.0

# ── 游戏内滑块范围 (来自 TuningConstraints.cs) ─────────────────────────────
RANGE = {
    "tire_pressure": (1.0, 3.8),     # bar
    "camber": (-5.0, 0.0),           # 度 (游戏内实际 -5~+5, 调校只用到负)
    "toe": (-1.0, 1.0),              # 度
    "caster": (0.0, 7.0),            # 度 (游戏内 0-7)
    "arb": (0.0, 100.0),             # 防倾杆 (无 DB 范围时按 0-100)
    "spring": (40.0, 200.0),         # N/mm 内部值 (游戏显示 = ×5/3 kgf/mm 标签)
    "ride_height": (50.0, 250.0),    # mm (默认范围; 可在 JSON 覆盖)
    "damper": (1.0, 20.0),           # rebound/bump (用户实测游戏内 1-20 不分前后)
    "aero": (0.0, 300.0),            # kg 下压力 (无 DB clamp 时)
    "brake_balance": (30.0, 70.0),   # %
    "brake_pressure": (50.0, 200.0), # %
    "diff": (0.0, 100.0),            # %
    "center_bias": (30.0, 85.0),     # % 后轴占比
    "final_drive": (2.2, 6.0),
}

def clamp(v, lo, hi):
    return max(lo, min(hi, v))

# ── 车辆数据模型 ────────────────────────────────────────────────────────────
DEFAULTS = {
    "name": "My Car",
    "mass_kg": 1500.0,
    "weight_dist_front": None,     # None = 按引擎位置推断
    "power_hp": 600.0,
    "torque_nm": 650.0,
    "drive": "RWD",                # RWD/FWD/AWD
    "engine_pos": "Front",         # Front/Mid/Rear
    "aspiration": "Natural",       # Natural/SingleTurbo/TwinTurbo/Supercharged/ Electric
    "anti_lag": False,
    "tire_width_f": 265.0,         # mm
    "tire_width_r": 295.0,
    "tire_type": "Sport",          # Street/Sport/SemiSlick/Slick/Rally/Offroad
    "rim_diameter_f": 19.0,        # 英寸
    "rim_diameter_r": 19.0,
    "suspension": "Standard",      # Standard/Race/Offroad
    "has_front_arb": True,
    "has_rear_arb": True,
    "has_front_aero": True,
    "has_rear_aero": True,
    "front_track": 1600.0,         # mm 轮距
    "rear_track": 1600.0,
    "wheelbase": 2700.0,           # mm
    "gears": 6,
    "redline_rpm": 7500.0,
    "top_speed_kmh": None,         # None = 自动估算
    "driven_wheel_diameter": None, # 英寸, None = 按后轮轮径
    "discipline": "Road",          # Road/Street/Touge/Rally/CrossCountry/Drag/Drift
    "season": "Summer",            # Summer/Autumn/Spring/Winter
    # 范围覆盖 (可选, 无 DB 数据时按游戏内典型值)
    "spring_range_f": [66.7, 333.3],   # 游戏显示值 (= DB N/mm × 5/3)
    "spring_range_r": [66.7, 333.3],
    "rh_range_f": [5.0, 25.0],   # cm (游戏内车身高度显示单位)
    "rh_range_r": [5.0, 25.0],
    "arb_range_f": [0.0, 100.0],
    "arb_range_r": [0.0, 100.0],
    "static_camber_f": -0.3,
    "static_camber_r": -0.35,
    "static_toe_f": 0.0,
    "static_toe_r": 0.0,
    "caster_default": 6.0,
    "diff_rear_accel_max": 100.0,  # 差速器物理上限 (0-1 比例)
    "diff_rear_decel_max": 100.0,
    "diff_front_accel_max": 100.0,
    "diff_front_decel_max": 100.0,
    "rear_torque_split": 0.50,     # AWD 中央默认后轴占比
}

DISCIPLINES = ["Road", "Street", "Touge", "Rally", "CrossCountry", "Drag", "Drift"]
SEASONS = ["Summer", "Autumn", "Spring", "Winter"]

# ── 工具函数 ────────────────────────────────────────────────────────────────
def effective_wt_dist(c):
    if c["weight_dist_front"] is not None:
        return c["weight_dist_front"]
    return {"Front": 55.0, "Mid": 48.0, "Rear": 40.0}.get(c["engine_pos"], 50.0)

def season_grip_factor(s):
    return {"Winter": 0.85, "Autumn": 0.95, "Spring": 1.00}.get(s, 1.05)

def season_mul(s, floor, span):
    return floor + season_grip_factor(s) * span

def power_delivery_factors(c):
    """动力输出特性 -> (差速器, 弹簧, 阻尼) 因子"""
    pt = c.get("powertrain", "ICE")
    if pt == "Electric":
        return (1.20, 1.08, 1.06)
    asp = c["aspiration"]
    table = {
        "SingleTurbo": (1.12 if c["anti_lag"] else 1.10, 1.05, 1.04 if not c["anti_lag"] else 1.05),
        "TwinTurbo": (1.09 if c["anti_lag"] else 1.07, 1.04, 1.03),
        "Supercharged": (1.05, 1.03, 1.03),
        "Centrifugal": (1.03, 1.02, 1.01),
        "Electric": (1.20, 1.08, 1.06),
    }
    d, s, dmpr = table.get(asp, (1.00, 1.00, 1.00))
    if pt == "Hybrid":
        d = 1.0 + (d - 1.0) * 0.60
        s = 1.0 + (s - 1.0) * 0.60
        dmpr = 1.0 + (dmpr - 1.0) * 0.60
    return (d, s, dmpr)

def rolling_resistance(tire_type):
    return {"Slick": 0.004, "SemiSlick": 0.005, "Sport": 0.005, "Street": 0.006,
            "Stock": 0.007, "Rally": 0.008, "Winter": 0.009, "Offroad": 0.011,
            "Drag": 0.005}.get(tire_type, 0.006)

# 轮胎类型 -> 横向摩擦因子 (对应 DB TorqueFreeLatFrictionScale 相对基准 1.46)
TIRE_GRIP_FACTOR = {
    "Slick": 1.06, "SemiSlick": 1.04, "Sport": 1.00, "Street": 0.96,
    "Rally": 0.88, "Offroad": 0.82, "Winter": 0.78, "Drag": 0.92, "Stock": 0.92,
}

def estimate_grip_g(c, rot=0.6, camber_f=-0.9, camber_r=-0.5):
    """整体抓地模型: 估算最大横向 G (牵一发而动全身的核心)
    G = Traction_Road(车体基准) × 轮胎摩擦 × 胎宽 × 外倾角 × 载荷转移平衡 × 下压力
    """
    g_base = c.get("traction_road", 0.7) * TIRE_GRIP_FACTOR.get(c.get("tire_type", "Sport"), 1.0)
    # 胎宽: 越宽抓地越好但载荷分布更平 (DB WidthAffectFrictionScale 0.85-1.05)
    avg_w = (c.get("tire_width_f", 260) + c.get("tire_width_r", 260)) / 2.0
    width_f = 1.0 - max(0.0, (avg_w - 240.0)) * 0.0005   # 240mm 基准, 越宽增益递减
    # 外倾角: 最优区间 -1.0~-1.5 前 / -0.5~-1.0 后, 偏离则抓地下降
    cam_f_opt = 1.0 - min(0.10, abs(camber_f + 1.2) * 0.06)
    cam_r_opt = 1.0 - min(0.10, abs(camber_r + 0.7) * 0.06)
    # 载荷转移平衡: 前后轴同时达峰值时最优; rotation 表达前后刚度分配
    # (前软后硬=愿入弯但后轴易甩; 前后均衡=最大综合抓地)
    balance = 1.0 - abs(rot - 0.4) * 0.10   # rotation 0.4 附近综合抓地最优
    # 下压力: 前后下压力增加抓地 (kg 下压力 -> 摩擦收益)
    aero = (c.get("aero_f", 0) + c.get("aero_r", 0))
    aero_gain = 1.0 + min(0.25, aero / 1500.0)
    g = g_base * width_f * cam_f_opt * cam_r_opt * balance * aero_gain
    # 前轴载荷占比 (参考输出): 静态 + 制动纵向转移
    wd_f = effective_wt_dist(c) / 100.0
    wb_m = max(c.get("wheelbase", 2700), 1500) / 1000.0
    transfer_long = min(0.30, 1.0 * 0.55 / max(wb_m, 1.2))
    front_share = wd_f + transfer_long * (1.0 - rot * 0.2)
    return round(g, 2), round(front_share, 2)

def estimate_top_speed_kmh(c):
    """估算有效极速: 功率 vs 阻力 (车身 + 空力 + 滚阻)
    优先用扭矩曲线积分求峰值功率 (更准), 否则用马力输入"""
    # CdA: 优先 DB 阻力字段换算, 否则默认 0.62
    cdA = c.get("cdA") or (0.55 + (c.get("body_drag") or 150) / 3000.0)
    cdA = max(cdA, 0.30)
    # 下压力增加阻力但远小于原系数: 300kg 下压力约 +0.12 m² (现实赛车量级)
    aero = (c.get("aero_f") or 0) + (c.get("aero_r") or 0)
    cdATotal = max(cdA + aero * 0.0004, 0.3)
    crr = rolling_resistance(c["tire_type"])
    mass = c["mass_kg"]

    # 扭矩曲线 -> 峰值功率 (P = T × ω); 改装后马力输入更大时优先马力
    power_w = c["power_hp"] * HP_TO_WATT
    tc = c.get("torque_curve")
    if tc and len(tc) == 2 and tc[0] > 0 and tc[1]:
        max_rpm, curve = tc
        peak_power = 0.0
        for i, tq in enumerate(curve):
            rpm = max_rpm * i / (len(curve) - 1)
            p = tq * rpm * 2 * math.pi / 60.0
            if p > peak_power:
                peak_power = p
        if peak_power > 0:
            power_w = max(power_w, peak_power)   # 原厂曲线 vs 改装后马力, 取大者

    f_rr = crr * mass * GRAVITY
    v = (power_w / (0.5 * AIR_DENSITY * cdATotal)) ** (1.0 / 3.0)
    for _ in range(15):
        fv = 0.5 * AIR_DENSITY * cdATotal * v ** 3 + f_rr * v - power_w
        dv = 1.5 * AIR_DENSITY * cdATotal * v * v + f_rr
        if abs(dv) < 1e-10:
            break
        step = fv / dv
        v = max(v - step, 1.0)
        if abs(step) < 1e-4:
            break
    return clamp(round(v * MS_TO_KMH), 60.0, TARGET_SPEED_CAP)

# ── 计算器 (移植自 C# 源码) ────────────────────────────────────────────────
def calc_aero(c, rot, aero_bal):
    """下压力: 按赛道类型 + 驱动形式的基础比例, 风格调整"""
    f_frac, r_frac = {
        "Drag": (0.00, 0.10), "Drift": (0.05, 0.15), "Rally": (0.10, 0.25),
        "CrossCountry": (0.05, 0.15), "Touge": (0.70, 0.90), "Street": (0.50, 0.70),
    }.get(c["discipline"], {
        "RWD": (0.45, 0.80), "FWD": (0.70, 0.55), "AWD": (0.60, 0.70),
    }.get(c["drive"], (0.60, 0.70)))

    # AeroBalance: -1 抓地(往上压力方向) ~ +1 速度(往下压力方向)
    if aero_bal != 0.0:
        r_frac = clamp(r_frac - aero_bal * 0.35, 0.0, 1.0)
        f_frac = clamp(f_frac - aero_bal * 0.35, 0.0, 1.0)

    lo_f, hi_f = c.get("aero_range_f", RANGE["aero"])
    lo_r, hi_r = c.get("aero_range_r", RANGE["aero"])
    # aero_clamp(数据库车辆物理上限)只在未指定范围时作为上限; 用户填的范围优先
    if "aero_range_f" not in c and c.get("aero_clamp_f"):
        hi_f = min(hi_f, c["aero_clamp_f"])
    if "aero_range_r" not in c and c.get("aero_clamp_r"):
        hi_r = min(hi_r, c["aero_clamp_r"])

    aero_f = round(clamp(lo_f + (hi_f - lo_f) * f_frac, lo_f, hi_f))
    aero_r = round(clamp(lo_r + (hi_r - lo_r) * r_frac, lo_r, hi_r))
    return aero_f if c["has_front_aero"] else 0, aero_r if c["has_rear_aero"] else 0

def calc_tire_pressure(c, rot):
    """胎压: 基准(默认 30psi) + 车重补偿 + 胎宽补偿 + 赛道 + 季节 + 风格"""
    base_f = base_r = 30.0 * PSI_TO_BAR
    mass_adj = (c["mass_kg"] - 1400.0) / 1000.0 * 0.35
    wd_f = effective_wt_dist(c) / 100.0
    bar_f = base_f + mass_adj * wd_f
    bar_r = base_r + mass_adj * (1.0 - wd_f)
    bar_f += math.tanh((275 - c["tire_width_f"]) / 100.0) * 0.20
    bar_r += math.tanh((275 - c["tire_width_r"]) / 100.0) * 0.20

    disc = {"Drag": (0.35, -0.10), "Drift": (-0.45, -0.45), "Rally": (-0.04, -0.04),
            "CrossCountry": (-0.04, -0.04), "Touge": (-0.10, -0.08),
            "Street": (0.0, 0.04)}.get(c["discipline"], (0.0, 0.0))
    bar_f += disc[0]; bar_r += disc[1]

    season_p = {"Winter": 0.04, "Spring": 0.02, "Autumn": -0.02, "Summer": -0.08}.get(c["season"], 0.0)
    bar_f += season_p; bar_r += season_p

    # 风格: +1 敏捷 -> 前胎压升/后胎压降 (前抓地增, 后抓地减 -> 更愿入弯)
    bar_f += rot * 0.12
    bar_r -= rot * 0.12

    lo, hi = RANGE["tire_pressure"]
    return round(clamp(bar_f, lo, hi), 1), round(clamp(bar_r, lo, hi), 1)   # 游戏内 1 位小数

def calc_camber(c, rot, aero_f, aero_r):
    """外倾角: 静态值 + 赛道基准 + 空力 + 动力 + 引擎位 + 重量分布 + 风格"""
    base_f, base_r = {
        "Drag": (-0.1, 0.0), "Drift": (-2.0, -0.6), "Rally": (-0.4, -0.3),
        "CrossCountry": (-0.3, -0.3), "Touge": (-0.7, -0.4),
    }.get(c["discipline"], (-0.4, -0.2))

    static_f = c.get("static_camber_f", -0.3)
    static_r = c.get("static_camber_r", -0.35)

    aero_adj = -math.tanh((aero_f + aero_r) / 250.0) * 0.06
    ptw = c["power_hp"] / max(c["mass_kg"], 1.0)
    power_adj = -min(0.2, max(0.0, ptw - PTW_REF) * 0.15)

    cam_f = static_f + base_f + aero_adj
    cam_r = static_r + base_r + aero_adj
    if c["drive"] == "FWD":
        cam_f += power_adj
    elif c["drive"] == "RWD":
        cam_r += power_adj
    else:
        cam_f += power_adj * 0.5
        cam_r += power_adj * 0.5

    eng = {"Front": -0.15, "Rear": 0.10}.get(c["engine_pos"], 0.0)
    cam_f += eng
    cam_r -= eng * 0.5

    wd = effective_wt_dist(c) / 100.0 - 0.5
    cam_f += wd * 0.10
    cam_r -= wd * 0.10

    # 风格: +1 敏捷 -> 前更负(抓地), 后少负(减后抓地 -> 愿入弯)
    cam_f -= rot * 0.08
    cam_r += rot * 0.08

    # 收敛: 用户实测 -0.9/-0.5 时胎温差才可控在 10°C 左右, 故封顶 -1.3°/-1.0°
    cam_f = max(cam_f, -1.3)
    cam_r = max(cam_r, -1.0)

    lo, hi = RANGE["camber"]
    return round(clamp(cam_f, lo, hi), 1), round(clamp(cam_r, lo, hi), 1)

def calc_toe(c, rot, top_speed):
    """前束角: 前 toe-out(响应) 后 toe-in(稳定), 风格与极速修正"""
    base_f, base_r = {
        "Drag": (0.00, 0.00), "Drift": (-0.80, 0.20), "Rally": (-0.25, 0.15),
        "CrossCountry": (-0.15, 0.20), "Touge": (-0.15, 0.12), "Street": (-0.12, 0.12),
    }.get(c["discipline"], (-0.10, 0.10))

    if c["drive"] == "RWD":
        base_r += 0.05; base_f -= 0.02
    elif c["drive"] == "FWD":
        base_f -= 0.05; base_r += 0.02

    speed_factor = clamp((top_speed - 120.0) / 250.0, 0, 1)
    toe_f = c.get("static_toe_f", 0.0) + base_f * (1.0 - speed_factor * 0.25)
    toe_r = c.get("static_toe_r", 0.0) + base_r * (1.0 - speed_factor * 0.15)

    toe_f -= rot * 0.06
    toe_r -= rot * 0.06

    lo, hi = RANGE["toe"]
    return round(clamp(toe_f, lo, hi), 1), round(clamp(toe_r, lo, hi), 1)   # 游戏内 1 位小数

def calc_caster(c, rot, top_speed):
    """主销后倾角: 车重 + 赛道 + 极速 + 风格"""
    caster = c.get("caster_default", 6.0)
    caster += (c["mass_kg"] - REF_MASS) / 1000.0 * 0.3
    caster += {"Drag": -0.3, "Drift": 0.8, "Rally": -0.4, "CrossCountry": -0.5, "Touge": 0.4}.get(c["discipline"], 0.0)
    caster += clamp((top_speed - 200.0) / 200.0, 0, 1) * 0.4
    caster -= rot * 0.3
    lo, hi = RANGE["caster"]
    return round(clamp(caster, lo, hi), 1)

def target_natural_frequency(c):
    """目标固有频率 (Hz): 按赛道 + 驱动"""
    d = c["discipline"]
    if d == "Drag":
        return (2.8, 1.5 if c["drive"] == "RWD" else 1.6)
    if d == "Drift":
        return (2.4, 2.0)
    if d == "Rally":
        return (2.3, 2.1)
    if d == "CrossCountry":
        return (2.1, 1.9)
    if d == "Touge":
        return (2.6, 2.7)
    if d == "Street":
        return (2.5, 2.6)
    return (2.5, 2.6)

def calc_springs(c, rot):
    """弹簧刚度: k = (2πf)² × 单轮承载质量, 修正: 马力/车重/动力特性/季节"""
    wd_f = effective_wt_dist(c) / 100.0
    mass_f = c["mass_kg"] * wd_f / 2.0
    mass_r = c["mass_kg"] * (1.0 - wd_f) / 2.0
    hz_f, hz_r = target_natural_frequency(c)

    ptw = c["power_hp"] / max(c["mass_kg"], 1.0)
    mass_factor = max(c["mass_kg"] / REF_MASS, 0.5) ** 0.15
    base_power = 1.0 + min(0.30, max(0.0, (ptw - PTW_REF) / PTW_REF) * 0.10)
    _, spring_delivery, _ = power_delivery_factors(c)

    power_factor_r = base_power
    if c["discipline"] == "Drift":
        power_factor_r = 1.0 + (base_power - 1.0) * 0.55

    hz_f *= mass_factor * base_power * spring_delivery
    hz_r *= mass_factor * power_factor_r * spring_delivery

    sm = season_mul(c["season"], 0.70, 0.30)
    if c["suspension"] == "Offroad":
        sm *= 0.90
    hz_f *= sm; hz_r *= sm

    # 风格: +1 敏捷 -> 前软/后硬 (前轴载荷转移小 -> 前抓地保持 -> 愿入弯)
    hz_f *= 1.0 - rot * 0.06
    hz_r *= 1.0 + rot * 0.06

    spring_f = (2.0 * math.pi * hz_f) ** 2 * mass_f / NMM_TO_NM
    spring_r = (2.0 * math.pi * hz_r) ** 2 * mass_r / NMM_TO_NM

    # 范围: 输入为游戏显示值, 转内部 N/mm
    c_scale = c.get("spring_display_scale", SPRING_DISPLAY_SCALE)
    lo_f, hi_f = [v / c_scale for v in c["spring_range_f"]]
    lo_r, hi_r = [v / c_scale for v in c["spring_range_r"]]
    return (round(clamp(spring_f, lo_f, hi_f), 1),
            round(clamp(spring_r, lo_r, hi_r), 1),
            hz_f, hz_r)

def ride_height_fractions(c):
    return {
        "Drag": (0.10, 0.55) if c["drive"] == "RWD" else (0.12, 0.45),
        "Drift": (0.18, 0.22), "Rally": (0.50, 0.55), "CrossCountry": (0.65, 0.70),
        "Touge": (0.18, 0.22), "Street": (0.15, 0.20),
    }.get(c["discipline"], (0.18, 0.22))

def calc_ride_height(c, rot):
    """车身高度: 赛道比例 + rake(引擎位) + 轮径 + 季节 + 风格"""
    f_frac, r_frac = ride_height_fractions(c)
    rake = {"Front": -0.03, "Rear": 0.03}.get(c["engine_pos"], 0.0)
    f_frac += rake; r_frac -= rake

    avg_rim = (c["rim_diameter_f"] + c["rim_diameter_r"]) / 2.0
    rim_off = (avg_rim - 19.0) * 0.005
    f_frac += rim_off; r_frac += rim_off

    season_off = (1.0 - season_grip_factor(c["season"])) * 0.08
    f_frac += season_off; r_frac += season_off

    # 风格: +1 敏捷 -> 前更低/后更高 (rake 增大 -> 前抓地 -> 愿入弯)
    f_frac -= rot * 0.04
    r_frac += rot * 0.04

    lo_f, hi_f = c["rh_range_f"]
    lo_r, hi_r = c["rh_range_r"]
    rh_f = lo_f + (hi_f - lo_f) * clamp(f_frac, 0.0, 1.0)
    rh_r = lo_r + (hi_r - lo_r) * clamp(r_frac, 0.0, 1.0)
    # 游戏内车高滑块步进 0.1, 取整到 0.1 保证能精确调出
    rh_f = round(rh_f * 10.0) / 10.0
    rh_r = round(rh_r * 10.0) / 10.0
    return round(rh_f, 1), round(rh_r, 1)   # cm, 1 位小数

def calc_dampers(c, rot, spring_f, spring_r):
    """阻尼: 临界阻尼 cc = 2√(k·m), 回弹/压缩阻尼比 + 马力修正 + 风格"""
    wd_f = effective_wt_dist(c) / 100.0
    mass_f = c["mass_kg"] * wd_f / 2.0
    mass_r = c["mass_kg"] * (1.0 - wd_f) / 2.0

    spring_f_nm = spring_f * NMM_TO_NM
    spring_r_nm = spring_r * NMM_TO_NM

    damping_ratio = {"Drag": 0.55, "Drift": 0.55, "Rally": 0.75,
                     "CrossCountry": 0.80, "Touge": 0.70, "Street": 0.65}.get(c["discipline"], 0.68)
    bump_ratio = {"Drag": 0.45, "Drift": 0.50, "Rally": 0.65,
                  "CrossCountry": 0.70, "Touge": 0.58, "Street": 0.56}.get(c["discipline"], 0.58)

    ptw = c["power_hp"] / max(c["mass_kg"], 1.0)
    power_factor = 1.0 + min(0.40, max(0.0, ptw - PTW_REF) * 0.20)
    damping_ratio *= power_factor

    sm = season_mul(c["season"], 0.70, 0.35)

    damp_f = 1.0 - rot * 0.12
    damp_r = 1.0 + rot * 0.12

    lo, hi = c.get("damper_range", RANGE["damper"])
    def damp_for(spring_nm, mass, ratio, ref_ratio, ref_value):
        cc = 2.0 * math.sqrt(spring_nm * mass)
        default_cc = 2.0 * math.sqrt(max(spring_nm, 1.0) * mass) if spring_nm > 0 else 1.0
        units_per_ns = ref_value / (ref_ratio * default_cc)
        return ratio * cc * units_per_ns

    reb_f = damp_for(spring_f_nm, mass_f, damping_ratio, 0.65, 10.0) * sm * damp_f
    reb_r = damp_for(spring_r_nm, mass_r, damping_ratio, 0.65, 10.0) * sm * damp_r
    bmp_f = damp_for(spring_f_nm, mass_f, damping_ratio * bump_ratio, 0.40, 6.0) * sm * damp_f
    bmp_r = damp_for(spring_r_nm, mass_r, damping_ratio * bump_ratio, 0.40, 6.0) * sm * damp_r

    return (round(clamp(reb_f, lo, hi), 1), round(clamp(reb_r, lo, hi), 1),
            round(clamp(bmp_f, lo, hi), 1), round(clamp(bmp_r, lo, hi), 1))

def calc_arb(c, rot):
    """防倾杆: 驱动形式基准比例 + 重量分布 + 轮距 + 车重 + 季节 + 风格"""
    base_f, base_r = {
        ("Drag", "_"): (0.85, 0.15), ("Drift", "RWD"): (0.55, 0.95),
        ("Drift", "AWD"): (0.45, 0.85), ("Drift", "_"): (0.40, 0.80),
        ("Rally", "_"): (0.40, 0.45), ("CrossCountry", "_"): (0.30, 0.40),
        ("Touge", "RWD"): (0.60, 0.85), ("Touge", "FWD"): (0.70, 0.60),
        ("Touge", "_"): (0.60, 0.75), ("Street", "RWD"): (0.55, 0.80),
        ("Street", "FWD"): (0.75, 0.60),
    }.get((c["discipline"], c["drive"]), {
        "RWD": (0.50, 0.80), "FWD": (0.75, 0.55), "AWD": (0.55, 0.70),
    }.get(c["drive"], (0.55, 0.70)))

    base_f = clamp(base_f - rot * 0.15, 0.0, 1.0)
    base_r = clamp(base_r + rot * 0.15, 0.0, 1.0)

    wd_f = effective_wt_dist(c) / 100.0
    wd_shift_f = (wd_f - 0.5) * 0.20
    wd_shift_r = (0.5 - wd_f) * 0.20

    sm = season_mul(c["season"], 0.85, 0.15)
    avg_track = (c["front_track"] + c["rear_track"]) / 2.0
    track_mul = 1.0 - clamp((avg_track - 1500.0) / 1000.0, -0.2, 0.3) * 0.15
    mass_mul = 1.0 + (c["mass_kg"] - REF_MASS) / 1000.0 * 0.10

    lo_f, hi_f = c["arb_range_f"]
    lo_r, hi_r = c["arb_range_r"]
    arb_f = (lo_f + (hi_f - lo_f) * clamp(base_f + wd_shift_f, 0.0, 1.0)) * sm * track_mul * mass_mul
    arb_r = (lo_r + (hi_r - lo_r) * clamp(base_r + wd_shift_r, 0.0, 1.0)) * sm * track_mul * mass_mul
    if not c["has_front_arb"]:
        arb_f = 0.0
    if not c["has_rear_arb"]:
        arb_r = 0.0
    return (round(clamp(arb_f, lo_f if c["has_front_arb"] else 0.0, hi_f), 1),
            round(clamp(arb_r, lo_r if c["has_rear_arb"] else 0.0, hi_r), 1))

def calc_brakes(c, rot, top_speed):
    """刹车: 平衡 = 50% + 重量分布/引擎位/驱动/赛道/风格; 压力 = 125% × 质量^0.55 × 速度"""
    wt = effective_wt_dist(c)
    bias = 50.0 + (wt - 50.0) * 0.45
    bias += {"Front": 2.5, "Mid": -1.0, "Rear": -2.5}.get(c["engine_pos"], 0.0)
    bias += {"FWD": 3.0, "RWD": -3.0}.get(c["drive"], 0.0)

    if c["discipline"] == "Drag":
        bias = 50.0
    else:
        bias += {"Drift": -4.0, "Rally": -1.5, "CrossCountry": -2.5, "Touge": 1.0, "Street": 1.0}.get(c["discipline"], 0.0)
        bias -= rot * 6.0

    mass_factor = (c["mass_kg"] / REF_MASS) ** 0.55
    # 高速车需要更强制动力: 250km/h 后每 100km/h 压力 +25% (用户实测 350+ 刹车不足)
    speed_factor = 1.0 + max(0.0, top_speed - 250.0) / 100.0 * 0.25
    pressure = 135.0 * mass_factor * speed_factor

    b_lo, b_hi = RANGE["brake_balance"]
    p_lo, p_hi = RANGE["brake_pressure"]
    return (round(clamp(bias, b_lo, b_hi)),
            round(clamp(pressure, p_lo, p_hi)))

def calc_diff(c, rot):
    """差速器: 按赛道/驱动基准 × 马力 × 轴距 × 季节 × 风格"""
    d, _, _ = power_delivery_factors(c)
    ptw = c["power_hp"] / max(c["mass_kg"], 1.0)
    power_mul = 1.0 + min(0.25, (ptw - 0.20) * 0.25) * (d - 1.0 + 1.0)
    # 注意: 源码中 powerMul 只按 ptw, 动力特性因子用于其它; 此处还原为源码公式
    power_mul = 1.0 + min(0.25, max(0.0, ptw - 0.20) * 0.25)
    wheelbase_factor = 1.0 - clamp((c["wheelbase"] - 2600.0) / 1000.0, -0.2, 0.3) * 0.10
    sm = season_mul(c["season"], 0.85, 0.15)
    rot_mul = 1.0 - rot * 0.25

    disc = c["discipline"]
    if c["drive"] == "AWD":
        rear_a, rear_d = {
            "Drag": (0.75, 0.0), "Drift": (0.65, 0.08), "Rally": (0.55, 0.20),
            "CrossCountry": (0.50, 0.25),
        }.get(disc, (0.55, 0.30))
        front_a, front_d = {
            "Drag": (0.45, 0.03), "Drift": (0.30, 0.05), "Rally": (0.40, 0.20),
            "CrossCountry": (0.45, 0.15),
        }.get(disc, (0.45, 0.10))

        rear_a *= power_mul * wheelbase_factor * sm * rot_mul
        rear_d *= power_mul * wheelbase_factor * sm * rot_mul
        front_a *= wheelbase_factor * sm * rot_mul
        front_d *= wheelbase_factor * sm * rot_mul

        # 中央差速器: 载荷转移模型 (加速最快 = 前后轮同时达到抓地极限)
        # 加速时载荷后移: 后轴载荷 = 静态后轴 + 转移量; 最优扭矩分配 ≈ 后轴载荷占比
        # 转移量 Δ = a×h/wb (a=加速度, h=重心高估算, wb=轴距)
        wd_r_static = 1.0 - effective_wt_dist(c) / 100.0          # 静态后轴载荷占比
        wb_m = max(c["wheelbase"], 1500.0) / 1000.0               # 轴距 m
        h_cg = 0.60                                               # 重心高估算 (实测校准: Giulia 71% / E63 65% 吻合)
        a_g = min(1.30, 0.75 + ptw * 0.60)                        # 强加速载荷转移 (实测校准)
        transfer = a_g * h_cg / wb_m                              # 加速载荷后移量
        center = wd_r_static + transfer
        center += min(0.08, max(0.0, ptw - 0.3) * 0.04)           # 大马力略偏后 (牵引力需求)
        center += {"Drag": 0.06, "Drift": 0.05, "Rally": 0.04, "CrossCountry": 0.03}.get(disc, 0.0)
        center -= rot * 0.04                                      # 风格: 敏捷=略偏前(稳定), 稳定=偏后
        if c["engine_pos"] == "Rear":
            center += 0.02
        center = clamp(center, 0.30, 0.85)                        # 游戏滑块 0-100 (0=前驱 100=后驱), 输出为 %

        rear_factor = 0.85 + center * 0.15
        diff_accel = clamp(rear_a * rear_factor, 0.0, c["diff_rear_accel_max"] / 100.0) * 100.0
        diff_decel = clamp(rear_d * rear_factor, 0.0, c["diff_rear_decel_max"] / 100.0) * 100.0
        diff_f_accel = clamp(front_a, 0.0, c["diff_front_accel_max"] / 100.0) * 100.0
        diff_f_decel = clamp(front_d, 0.0, c["diff_front_decel_max"] / 100.0) * 100.0
        return (round(diff_accel), round(diff_decel), round(diff_f_accel), round(diff_f_decel), round(center * 100.0))

    if c["drive"] == "FWD":
        accel_t, decel_t = {"Drag": (0.45, 0.03), "Drift": (0.30, 0.05), "Rally": (0.40, 0.20),
                            "CrossCountry": (0.45, 0.15)}.get(disc, (0.45, 0.10))
        accel_t *= power_mul * wheelbase_factor * sm * rot_mul
        decel_t *= power_mul * wheelbase_factor * sm * rot_mul
        accel = clamp(accel_t, 0.0, c["diff_front_accel_max"] / 100.0) * 100.0
        decel = clamp(decel_t, 0.0, c["diff_front_decel_max"] / 100.0) * 100.0
        return (round(accel), round(decel))

    # RWD
    accel_t, decel_t = {
        "Drag": (0.85, 0.05), "Drift": (0.90, 0.10), "Rally": (0.45, 0.20),
        "CrossCountry": (0.40, 0.25),
    }.get(disc, (0.50, 0.20))
    accel_t *= power_mul * wheelbase_factor * sm * rot_mul
    decel_t *= power_mul * wheelbase_factor * sm * rot_mul
    accel = clamp(accel_t, 0.0, c["diff_rear_accel_max"] / 100.0) * 100.0
    decel = clamp(decel_t, 0.0, c["diff_rear_decel_max"] / 100.0) * 100.0
    return (round(accel), round(decel))

def solve_crossover_step(curve, max_rpm, shift_rpm, step_min=1.28, step_max=1.62):
    """功率交叉法 (移植 TorqueCurveSampler.cs):
    求最大齿比步进 x (x=下一档/当前档, 0<x<1) 使换挡不掉轮上力:
    Torque(shift_rpm) == Torque(shift_rpm×x) × x
    返回 x; 无曲线/无效时返回 None (调用方回退启发式)"""
    if curve is None or len(curve) < 2 or max_rpm <= 0 or shift_rpm <= 0:
        return None
    if step_min >= step_max:
        return None

    def sample(rpm):
        rpm = max(0, min(rpm, max_rpm))
        idx = rpm / max_rpm * (len(curve) - 1)
        i0 = int(math.floor(idx))
        i1 = min(i0 + 1, len(curve) - 1)
        frac = idx - i0
        return curve[i0] + (curve[i1] - curve[i0]) * frac

    target = sample(shift_rpm)
    if target <= 0:
        return None

    def G(x):
        return sample(shift_rpm * x) * x - target

    lo, hi = step_min, step_max
    g_lo, g_hi = G(lo), G(hi)
    if g_lo == 0:
        return lo
    if g_hi == 0:
        return hi
    if (g_lo > 0) == (g_hi > 0):
        return lo if g_lo > 0 else hi
    for _ in range(40):
        if hi - lo <= 1e-4:
            break
        mid = (lo + hi) / 2.0
        g_mid = G(mid)
        if g_mid == 0:
            return mid
        if (g_mid > 0) == (g_lo > 0):
            lo, g_lo = mid, g_mid
        else:
            hi, g_hi = mid, g_mid
    return (lo + hi) / 2.0

def calc_gearing(c, top_speed, discipline="Road", fd_range=None, band=None, top_gear_start=0.72):
    """齿比: 目标极速处最高档达红线; 终传比按范围自适应; 等比递降 (换挡均在红线)

    规则:
      1. 最高档在 top_speed 时刚好断油(红线×0.95) -> 极速/车速指标最大化
      2. 各档等比递降(×band), 换挡点全部在红线, 每档都用到
      3. 终传比 fd 默认由 最高档齿比+极速 反推; 若用户指定 c['final_drive'] 则优先使用
      4. 1档红线速度校验: 太短(<30km/h 起步空转)或太长(>100km/h 起步无力)时微调 band
    """
    gears = int(c["gears"])
    redline = c["redline_rpm"]           # 红线区终点 (断油转速/红线区上限)
    rpm_shift = redline * REV_LIMIT_FRACTION   # 算法保持原样 (×0.95 换挡点), 仅数值语义变化
    tire_d = c.get("driven_wheel_diameter") or (c["rim_diameter_r"] + 0.45 * 2)
    tire_circ = math.pi * tire_d * INCH_TO_M
    # 最高档目标速度优先级:
    #   1. 实测校准 calib: 用户实测当前齿比下的极速+转速 -> 反推功率极限
    #   2. 断油时速 rev_limit_speed_kmh (用户直接给出)
    #   3. 理论极速 top_speed (功率 vs 阻力估算, 游戏模拟数字类似但可能偏)
    calib = c.get("calib")
    v_limit = None
    calib_note = None
    if calib and calib.get("v_actual"):
        fd_now = float(calib.get("fd_now") or 3.5)
        gt_now = float(calib.get("gear_top_now") or 0.7)
        v_act = float(calib["v_actual"])
        rpm_act = float(calib.get("rpm_actual") or 0)
        v_gear_now = redline * tire_circ * MS_TO_KMH / (60.0 * fd_now * max(gt_now, 0.1))   # 档位极限用红线(非换挡点)
        if rpm_act > 0 and rpm_act < redline * 0.97:
            # 实测未到红线(转速卡住): 实际极速 = 功率极限
            v_limit = v_act
            calib_note = f"实测未到红线({rpm_act:.0f}rpm<{redline*0.97:.0f}), 功率极限≈{v_act:.0f} km/h"
        elif rpm_act >= redline * 0.97:
            # 实测已到红线: 档位极限=实际极速, 功率极限至少如此
            v_limit = v_act
            calib_note = f"实测已到红线({rpm_act:.0f}rpm), 实际极速={v_act:.0f} km/h"
        else:
            # 没填转速: 直接以实测极速为功率极限
            v_limit = v_act
            calib_note = f"实测极速={v_act:.0f} km/h (未填转速, 按功率极限处理)"
    elif c.get("rev_limit_speed_kmh"):
        v_limit = float(c["rev_limit_speed_kmh"])
        calib_note = f"断油时速={v_limit:.0f} km/h"
    else:
        v_limit = top_speed
        calib_note = f"理论极速={top_speed:.0f} km/h (未校准, 实测后更准)"
    v_top = max(v_limit, 60.0)
    # K = fd × 最高档齿比 的目标值 (最高档红线速度 = v_limit)
    k_fd = rpm_shift * tire_circ * MS_TO_KMH / (60.0 * v_top)

    if fd_range is None:
        fd_range = RANGE["final_drive"]
    fd_lo, fd_hi = fd_range

    user_fd = c.get("final_drive")

    # 齿比间距 band: 由算法反推 (用户不控制)
    #   优先: 扭矩曲线功率交叉法 (SolveCrossoverStep)
    #   回退: 赛道基础 + 发动机特性启发式 (扭矩峰值比)
    if band is None:
        first_gear, step_min, step_max = {
            "Drift": (3.0, 0.70, 0.88), "Rally": (4.0, 0.68, 0.78),
            "CrossCountry": (4.5, 0.66, 0.75), "Touge": (3.8, 0.70, 0.84),
            "Drag": (3.2, 0.74, 0.86), "Street": (3.6, 0.69, 0.83),
        }.get(discipline, (3.5, 0.68, 0.82))
        band_env_lo = 1.0 / max(step_max, 0.55)   # band 环境 (1.28~1.62)
        band_env_hi = 1.0 / min(step_min, 0.95)
        band_env_lo = max(1.28, band_env_lo)
        band_env_hi = min(1.62, band_env_hi)
        curve = c.get("torque_curve")
        crossover = None
        if curve and len(curve) == 2 and curve[0] > 0 and curve[1]:
            # 功率交叉法返回齿比比例 x (下一档/当前档, 0<x<1), band = 1/x
            # 换挡点不超曲线自身红线 (原厂曲线 vs 改装红线可能不同)
            x = solve_crossover_step(curve[1], curve[0],
                                     min(redline, curve[0]) * REV_LIMIT_FRACTION,
                                     step_min, step_max)
            if x:
                crossover = 1.0 / x
        if crossover and band_env_lo <= crossover <= band_env_hi:
            band = crossover
        else:
            # 启发式: 赛道步进 + 引擎因子 (扭矩峰值/红线比)
            avg_step = clamp((step_min + step_max) / 2.0, 0.55, 0.90)
            tq_ratio = 0.60
            if c.get("torque_peak_rpm"):
                tq_ratio = clamp(c["torque_peak_rpm"] / redline, 0.35, 0.95)
            engine_factor = clamp(1.0 + (0.55 - tq_ratio) * 0.45, 0.90, 1.12)
            band = clamp(1.0 / avg_step * engine_factor, band_env_lo, band_env_hi)
    band = clamp(band, 1.26, 1.62)

    def fd_for(top_gear):
        return rpm_shift * tire_circ * MS_TO_KMH / (60.0 * max(top_gear, 0.1) * v_top)

    # 最高档齿比按档位数自适应 (6档 0.72 基准, 档位越多最高档越疏):
    #   6→0.72, 7→0.75, 8→0.78, 9→0.81, 10→0.84 (用户实测 9档约 0.81)
    top_gear_start = clamp(0.72 + (gears - 6) * 0.03, 0.50, 1.00)
    tg_lo, tg_hi = 0.50, 1.00
    tg = clamp(top_gear_start, tg_lo, tg_hi)
    fd = fd_for(tg)
    if user_fd:
        # 用户指定终传比: 最高档齿比 = K / fd (K 由功率极限/断油时速锁定)
        fd = clamp(float(user_fd), fd_lo, fd_hi)
        tg = k_fd / fd
        if tg < tg_lo:
            tg = tg_lo
            fd = clamp(k_fd / tg, fd_lo, fd_hi)
            if k_fd / fd > tg_hi:
                fd = fd_hi
                tg = clamp(k_fd / fd, tg_lo, tg_hi)
        elif tg > tg_hi:
            tg = tg_hi
            fd = clamp(k_fd / tg, fd_lo, fd_hi)
    else:
        # 自动: 以默认最高档齿比反推 fd
        tg = clamp(top_gear_start, tg_lo, tg_hi)
        fd = clamp(k_fd / tg, fd_lo, fd_hi)
        if fd >= fd_hi:
            fd = fd_hi
            tg = clamp(k_fd / fd, tg_lo, tg_hi)
        elif fd <= fd_lo:
            fd = fd_lo
            tg = clamp(k_fd / fd, tg_lo, tg_hi)
        tg = clamp(tg, tg_lo, tg_hi)

    # 1档校验: 红线速度合理 (30-100km/h) + 1档齿比不超游戏上限 (6.0), 微调 band
    for _ in range(12):
        ratios = [tg]
        for i in range(gears - 1):
            ratios.append(ratios[-1] * band)
        ratios.reverse()
        v1 = rpm_shift * tire_circ * MS_TO_KMH / (60.0 * fd * ratios[0])
        if v1 < 30.0 and band < 1.62:
            band = min(band + 0.02, 1.62)          # 1档太短 -> 齿比疏一点
        elif v1 > 100.0 and band > 1.26:
            band = max(band - 0.02, 1.26)          # 1档太长 -> 齿比密一点
        elif ratios[0] > 6.0 and band > 1.26:
            band = max(band - 0.02, 1.26)          # 1档齿比超游戏上限 -> 收紧 band
        else:
            break

    ratios = [round(r, 2) for r in ratios]
    speeds = [round(rpm_shift * tire_circ * MS_TO_KMH / (60.0 * fd * r)) for r in ratios]
    # 自动挡换挡点 ≈ 断油×0.95, 换挡后转速显示用
    shift_rpm = int(rpm_shift / band)   # 换挡后转速 (rpm_shift 已含 ×0.95)
    return ratios, speeds, round(fd, 2), round(band, 3), shift_rpm, calib_note

# ── 主流程 ──────────────────────────────────────────────────────────────────
def generate_tune(c, rot=0.6, aero_bal=-0.5):
    c = dict(DEFAULTS, **c)
    discipline = c["discipline"]

    # 极速估算 (先算空力需要迭代: 先以 0 空力估极速, 再算空力, 再复算)
    aero_f, aero_r = calc_aero(c, rot, aero_bal)
    c["aero_f"], c["aero_r"] = aero_f, aero_r
    top_speed = c["top_speed_kmh"] or estimate_top_speed_kmh(c)
    c["top_speed_kmh"] = top_speed

    tp_f, tp_r = calc_tire_pressure(c, rot)
    cam_f, cam_r = calc_camber(c, rot, aero_f, aero_r)
    toe_f, toe_r = calc_toe(c, rot, top_speed)
    caster = calc_caster(c, rot, top_speed)
    spring_f, spring_r, hz_f, hz_r = calc_springs(c, rot)
    rh_f, rh_r = calc_ride_height(c, rot)
    reb_f, reb_r, bmp_f, bmp_r = calc_dampers(c, rot, spring_f, spring_r)
    arb_f, arb_r = calc_arb(c, rot)
    bal, press = calc_brakes(c, rot, top_speed)
    diff = calc_diff(c, rot)
    ratios, speeds, fd, band, shift_rpm, calib_note = calc_gearing(c, top_speed, discipline,
                                                                  fd_range=c.get("fd_range"),
                                                                  band=c.get("gear_band"))

    tune = {
        "车辆": c["name"],
        "风格": {"rotation": rot, "aero_balance": aero_bal,
                 "说明": "rotation>0 愿入弯(前轴抓地优先); aero_balance<0 最大下压力/抓地"},
        "轮胎": {
            "前胎压 bar": tp_f, "后胎压 bar": tp_r,
            "前胎压 psi": round(tp_f * BAR_TO_PSI, 1), "后胎压 psi": round(tp_r * BAR_TO_PSI, 1),
        },
        "几何": {
            "前外倾角": cam_f, "后外倾角": cam_r,
            "前束角": -toe_f, "后束角": -toe_r, "主销后倾角": caster,   # 游戏: 外正内负 (正=外束/负=内束), 符号反转
        },
        "悬挂": {
            "前弹簧 kgf/mm": round(spring_f * c.get("spring_display_scale", SPRING_DISPLAY_SCALE), 1),
            "后弹簧 kgf/mm": round(spring_r * c.get("spring_display_scale", SPRING_DISPLAY_SCALE), 1),
            "前弹簧 lb/in": round(spring_f * c.get("spring_display_scale", SPRING_DISPLAY_SCALE) * NMM_TO_LBSIN),
            "后弹簧 lb/in": round(spring_r * c.get("spring_display_scale", SPRING_DISPLAY_SCALE) * NMM_TO_LBSIN),
            "前固有频率 Hz": round(hz_f, 2), "后固有频率 Hz": round(hz_r, 2),
            "前车高 cm": rh_f, "后车高 cm": rh_r,
            "前回弹": reb_f, "后回弹": reb_r, "前压缩": bmp_f, "后压缩": bmp_r,
            "前防倾杆": arb_f, "后防倾杆": arb_r,
        },
        "空力": {"前下压力": aero_f, "后下压力": aero_r},
        "刹车": {"前后平衡(前%)": bal, "制动压力%": press},
        "差速器": {},
        "传动": {"终传比": fd, "档位齿比": ratios, "各档极速 km/h": speeds,
                  "目标极速 km/h": top_speed, "齿比间距": band, "换挡后转速 rpm": shift_rpm,
                  "速度依据": calib_note},
    }
    # 整体抓地分析 (牵一发而动全身: 悬挂/几何/空力/轮胎共同决定 G 值)
    g_est, front_share = estimate_grip_g(c, rot=rot, camber_f=cam_f, camber_r=cam_r)
    tune["抓地分析"] = {
        "估算最大横向 G": g_est,
        "前轴载荷占比(过弯)": front_share,
        "说明": ("G 值 = 车体抓地 × 轮胎 × 胎宽 × 外倾角 × 载荷平衡 × 下压力。"
                 "前轴占比过高=转向不足风险, 过低=甩尾风险; "
                 "防倾杆/弹簧前后比控制转移分配, 车高控制转移量, "
                 "差速器影响出弯牵引(G 越高出弯越快, 密齿比收益越大)。"),
    }
    if c["drive"] == "AWD":
        tune["差速器"] = {"前加速锁止%": diff[2], "前减速锁止%": diff[3],
                          "后加速锁止%": diff[0], "后减速锁止%": diff[1],
                          "中央差速器 (0=前驱~100=后驱)": diff[4]}
    elif c["drive"] == "FWD":
        tune["差速器"] = {"加速锁止%": diff[0], "减速锁止%": diff[1]}
    else:
        tune["差速器"] = {"加速锁止%": diff[0], "减速锁止%": diff[1]}
    return tune, c

def print_tune(tune, c):
    w = 30
    print("=" * 62)
    print(f"  {tune['车辆']}  调校方案  ({c['drive']} / {c['discipline']} / {c['power_hp']:.0f}HP / {c['mass_kg']:.0f}kg)")
    print("=" * 62)
    s = tune["风格"]
    print(f"\n风格: rotation {s['rotation']:+.1f} (愿入弯, 中性偏转向不足) | "
          f"aero {s['aero_balance']:+.1f} (最大抓地)")
    def sec(title, items):
        print(f"\n── {title} ─{'─' * (w * 2 - len(title) - 2)}")
        for k, v in items:
            print(f"  {k:<{w}} {v}")
    sec("轮胎", [("前胎压", f"{tune['轮胎']['前胎压 bar']} bar ({tune['轮胎']['前胎压 psi']} psi)"),
                 ("后胎压", f"{tune['轮胎']['后胎压 bar']} bar ({tune['轮胎']['后胎压 psi']} psi)")])
    sec("几何", [("前外倾角 Camber", f"{tune['几何']['前外倾角']}°"),
                 ("后外倾角 Camber", f"{tune['几何']['后外倾角']}°"),
                 ("前束角 Toe", f"{tune['几何']['前束角']}°"),
                 ("后束角 Toe", f"{tune['几何']['后束角']}°"),
                 ("主销后倾角 Caster", f"{tune['几何']['主销后倾角']}°")])
    sec("悬挂", [("前弹簧", f"{tune['悬挂']['前弹簧 kgf/mm']} kgf/mm ({tune['悬挂']['前弹簧 lb/in']} lb/in)"),
                 ("后弹簧", f"{tune['悬挂']['后弹簧 kgf/mm']} kgf/mm ({tune['悬挂']['后弹簧 lb/in']} lb/in)"),
                 ("前车高", f"{tune['悬挂']['前车高 cm']} cm"),
                 ("后车高", f"{tune['悬挂']['后车高 cm']} cm"),
                 ("前回弹 Rebound", tune['悬挂']['前回弹']),
                 ("后回弹 Rebound", tune['悬挂']['后回弹']),
                 ("前压缩 Bump", tune['悬挂']['前压缩']),
                 ("后压缩 Bump", tune['悬挂']['后压缩']),
                 ("前防倾杆", tune['悬挂']['前防倾杆']),
                 ("后防倾杆", tune['悬挂']['后防倾杆'])])
    sec("空力", [("前下压力", tune["空力"]["前下压力"]), ("后下压力", tune["空力"]["后下压力"])])
    sec("刹车", [("前后平衡 (前%)", tune["刹车"]["前后平衡(前%)"]),
                 ("制动压力 %", tune["刹车"]["制动压力%"])])
    sec("差速器", [(k, v) for k, v in tune["差速器"].items()])
    sec("传动", [("终传比", tune["传动"]["终传比"]),
                 ("目标极速", f"{tune['传动']['目标极速 km/h']} km/h"),
                 ("各档极速 km/h", " / ".join(str(v) for v in tune["传动"]["各档极速 km/h"]))])
    print(f"\n  档位齿比: {', '.join(str(r) for r in tune['传动']['档位齿比'])}")
    print("=" * 62)
    print("调校方向说明: 前轴抓地优先(前防倾杆软/前弹簧软/前外倾角更负/前束角toe-out)")
    print("→ 愿意入弯; 后轴保持稳定(后弹簧硬/后束角toe-in/差速器减速锁止低)→ 不甩尾。")
    print("注意: 弹簧/车高/防倾杆范围按默认范围计算, 若游戏内滑块范围不同,")
    print("      请在 JSON 中用 spring_range/rh_range/arb_range 覆盖。")
    print("=" * 62)

def interactive_input():
    print("=== FH6 调车工具: 交互式输入 (回车 = 默认值) ===")
    c = {}
    c["name"] = input("车辆名称: ") or "My Car"
    c["mass_kg"] = float(input(f"车重 kg [{DEFAULTS['mass_kg']}]: ") or DEFAULTS["mass_kg"])
    wd = input(f"前轴重量分布 % (回车按引擎位置推断): ")
    if wd:
        c["weight_dist_front"] = float(wd)
    c["power_hp"] = float(input(f"马力 HP [{DEFAULTS['power_hp']}]: ") or DEFAULTS["power_hp"])
    c["torque_nm"] = float(input(f"扭矩 Nm [{DEFAULTS['torque_nm']}]: ") or DEFAULTS["torque_nm"])
    c["drive"] = input(f"驱动形式 RWD/FWD/AWD [{DEFAULTS['drive']}]: ") or DEFAULTS["drive"]
    c["engine_pos"] = input(f"引擎位置 Front/Mid/Rear [{DEFAULTS['engine_pos']}]: ") or DEFAULTS["engine_pos"]
    c["aspiration"] = input(f"进气 Natural/SingleTurbo/TwinTurbo/Supercharged [{DEFAULTS['aspiration']}]: ") or DEFAULTS["aspiration"]
    c["tire_width_f"] = float(input(f"前胎宽 mm [{DEFAULTS['tire_width_f']}]: ") or DEFAULTS["tire_width_f"])
    c["tire_width_r"] = float(input(f"后胎宽 mm [{DEFAULTS['tire_width_r']}]: ") or DEFAULTS["tire_width_r"])
    c["tire_type"] = input(f"轮胎类型 Street/Sport/SemiSlick/Slick [{DEFAULTS['tire_type']}]: ") or DEFAULTS["tire_type"]
    c["discipline"] = input(f"赛道类型 {'/'.join(DISCIPLINES)} [{DEFAULTS['discipline']}]: ") or DEFAULTS["discipline"]
    c["season"] = input(f"季节 {'/'.join(SEASONS)} [{DEFAULTS['season']}]: ") or DEFAULTS["season"]
    c["gears"] = int(input(f"档位数 [{DEFAULTS['gears']}]: ") or DEFAULTS["gears"])
    c["redline_rpm"] = float(input(f"红线转速 rpm [{DEFAULTS['redline_rpm']}]: ") or DEFAULTS["redline_rpm"])
    return c

def main():
    ap = argparse.ArgumentParser(description="FH6 调车工具")
    ap.add_argument("--json", help="从 JSON 文件读取车辆参数")
    ap.add_argument("--save", help="保存调校结果到 JSON")
    ap.add_argument("--rotation", type=float, default=0.6, help="驾驶风格 -1(稳定)~+1(敏捷), 默认 0.6")
    ap.add_argument("--aero-balance", type=float, default=-0.5, help="空力 -1(抓地)~+1(速度), 默认 -0.5")
    args = ap.parse_args()

    if args.json:
        with open(args.json, encoding="utf-8") as f:
            car = json.load(f)
    else:
        car = interactive_input()

    tune, full_car = generate_tune(car, rot=args.rotation, aero_bal=args.aero_balance)
    print_tune(tune, full_car)

    if args.save:
        with open(args.save, "w", encoding="utf-8") as f:
            json.dump({"car": full_car, "tune": tune}, f, ensure_ascii=False, indent=2)
        print(f"\n已保存调校结果到 {args.save}")

if __name__ == "__main__":
    main()
