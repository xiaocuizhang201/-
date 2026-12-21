"""设计图纸 / 效果图引擎（仪表盘「设计图纸」「效果图」两个按钮用）。

流程：CAD(DWG/DXF) -> 建筑轮廓 + 自动量长宽 -> 选屋面 -> 排布 + 组串/逆变器 -> Antares 版式 A3 PDF
      没有 CAD：航拍图上框屋面 + 至少一个屋面的实测长度 -> 透视校正（单应矩阵）量出其余屋面 -> 同样排布出图，底图用校正后的航拍图
      航拍图 + 每个屋面四个角 -> 逐块组件透视贴图 -> 效果图 PNG + 改造前后对比

排布规则（antares-bd-kit）：JA JAM66D46-730/LB 竖排；每串 18 块；周边退让 2 m；屋脊两侧各 1 m；
每 36 列 1.2 m 通道；每 6 排 0.6 m 检修道；SG150CX 每台 <=14 串，尾数串换小一档逆变器（DC/AC 1.29-1.36），
尾数 <=1/3 台时删串。所有数字都是“初步设计”，图上标 ASSUMED / TBC，不冒充施工图。
"""
import io, json, math, os, re, shutil, subprocess, sys, time, uuid
from collections import Counter

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "design_assets")
CACHE = os.path.join(HERE, "design_cache")

# ------------------------------------------------------------------ 参数 ----
MODULE = {"name": "JAM66D46-730/LB", "brand": "JA SOLAR", "w": 1.134, "l": 2.382, "wp": 730, "bifacial": True}
GAP, EDGE, RIDGE_HALF, WALK_U, WALK_V, MAX_COLS, ROWS_PER_GROUP = 0.02, 2.0, 1.0, 1.2, 0.6, 36, 6
STRING = 18
FAN_R = 0.8   # 屋顶风机中心到组件边的最小距离（米）
INVERTERS = [("SG150CX", 150, 14), ("SG125CX-P2", 125, 12), ("SG110CX", 110, 9), ("SG50CX-P2", 50, 5), ("SG40CX-P2", 40, 4)]
EXCLUDE_NAMES = re.compile(r"TANK|罐|CANOPY|雨棚|棚|GUARD|门卫|PIPE|管架|POND|池|PUMP|泵|FLAG|旗|PARKING|车位|WASTE ?WATER|ETP|废水|"
                           r"HAZARD|危废|BOUNDARY|FENCE|GREEN|SETBACK|RESERVED|预留|N2|氮气|CHILLER|E-HOUSE|配电", re.I)
BLDG_LAYER = re.compile(r"BLDG|BUILD|建筑|房屋|^A-WALL|BUILDING", re.I)


def new_job():
    jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    d = os.path.join(CACHE, jid)
    os.makedirs(d, exist_ok=True)
    return jid, d


def job_dir(jid):
    if not re.fullmatch(r"[\w-]+", jid or ""):
        raise ValueError("任务编号不对，请重新拖入 CAD")
    d = os.path.join(CACHE, jid)
    if not os.path.isdir(d):
        raise ValueError("这次设计已过期，请重新拖入 CAD")
    return d


# ------------------------------------------------------------------ CAD ----
def oda_exe():
    """ODA File Converter（有数字签名，Windows 智能应用控制不拦）。放在 工具/oda/ 或正常安装都行。"""
    import glob
    cands = [os.environ.get("ODA_CONVERTER"), os.path.join(HERE, "oda", "ODAFileConverter.exe")]
    for pf in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if pf:
            cands += sorted(glob.glob(os.path.join(pf, "ODA", "*", "ODAFileConverter.exe")), reverse=True)
    return next((p for p in cands if p and os.path.exists(p)), None)


def dwg2dxf_exe():
    for p in (os.environ.get("DWG2DXF"), os.path.join(HERE, "libredwg", "dwg2dxf.exe"), shutil.which("dwg2dxf")):
        if p and os.path.exists(p):
            return p
    return None


def _run(args, timeout=300):
    kw = {}
    if os.name == "nt":
        si = subprocess.STARTUPINFO(); si.dwFlags |= subprocess.STARTF_USESHOWWINDOW; si.wShowWindow = 0
        kw = {"startupinfo": si, "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return subprocess.run(args, capture_output=True, timeout=timeout, **kw)


def to_dxf(path):
    """DWG -> DXF：先用 ODA File Converter，没有再用 LibreDWG。都不行就请用户在 CAD 里另存 DXF。"""
    if path.lower().endswith(".dxf"):
        return path
    out = os.path.splitext(path)[0] + ".dxf"
    tried = []
    oda = oda_exe()
    if oda:
        d = os.path.dirname(path)
        ind, outd = os.path.join(d, "_oda_in"), os.path.join(d, "_oda_out")
        for x in (ind, outd):
            os.makedirs(x, exist_ok=True)
        shutil.copy2(path, os.path.join(ind, "cad.dwg"))   # ASCII 文件名，避免中文路径问题
        try:
            _run([oda, ind, outd, "ACAD2013", "DXF", "0", "0", "*.DWG"])
            res = os.path.join(outd, "cad.dxf")
            if os.path.exists(res) and os.path.getsize(res) > 1000:
                shutil.move(res, out)
                return out
            tried.append("ODA 没转出来")
        except Exception as e:
            tried.append(f"ODA：{e}")
    exe = dwg2dxf_exe()
    if exe:
        try:
            _run([exe, "-y", "-o", out, path])
            if os.path.exists(out) and os.path.getsize(out) > 1000:
                return out
            tried.append("LibreDWG 没转出来")
        except OSError as e:
            tried.append("LibreDWG 被 Windows 拦了" if getattr(e, "winerror", 0) == 4551 else f"LibreDWG：{e}")
    if not tried:
        raise RuntimeError("没找到 DWG 转换程序（工具\\oda\\ODAFileConverter.exe）。也可以在 CAD 里另存为 DXF 再拖进来。")
    raise RuntimeError("DWG 转换失败（" + "；".join(tried) + "）。请在 CAD 里另存为 DXF（AutoCAD 2013 DXF）再拖进来。")


def read_geometry(dxf_path):
    """模型空间里所有线（块会炸开），坐标按图纸原坐标（米）。返回 polys[(layer, closed, pts)], texts[(layer, text, x, y)]。"""
    import ezdxf
    from ezdxf import recover, path as zpath
    doc, _ = recover.readfile(dxf_path)
    polys, texts = [], []

    def walk(es, d=0):
        for e in es:
            t = e.dxftype()
            if t == "INSERT":
                if d < 6:
                    try:
                        walk(e.virtual_entities(), d + 1)
                    except Exception:
                        pass
                continue
            L = e.dxf.layer.split("$")[-1]
            if t in ("TEXT", "MTEXT"):
                try:
                    s = e.dxf.text if t == "TEXT" else e.plain_text()
                    texts.append((L, s.strip(), e.dxf.insert.x, e.dxf.insert.y))
                except Exception:
                    pass
            elif t in ("LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE"):
                try:
                    p = zpath.make_path(e)
                    pts = [(v.x, v.y) for v in p.flattening(0.05)]
                except Exception:
                    continue
                if len(pts) >= 2:
                    closed = t == "CIRCLE" or (t in ("LWPOLYLINE", "POLYLINE") and (e.closed or math.dist(pts[0], pts[-1]) < 0.01))
                    polys.append((L, closed, pts))
    walk(doc.modelspace())
    # 单位：INSUNITS 常常填错，按建筑尺寸判断（建筑边长中位数 >300 就当毫米）
    sz = [math.sqrt(_area(p)) for L, c, p in polys if c and len(p) >= 4 and BLDG_LAYER.search(L)] or \
         [math.sqrt(_area(p)) for L, c, p in polys if c and len(p) >= 4]
    sz = sorted(x for x in sz if x > 0)
    unit = 0.001 if sz and sz[len(sz) // 2] > 300 else 1.0
    if unit != 1.0:
        polys = [(L, c, [(x * unit, y * unit) for x, y in p]) for L, c, p in polys]
        texts = [(L, s, x * unit, y * unit) for L, s, x, y in texts]
    return polys, texts


def _area(p):
    return abs(sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1] for i in range(len(p)))) / 2


def _rect(pts):
    import cv2
    a = np.array(pts, dtype=np.float64); m = a.mean(0)   # 先减中心：大坐标转 float32 会丢精度
    (cx, cy), (w, h), ang = cv2.minAreaRect(np.float32(a - m))
    cx, cy = cx + m[0], cy + m[1]
    if w < h:
        w, h, ang = h, w, ang + 90
    return cx, cy, w, h, ang % 180   # 长边 w 的方向角（度，数学方向）


def buildings(polys, texts):
    cand = [(L, p[:-1] if math.dist(p[0], p[-1]) < 0.01 else p) for L, c, p in polys if c and BLDG_LAYER.search(L) and len(p) >= 4]
    if len(cand) < 2:   # 图层名不标准：退而求其次，找所有接近矩形的闭合线
        cand = [(L, p[:-1] if math.dist(p[0], p[-1]) < 0.01 else p) for L, c, p in polys if c and len(p) >= 4]
    out = []
    for L, p in cand:
        a = _area(p)
        if not 60 < a < 60000:
            continue
        cx, cy, w, h, ang = _rect(p)
        if w * h <= 0 or a / (w * h) < 0.75 or h < 4:
            continue
        if any(abs(b["cx"] - cx) < 1 and abs(b["cy"] - cy) < 1 and abs(b["area"] - a) / a < 0.05 for b in out):
            continue
        out.append({"cx": cx, "cy": cy, "L": round(w, 2), "W": round(h, 2), "angle": ang, "area": round(a, 1), "layer": L, "pts": p})
    # 名字：轮廓里面（或附近）最像建筑名的文字；建筑名称图层优先，编号类（DJ07、1F）不要
    NAME_L = re.compile(r"名称|NAME|TITLE|BLDG", re.I)
    words = [(s, x, y, 0 if NAME_L.search(L) else 1) for L, s, x, y in texts
             if re.search(r"[A-Za-z\u4e00-\u9fff]{2,}", s) and len(s) < 40 and not re.fullmatch(r"-?\d+F|[A-Z]{1,3}-?\d+[A-Z]?", s.strip())]
    for b in out:
        r_ = max(b["L"], b["W"]) * 0.75
        near = [(pri, math.dist((x, y), (b["cx"], b["cy"])), s) for s, x, y, pri in words if math.dist((x, y), (b["cx"], b["cy"])) < r_]
        en = [n for n in near if re.search(r"[A-Za-z]{3,}", n[2])]
        pick = min(en or near, default=None)
        b["name"] = pick[2].strip() if pick else ""
        b["future"] = bool(re.search(r"二期|FUTURE|PHASE ?2|PROPOSED", b["layer"], re.I))
    out.sort(key=lambda b: -b["area"])
    for i, b in enumerate(out):
        b["id"] = i + 1
        b["suggest"] = b["area"] >= 400 and not b["future"] and not EXCLUDE_NAMES.search(b["name"] or "")
    return out


# ------------------------------------------------------------------ 坐标 ----
STATE_EPSG = {"johor": 3377, "sembilan": 3378, "melaka": 3378, "malacca": 3378, "pahang": 3379, "selangor": 3380, "kuala lumpur": 3380,
              "terengganu": 3381, "pinang": 3382, "penang": 3382, "kedah": 3383, "perlis": 3383, "perak": 3384, "kelantan": 3385}


def georef(x, y, hint_latlon=None, hint_text=""):
    """CAD 坐标 -> 经纬度。马来西亚 CAD 常用 GDM2000 各州 Cassini；按地址里的州名或卡上坐标选一个。返回 (lat, lon, epsg, how) 或 None。"""
    if abs(x) < 2000 and abs(y) < 2000:
        return None   # 本地坐标，没有地理参考
    try:
        from pyproj import Transformer
    except ImportError:
        return None
    t = hint_text.lower()
    cands = []
    for code in sorted(set(STATE_EPSG.values())):
        lon, lat = Transformer.from_crs(code, 4326, always_xy=True).transform(x, y)
        if 0.8 < lat < 7.5 and 99.5 < lon < 119.5:
            cands.append((code, lat, lon))
    if not cands:
        return None
    for name, code in STATE_EPSG.items():
        if name in t:
            for c, la, lo in cands:
                if c == code:
                    return la, lo, c, f"GDM2000 {name.title()} Cassini（按地址州名）"
    if hint_latlon:
        c, la, lo = min(cands, key=lambda k: math.dist((k[1], k[2]), hint_latlon))
        if math.dist((la, lo), hint_latlon) < 0.1:
            return la, lo, c, "GDM2000 Cassini（与项目卡坐标吻合）"
    return None


# ------------------------------------------------------------------ 排布 ----
def _cols(L):
    """沿屋脊方向（u）的列：每块 <=36 列，块间 1.2 m，整体居中。"""
    pitch = MODULE["w"] + GAP
    avail = L - 2 * EDGE
    n = int((avail + GAP) // pitch)
    if n <= 0:
        return []
    while True:
        blocks = math.ceil(n / MAX_COLS)
        width = n * pitch - GAP + (blocks - 1) * (WALK_U - GAP)
        if width <= avail + 1e-6:
            break
        n -= 1
    sizes = [n // blocks + (1 if i < n % blocks else 0) for i in range(blocks)]
    u = (L - width) / 2
    out = []
    for s in sizes:
        for _ in range(s):
            out.append(u); u += pitch
        u += WALK_U - GAP
    return out


def _rows(v_lo, v_hi):
    """一个坡面上的排：每 6 排一组，组间 0.6 m，整体居中。"""
    pitch = MODULE["l"] + GAP
    avail = v_hi - v_lo
    best = []
    for n in range(1, 200):
        groups = math.ceil(n / ROWS_PER_GROUP)
        h = n * pitch - GAP + (groups - 1) * (WALK_V - GAP)
        if h > avail + 1e-6:
            break
        best = [ROWS_PER_GROUP] * (n // ROWS_PER_GROUP) + ([n % ROWS_PER_GROUP] if n % ROWS_PER_GROUP else [])
    if not best:
        return []
    h = sum(best) * pitch - GAP + (len(best) - 1) * (WALK_V - GAP)
    v = v_lo + (avail - h) / 2
    out = []
    for g in best:
        for _ in range(g):
            out.append(v); v += pitch
        v += WALK_V - GAP
    return out


def layout_roof(L, W, ridge="long", keepouts=()):
    """标准坐标：u 沿屋脊 0..L，v 垂直屋脊 0..W（组件长边沿 v，即顺坡）。ridge: long=双坡 / flat=平屋面或单坡。
    返回 [(u, v, slope)]，slope 0=前坡(v 小) 1=后坡。"""
    cols = _cols(L)
    if ridge in ("long", "short"):
        mid = W / 2
        rows = [(v, 0) for v in _rows(EDGE, mid - RIDGE_HALF)] + [(v, 1) for v in _rows(mid + RIDGE_HALF, W - EDGE)]
    else:
        rows = [(v, 0) for v in _rows(EDGE, W - EDGE)]
    out = []
    for v, s in rows:
        for u in cols:
            if any(u - k[2] < ku < u + MODULE["w"] + k[2] and v - k[2] < kv < v + MODULE["l"] + k[2] for k in keepouts for ku, kv in [k[:2]]):
                continue
            out.append((u, v, s))
    return out


def trim_to_strings(mods, n_remove):
    """去掉零碎的（最短连续段里的）组件，凑整串。"""
    if n_remove <= 0:
        return mods
    rows = {}
    for m in mods:
        rows.setdefault(round(m[1], 3), []).append(m)
    runlen = {}
    pitch = MODULE["w"] + GAP + 0.01
    for r in rows.values():
        r.sort()
        seg = [r[0]]
        for a, b in zip(r, r[1:]):
            if b[0] - a[0] > pitch:
                for m in seg: runlen[m] = len(seg)
                seg = []
            seg.append(b)
        for m in seg: runlen[m] = len(seg)
    drop = set(sorted(mods, key=lambda m: (runlen[m], -m[1], -m[0]))[:n_remove])
    return [m for m in mods if m not in drop]


def size_inverters(strings):
    """返回 (保留串数, [(型号, kWac, 串数)])。"""
    kwp_str = STRING * MODULE["wp"] / 1000
    n150, r = divmod(strings, 14)
    inv = [("SG150CX", 150, 14)] * n150
    if r:
        if n150 and r <= 14 // 3:
            strings -= r
        else:
            best = None
            for name, kw, mx in INVERTERS[1:] + INVERTERS[:1]:
                for k in (1, 2):
                    if r <= mx * k:
                        ratio = r * kwp_str / (kw * k)
                        score = abs(ratio - 1.32) + (0.05 if k == 2 else 0)
                        if best is None or score < best[0]:
                            best = (score, name, kw, k)
            _, name, kw, k = best
            inv += [(name, kw, r // k + (1 if i < r % k else 0)) for i in range(k)]
    return strings, inv


def design(bldgs, picks, opts=None, keepouts=None):
    """picks: [{"id":.., "ridge":"long"/"flat"}]；keepouts: {建筑 id: [(u, v) 风机中心，米，L×W 坐标]}。
    返回每个屋面的组件、组串、逆变器和汇总。"""
    opts = opts or {}
    keepouts = keepouts or {}
    by = {b["id"]: b for b in bldgs}
    roofs = []
    for i, pk in enumerate(picks):
        b = by[int(pk["id"])]
        ridge = pk.get("ridge", "long")
        swap = ridge == "short"   # 屋脊沿短边：在转置后的坐标里排，再转回来
        Lc, Wc = (b["W"], b["L"]) if swap else (b["L"], b["W"])
        fans = [tuple(f) for f in keepouts.get(b["id"], [])]
        mods = layout_roof(Lc, Wc, ridge, [((v, u) if swap else (u, v)) + (FAN_R,) for u, v in fans])
        n = len(mods) // STRING * STRING
        strings, inv = size_inverters(n // STRING)
        mods = trim_to_strings(mods, len(mods) - strings * STRING)
        w, l = MODULE["w"], MODULE["l"]
        mods = [(v, u, l, w, s_) if swap else (u, v, w, l, s_) for u, v, s_ in mods]   # (u, v, du, dv, 坡)
        roofs.append({"tag": chr(65 + i), "id": b["id"], "name": b["name"] or f"BUILDING {b['id']}", "L": b["L"], "W": b["W"],
                      "area": b["area"], "ridge": ridge, "mods": mods, "strings": strings, "inv": inv,
                      "kwp": round(len(mods) * MODULE["wp"] / 1000, 2), "fans": fans})
    roofs = [r for r in roofs if r["mods"]]
    N = sum(len(r["mods"]) for r in roofs)
    inv_all = [x for r in roofs for x in r["inv"]]
    kwac = sum(x[1] for x in inv_all)
    kwp = round(N * MODULE["wp"] / 1000, 2)
    return {"roofs": roofs, "n_modules": N, "kwp": kwp, "strings": sum(r["strings"] for r in roofs),
            "inverters": dict(Counter(x[0] for x in inv_all)), "kwac": kwac, "dcac": round(kwp / kwac, 2) if kwac else None}


def roof_frame(b):
    """屋面局部 (u,v) <-> 图纸世界坐标。u 沿长边，v 沿短边。"""
    a = math.radians(b["angle"])
    eu, ev = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    ox = b["cx"] - eu[0] * b["L"] / 2 - ev[0] * b["W"] / 2
    oy = b["cy"] - eu[1] * b["L"] / 2 - ev[1] * b["W"] / 2
    return lambda u, v: (ox + eu[0] * u + ev[0] * v, oy + eu[1] * u + ev[1] * v)


def azimuths(b, ridge="long", north=90.0):
    """坡面朝向（发电模拟口径：0=南 -90=东 90=西 180=北）。north = CAD 里正北的数学角（默认正上方 90°）。
    双坡返回 [前坡, 后坡]：沿长边屋脊时前坡朝 -v；沿短边屋脊时前坡朝 -u。"""
    a = b["angle"] + (0 if ridge != "short" else -90)
    out = []
    for nv in (-1, 1):
        ang = a + 90 * nv
        bearing = (north - ang) % 360
        az = (bearing - 180) % 360
        out.append(round(az - 360 if az > 180 else az, 1))
    return out


def north_angle(polys, texts):
    """找 CAD 里的指北针：图层名带 NORTH/指北 的线 + 附近的“N”。找不到就当正上方是北（90°）。"""
    NL = re.compile(r"NORTH|指北", re.I)
    for L, s, x, y in texts:
        if s.strip().upper() == "N" and NL.search(L):
            pts = [q for L2, c, p in polys if NL.search(L2) for q in p if math.dist(q, (x, y)) < 40]
            if len(pts) > 5:
                cx = sum(q[0] for q in pts) / len(pts); cy = sum(q[1] for q in pts) / len(pts)
                if math.dist((cx, cy), (x, y)) > 0.5:
                    return math.degrees(math.atan2(y - cy, x - cx))
    return 90.0


def pvsim_payload(bldgs, res, lat=None, lon=None, north=90.0):
    """给「光伏发电模拟」第 4–6 节的填法（子阵列 MPPT 留空）。
    MPPT 留空时，子阵列占用它那一行逆变器的全部台数，所以每个（坡 × 逆变器型号）单独一行，
    台数按分到的组串折算（可带小数：一台逆变器的 MPPT 分给前后两个坡），交流容量不会重复算。"""
    by = {b["id"]: b for b in bldgs}
    ors, subs, invs = [], [], []
    for r in res["roofs"]:
        az = azimuths(by[r["id"]], r["ridge"], north)
        total = len(r["mods"])
        if r["ridge"] != "flat":
            s0 = round(sum(1 for m in r["mods"] if m[4] == 0) / STRING)
            parts = [(0, s0), (1, total // STRING - s0)]
        else:
            parts = [(0, total // STRING)]
        parts = [p for p in parts if p[1] > 0]
        units = [[name, n, n] for name, kw, n in r["inv"]]   # 每台：型号、剩余组串、这台总组串
        for k, (sl, need) in enumerate(parts):
            got = {}   # 型号 -> [组串, 台数]
            for u in units:
                if need <= 0:
                    break
                take = u[1] if k == len(parts) - 1 else min(u[1], need)
                if take <= 0:
                    continue
                g = got.setdefault(u[0], [0, 0.0])
                g[0] += take; g[1] += take / u[2]
                u[1] -= take; need -= take
            tilt = 5 if r["ridge"] != "flat" else 3
            key = [tilt, az[sl]]
            if key not in ors:
                ors.append(key)
            side = ("-前坡" if sl == 0 else "-后坡") if len(parts) > 1 else ""
            for name, (n_str, n_units) in got.items():
                invs.append([name, round(n_units, 3)])
                tag = f"{r['tag']}-{r['name'][:20]}{side}" + (f"-{name}" if len(got) > 1 else "")
                subs.append([tag, ors.index(key), n_str * STRING, STRING, len(invs) - 1, "", "", ""])
    return {"module": MODULE["name"], "or": ors, "inv": invs, "sub": subs, "lat": lat, "lon": lon, "kwp": res["kwp"]}


# ------------------------------------------------------------------ 图纸 ----
def _font():
    return "Helvetica"


def _cjk_font():
    """注册一个中文字体（Windows 自带黑体 / 雅黑；Linux 用 Noto/文泉驿）。没有就返回 None。"""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    if "CJK" in pdfmetrics.getRegisteredFontNames():
        return "CJK"
    win = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for path, idx in ((os.path.join(win, "simhei.ttf"), 0), (os.path.join(win, "msyh.ttc"), 0), (os.path.join(win, "simsun.ttc"), 0),
                      ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0), ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0)):
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont("CJK", path, subfontIndex=idx))
                return "CJK"
            except Exception:
                continue
    return None


def draw_sheet(out_pdf, polys, bldgs, res, info, photo=None, base=None):
    """Antares PRELIMINARY LAYOUT 版式（A3 横向）。info: client, address, project_no, drawn_by, latlon, date, src(cad/photo)。
    base = (校正后的航拍图路径, (x0, y0, x1, y1) 米)：有就当主图底图（没有 CAD 时）。"""
    from reportlab.pdfgen import canvas
    from reportlab.lib.units import mm
    from reportlab.lib.colors import HexColor, white, black
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from PIL import Image

    by = {b["id"]: b for b in bldgs}
    W, H = 420, 297
    c = canvas.Canvas(out_pdf, pagesize=(W * mm, H * mm))
    c.setTitle(f"{info.get('client', '')} - Preliminary PV Layout")
    P = lambda x: x * mm

    def rect(x, y, w, h, stroke=black, fill=None, lw=0.3, dash=None):
        c.saveState(); c.setLineWidth(lw)
        if stroke is not None: c.setStrokeColor(stroke)
        if dash: c.setDash(list(dash))
        if fill is not None: c.setFillColor(fill)
        c.rect(P(x), P(y), P(w), P(h), stroke=1 if stroke is not None else 0, fill=1 if fill is not None else 0)
        c.restoreState()

    def line(x1, y1, x2, y2, col=black, lw=0.3, dash=None):
        c.saveState(); c.setStrokeColor(col); c.setLineWidth(lw)
        if dash: c.setDash(list(dash))
        c.line(P(x1), P(y1), P(x2), P(y2)); c.restoreState()

    cjk = _cjk_font()
    fnt = lambda s, font: cjk if cjk and any(ord(ch) > 0x2E7F for ch in s) else font   # 中文用黑体，不然是黑方块

    def text(x, y, s, size=1.6, font="Helvetica", col=black, anchor="l", rot=0):
        font = fnt(s, font)
        c.saveState(); c.setFillColor(col); c.translate(P(x), P(y)); c.rotate(rot); c.setFont(font, size * mm)
        (c.drawString if anchor == "l" else c.drawCentredString if anchor == "c" else c.drawRightString)(0, 0, s)
        c.restoreState()

    def wrap(x, y, s, width, size=1.5, font="Helvetica", col=black, lead=1.25):
        words, lines, cur = s.split(), [], ""
        for w_ in words:
            t = (cur + " " + w_).strip()
            if stringWidth(t, fnt(t, font), size * mm) > width * mm and cur:
                lines.append(cur); cur = w_
            else:
                cur = t
        lines.append(cur)
        for i, l in enumerate(lines):
            text(x, y - i * size * lead, l, size, font, col)
        return y - len(lines) * size * lead

    BLUE, BLUE_D, GREEN, RED = HexColor("#2160AE"), HexColor("#0A2A57"), HexColor("#22C322"), HexColor("#E3201B")
    MAG, CYAN, YEL, GREY = HexColor("#FF00FF"), HexColor("#00FFFF"), HexColor("#FFFF00"), HexColor("#9C9C9C")

    rect(8, 8, 404, 281, lw=0.6)
    COLX = 350
    rect(COLX, 8, 62, 281, lw=0.5)

    # ---- 主图：按最大屋面的长边转正
    roofs = res["roofs"]
    main = by[roofs[0]["id"]]
    th = -math.radians(main["angle"])
    ct, st_ = math.cos(th), math.sin(th)
    rot = lambda x, y: (x * ct - y * st_, x * st_ + y * ct)
    corners = []
    for r in roofs:
        f = roof_frame(by[r["id"]])
        corners += [rot(*f(u, v)) for u, v in ((0, 0), (r["L"], 0), (r["L"], r["W"]), (0, r["W"]))]
    xs, ys = [p[0] for p in corners], [p[1] for p in corners]
    VX0, VY0, VW, VH = 20, 25, 322, 196
    spanx, spany = max(xs) - min(xs) + 40, max(ys) - min(ys) + 40
    scale_opts = [100, 150, 200, 250, 300, 400, 500, 600, 750, 1000, 1250, 1500, 2000, 2500, 3000, 4000, 5000]
    scale = next(s for s in scale_opts if spanx * 1000 / s <= VW and spany * 1000 / s <= VH - 10) if spanx * 1000 / 5000 <= VW else 5000
    SC = 1000 / scale
    cx0, cy0 = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    tp = lambda x, y: (VX0 + VW / 2 + (rot(x, y)[0] - cx0) * SC, VY0 + VH / 2 + 4 + (rot(x, y)[1] - cy0) * SC)
    rect(VX0, VY0, VW, VH, lw=0.4, fill=HexColor("#F4F4F2"))
    c.saveState()
    pth = c.beginPath(); pth.rect(P(VX0), P(VY0), P(VW), P(VH)); c.clipPath(pth, stroke=0, fill=0)
    if base and os.path.exists(base[0]):
        bx0, by0, bx1, by1 = base[1]
        c.saveState()
        # 和 tp 一致：屏幕 = 中心 + SC * R·(w - R⁻¹·c0)
        c.translate(P(VX0 + VW / 2), P(VY0 + VH / 2 + 4)); c.scale(mm * SC, mm * SC); c.rotate(math.degrees(th))
        c.translate(-(cx0 * ct + cy0 * st_), -(-cx0 * st_ + cy0 * ct))
        c.drawImage(base[0], bx0, by0, bx1 - bx0, by1 - by0)
        c.restoreState()
        c.saveState(); c.setFillColor(white); c.setFillAlpha(0.12); c.rect(P(VX0), P(VY0), P(VW), P(VH), stroke=0, fill=1); c.restoreState()
    c.setLineWidth(0.18)
    for L, closed, p in polys:
        q = [tp(*a) for a in p]
        if all(not (VX0 - 5 < x < VX0 + VW + 5 and VY0 - 5 < y < VY0 + VH + 5) for x, y in q):
            continue
        if max(math.dist(q[0], q[-1]), max(abs(a[0] - q[0][0]) for a in q)) > 2000:
            continue
        c.setStrokeColor(HexColor("#7FB77F") if ("绿化" in L or "GREEN" in L.upper()) else GREY)
        path = c.beginPath(); path.moveTo(P(q[0][0]), P(q[0][1]))
        for x, y in q[1:]:
            path.lineTo(P(x), P(y))
        c.drawPath(path, stroke=1, fill=0)

    def poly(pts, stroke=None, fill=None, lw=0.3, dash=None):
        c.saveState(); c.setLineWidth(lw)
        if dash: c.setDash(list(dash))
        if stroke is not None: c.setStrokeColor(stroke)
        if fill is not None: c.setFillColor(fill)
        path = c.beginPath(); path.moveTo(P(pts[0][0]), P(pts[0][1]))
        for x, y in pts[1:]:
            path.lineTo(P(x), P(y))
        path.close(); c.drawPath(path, stroke=1 if stroke is not None else 0, fill=1 if fill is not None else 0)
        c.restoreState()

    for r in roofs:
        b = by[r["id"]]; f = roof_frame(b)
        L_, W_ = r["L"], r["W"]
        quad = lambda u0, v0, u1, v1: [tp(*f(u, v)) for u, v in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))]
        if not base:
            poly(quad(0, 0, L_, W_), fill=HexColor("#DADADA"))
        poly(quad(0, 0, L_, W_), stroke=GREEN, lw=1.0)
        if r["ridge"] == "long":
            a, b2 = tp(*f(0, W_ / 2)), tp(*f(L_, W_ / 2)); line(*a, *b2, HexColor("#555555"), 0.35, (4, 1.5, 1, 1.5))
        elif r["ridge"] == "short":
            a, b2 = tp(*f(L_ / 2, 0)), tp(*f(L_ / 2, W_)); line(*a, *b2, HexColor("#555555"), 0.35, (4, 1.5, 1, 1.5))
        poly(quad(EDGE, EDGE, L_ - EDGE, W_ - EDGE), stroke=RED, lw=0.9, dash=(5, 3))
        c.setLineWidth(0.15)
        for u, v, du, dv, s in r["mods"]:
            q = [tp(*f(uu, vv)) for uu, vv in ((u, v), (u + du, v), (u + du, v + dv), (u, v + dv))]
            poly(q, stroke=BLUE_D, fill=BLUE, lw=0.15)
            m1 = ((q[1][0] + q[2][0]) / 2, (q[1][1] + q[2][1]) / 2)
            line(q[0][0], q[0][1], m1[0], m1[1], HexColor("#6FA0DA"), 0.12)
            line(m1[0], m1[1], q[3][0], q[3][1], HexColor("#6FA0DA"), 0.12)
        for u, v in r.get("fans", []):   # 屋顶风机（照片上找到的），组件已避开
            x, y = tp(*f(u, v))
            c.saveState(); c.setStrokeColor(black); c.setFillColor(HexColor("#555555")); c.setLineWidth(0.25)
            c.circle(P(x), P(y), P(max(0.45, 0.35 * SC)), stroke=1, fill=1); c.restoreState()
        # 逆变器区（假定）：屋面旁边
        poly(quad(-6.0, W_ * 0.15, -1.5, W_ * 0.15 + 8), stroke=black, fill=MAG, lw=0.3)
    # PVMSB / 并网点（假定）：最大屋面一角
    f0 = roof_frame(main)
    q = lambda u0, v0, u1, v1: [tp(*f0(u, v)) for u, v in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))]
    poly(q(-6.0, main["W"] * 0.15 + 10, -1.5, main["W"] * 0.15 + 15), stroke=black, fill=CYAN, lw=0.3)
    poly(q(-6.0, main["W"] * 0.15 + 17, -1.5, main["W"] * 0.15 + 22), stroke=black, fill=YEL, lw=0.3)
    c.restoreState()

    # 屋面标签 + 尺寸
    for r in roofs:
        b = by[r["id"]]; f = roof_frame(b)
        pts = [tp(*f(u, v)) for u, v in ((0, 0), (r["L"], 0), (r["L"], r["W"]), (0, r["W"]))]
        x0 = min(p[0] for p in pts); y0 = min(p[1] for p in pts); x1 = max(p[0] for p in pts); y1 = max(p[1] for p in pts)
        if y0 - 9 > VY0:
            ty = y0 - 4.5
        else:
            ty = y1 + 6
        t1 = f"ROOF {r['tag']} - {r['name'][:30].upper()} : {len(r['mods'])} PCS / {r['kwp']:.2f} kWp"
        if base:   # 照片底图上：标签垫白底，不然看不清
            rect(x0 - 1, ty - 3.8, stringWidth(t1, fnt(t1, "Helvetica-Bold"), 1.8 * mm) / mm + 2, 6.2, stroke=None, fill=white)
        text(x0, ty, t1, 1.8, "Helvetica-Bold")
        text(x0, ty - 2.6, f"{r['L']:.1f} m x {r['W']:.1f} m ({ {'long': 'duo-pitch, ridge along long side', 'short': 'duo-pitch, ridge along short side'}.get(r['ridge'], 'flat / mono-pitch')})", 1.5)
        cx = (x0 + x1) / 2; cy = (y0 + y1) / 2
        text(cx, cy, f"ROOF {r['tag']}", 3.0, "Helvetica-Bold", white, "c")
    text(VX0 + VW / 2, 16, "SITE PLAN LAYOUT", 2.6, "Helvetica-Bold", anchor="c")
    line(VX0 + VW / 2 - 23, 15.2, VX0 + VW / 2 + 23, 15.2, black, 0.5)
    photo_src = info.get("src") == "photo"
    base_txt = "AERIAL PHOTO, PERSPECTIVE-RECTIFIED (APPROX.)" if photo_src else f"CLIENT CAD {info.get('cad_name', '')}"
    text(VX0 + VW / 2, 11.5, f"SCALE : 1:{scale} (A3)   |   BASE: {base_txt}", 1.5, anchor="c")

    # ---- 指北针（CAD 上方为北）
    def north(x, y, r, ang_cw):
        c.saveState(); c.translate(P(x), P(y)); c.rotate(-ang_cw)
        c.setStrokeColor(black); c.setLineWidth(0.4); c.circle(0, 0, P(r), stroke=1, fill=0)
        for side, colr in ((-1, black), (1, white)):
            p = c.beginPath(); p.moveTo(0, P(r * 1.15)); p.lineTo(P(side * r * 0.35), P(-r * 0.6)); p.lineTo(0, P(-r * 0.25)); p.close()
            c.setFillColor(colr); c.drawPath(p, stroke=1, fill=1)
        c.setFillColor(black); c.setFont("Helvetica-Bold", P(2.2)); c.drawCentredString(0, P(r * 1.3), "N")
        c.restoreState()

    north_cw = 90 - (info.get("north", 90.0) + math.degrees(th))   # 正北在图纸上的顺时针角
    north(318, 262, 9, north_cw)

    def caption(x, y, title, sub, ang=0.0):
        north(x + 3.5, y + 1.5, 2.6, ang)
        text(x + 9, y + 1.5, title, 2.2, "Helvetica-Bold"); line(x + 9, y + 1.0, x + 9 + len(title) * 1.55, y + 1.0, black, 0.4)
        text(x + 9, y - 1.2, sub, 1.2)

    # ---- KEY PLAN
    KX, KY, KW, KH = 20, 236, 62, 48
    rect(KX, KY, KW, KH, fill=HexColor("#BFE3F2"), lw=0.4)
    lat, lon = info.get("lat"), info.get("lon")
    try:
        import shapefile
        sf = shapefile.Reader(os.path.join(ASSETS, "naturalearth_lowres.shp"))
        if lat and lon and 99 < lon < 105:
            lon0, lon1, lat0, lat1 = 99.4, 104.6, 1.0, 6.9
        elif lat and lon:
            lon0, lon1, lat0, lat1 = 109, 119.5, 0.5, 7.5
        else:
            lon0, lon1, lat0, lat1 = 99.4, 104.6, 1.0, 6.9
        kp = lambda lo, la: (KX + (lo - lon0) / (lon1 - lon0) * KW, KY + (la - lat0) / (lat1 - lat0) * KH)
        c.saveState(); pth = c.beginPath(); pth.rect(P(KX), P(KY), P(KW), P(KH)); c.clipPath(pth, stroke=0, fill=0)
        for shp in sf.shapes():
            pts, parts = shp.points, list(shp.parts) + [len(shp.points)]
            for i in range(len(parts) - 1):
                seg = pts[parts[i]:parts[i + 1]]
                if not any(lon0 - 3 < x < lon1 + 3 and lat0 - 3 < y < lat1 + 3 for x, y in seg):
                    continue
                pth = c.beginPath(); x, y = kp(*seg[0]); pth.moveTo(P(x), P(y))
                for qq in seg[1:]:
                    x, y = kp(*qq); pth.lineTo(P(x), P(y))
                pth.close(); c.setFillColor(HexColor("#F2EFE6")); c.setStrokeColor(HexColor("#888888")); c.setLineWidth(0.3)
                c.drawPath(pth, stroke=1, fill=1)
        c.restoreState()
        for nm, lo, la in [("KUALA LUMPUR", 101.69, 3.14), ("IPOH", 101.08, 4.60), ("KUCHING", 110.34, 1.55), ("KOTA KINABALU", 116.07, 5.98)]:
            if lon0 < lo < lon1 and lat0 < la < lat1:
                x, y = kp(lo, la); c.setFillColor(black); c.circle(P(x), P(y), P(0.5), stroke=0, fill=1); text(x + 1, y - 0.5, nm, 1.3)
        if lat and lon:
            x, y = kp(lon, lat)
            c.saveState(); c.setStrokeColor(RED); c.setFillColor(RED); c.setFillAlpha(0.45); c.circle(P(x), P(y), P(3.2), stroke=1, fill=1); c.restoreState()
            text(x + 4, y - 0.6, "SITE", 1.6, "Helvetica-Bold", RED)
    except Exception:
        text(KX + KW / 2, KY + KH / 2, "KEY PLAN (TBC)", 2, anchor="c")
    caption(KX, KY - 6.5, "KEY PLAN", "SCALE : NOT TO SCALE")

    # ---- LOCATION PLAN（航拍图）
    LX, LY, LW, LH = 88, 236, 56, 48
    rect(LX, LY, LW, LH, lw=0.4)
    if photo and os.path.exists(photo):
        im = Image.open(photo).convert("RGB"); im.thumbnail((1200, 1200))   # 小图就够，不然 PDF 动辄 10 MB
        iw = min(LW, LH * im.size[0] / im.size[1]); ih = iw * im.size[1] / im.size[0]
        c.drawImage(ImageReader(im), P(LX + (LW - iw) / 2), P(LY + (LH - ih) / 2), P(iw), P(ih))
    else:
        text(LX + LW / 2, LY + LH / 2, "AERIAL PHOTO TBC", 2, anchor="c")
    caption(LX, LY - 6.5, "LOCATION PLAN", "AERIAL PHOTO - NOT TO SCALE")

    # ---- SITE INFORMATION
    TX, TW, TY, rh = 158, 132, 284, 3.3
    inv_txt = "|".join(f"{k} - {v} UNITS" for k, v in res["inverters"].items())
    rowsT = [("COORDINATE", f"{lat:.6f}, {lon:.6f}" if lat else "TBC"),
             ("PV MODULE MODEL", f"{MODULE['brand']} - {MODULE['name']}|{'BIFACIAL - ' if MODULE['bifacial'] else ''}{MODULE['wp']}Wp"),
             ("DC SYSTEM CAPACITY", f"{res['kwp']:.2f} kWp"), ("TOTAL PV MODULE", f"{res['n_modules']:,} PCS"),
             ("NO OF STRING", f"{res['strings']} NOS"), ("CONFIGURATION PER STRING", f"{STRING} MODULE PER STRING"),
             ("INVERTER BRAND", "SUNGROW"), ("INVERTER MODEL", inv_txt),
             ("TOTAL INVERTER AC CAPACITY", f"{res['kwac']} kWac"), ("DC/AC RATIO", f"{res['dcac']}")]
    rowsT += [(f"ROOF {r['tag']} ({'PHOTO' if photo_src else 'CAD'})", f"{r['name'][:22].upper()} : {r['L']:.1f} m x {r['W']:.1f} m") for r in roofs[:4]]
    y = TY
    rect(TX, y - rh, TW, rh); text(TX + TW / 2, y - rh + 1.0, "SITE INFORMATION", 1.7, anchor="c"); y -= rh
    for k, v in rowsT:
        vs = v.split("|"); h = rh * len(vs)
        rect(TX, y - h, TW * 0.45, h); rect(TX + TW * 0.45, y - h, TW * 0.55, h)
        text(TX + 1, y - h / 2 - 0.6, k, 1.6)
        for i, s in enumerate(vs):
            text(TX + TW * 0.725, y - rh * (i + 1) + 1.0, s, 1.6, anchor="c")
        y -= h

    # ---- 右侧标题栏
    X, CW = COLX, 62
    hdr = lambda yy, s: (text(X + 1, yy - 2.2, s, 1.4, "Helvetica-Bold"), line(X + 1, yy - 2.6, X + 1 + len(s) * 1.0, yy - 2.6, black, 0.25))
    hline = lambda yy: line(X, yy, X + CW, yy, black, 0.4)
    yy = 289; hdr(yy, "NOTE:")
    wrap(X + 1, yy - 5, "CONFIDENTIAL AND PROPRIETY INFORMATION. THIS DRAWING SHALL NOT BE COPIED, DISCLOSED, OR USED FOR ANY PURPOSE OTHER THAN THAT FOR WHICH IT WAS ISSUED WITHOUT EXPRESS AUTHORIZATION FROM ANTARES ENERGY SDN BHD.", CW - 2, 1.2)
    yy = 271; hline(yy); hdr(yy, "LEGEND :")
    ly = yy - 4
    rect(X + 1, ly - 3.2, CW - 2, 3.2, lw=0.25); line(X + 15, ly, X + 15, ly - 3.2, black, 0.25)
    text(X + 8, ly - 2.3, "SYMBOL", 1.3, anchor="c"); text(X + 38, ly - 2.3, "DESCRIPTION", 1.3, anchor="c")
    ly -= 3.2
    for kind, desc in [("mod", "PV MODULE"), ("roof", "ROOF LINE"), ("bnd", "ESTIMATED SOLAR BOUNDARY"), ("ridge", "ROOF RIDGE (APPROX.)"),
                       ("inv", "INVERTER AREA (ASSUMED)"), ("msb", "PVMSB (ASSUMED)"), ("tap", "TAPPING POINT (ASSUMED)"),
                       ("fan", "ROOF VENTILATOR (FROM PHOTO)") if any(r.get("fans") for r in roofs) else ("", ""), ("", "")]:
        rect(X + 1, ly - 3.4, CW - 2, 3.4, lw=0.25); line(X + 15, ly, X + 15, ly - 3.4, black, 0.25)
        cy = ly - 1.7
        if kind == "mod": rect(X + 5.5, cy - 0.9, 5, 1.8, stroke=BLUE_D, fill=BLUE, lw=0.2)
        elif kind == "roof": line(X + 3, cy, X + 13, cy, GREEN, 1.0)
        elif kind == "bnd": line(X + 3, cy, X + 13, cy, RED, 1.0, (5, 3))
        elif kind == "ridge": line(X + 3, cy, X + 13, cy, HexColor("#555555"), 0.5, (4, 1.5, 1, 1.5))
        elif kind == "inv": rect(X + 5.5, cy - 1.1, 5, 2.2, fill=MAG, lw=0.2)
        elif kind == "msb": rect(X + 5.5, cy - 1.1, 5, 2.2, fill=CYAN, lw=0.2)
        elif kind == "tap": rect(X + 5.5, cy - 1.1, 5, 2.2, fill=YEL, lw=0.2)
        elif kind == "fan":
            c.saveState(); c.setFillColor(HexColor("#555555")); c.setLineWidth(0.25); c.circle(P(X + 8), P(cy), P(0.9), stroke=1, fill=1); c.restoreState()
        text(X + 16, cy - 0.5, desc, 1.2)
        ly -= 3.4
    yy = ly - 1.5; hline(yy); hdr(yy, "GENERAL NOTES :")
    dims = "; ".join(f"Roof {r['tag']} {r['L']:.1f} m x {r['W']:.1f} m" for r in roofs)
    n_fans = sum(len(r.get("fans", [])) for r in roofs)
    notes = ["This layout is a preliminary design for proposal purposes only. It is subject to revision following a detailed site survey and confirmation of the site location, lot boundaries and setbacks.",
             (f"Roof dimensions are measured from aerial photo / map ({dims}), approx. +/-1 m, to be verified on site. " if photo_src else
              f"Roof dimensions are taken from client CAD ({dims}). ") +
             (f"{n_fans} roof ventilators identified from aerial photo are avoided ({FAN_R} m clearance from centre); skylights and other equipment are not yet surveyed."
              if n_fans else "Roof obstructions (vents, skylights, equipment) are not yet surveyed."),
             "The inverter placement and PVMSB / tapping point location are assumed for the purpose of estimating cable lengths.",
             "Setbacks: 2 m roof edge, 1 m each side of ridge, 1.2 m walkway every 36 columns, 0.6 m maintenance path every 6 rows.",
             "Roof type, structure, material, condition and load-bearing capacity have not been verified. A structural assessment by a registered Professional Engineer (PE) may be required before installation.",
             "The existing electrical supply is assumed to be 400 V. The ratings shall be confirmed during the site visit.",
             "The final design shall comply with the latest JBPM (Bomba) fire safety guidelines for solar PV installations."]
    ny = yy - 5
    for i, n_ in enumerate(notes):
        text(X + 1.5, ny, f"{i + 1}.", 1.2, col=RED)
        ny = wrap(X + 4, ny, n_, CW - 5, 1.2, col=RED, lead=1.2) - 0.3
    yy = ny - 0.8; hline(yy)
    rt = yy
    rect(X + 1, rt - 3, CW - 2, 3, lw=0.25)
    for xx, s in [(X + 4, "REV."), (X + 12, "DATE"), (X + 38, "DESCRIPTION")]:
        text(xx, rt - 2.2, s, 1.2, anchor="c")
    for i in range(5):
        y0_ = rt - 3 - (i + 1) * 2.6
        rect(X + 1, y0_, CW - 2, 2.6, lw=0.2)
        if i == 0:
            text(X + 4, y0_ + 0.8, "0", 1.2, anchor="c"); text(X + 12, y0_ + 0.8, info["date"], 1.2, anchor="c"); text(X + 20, y0_ + 0.8, "PRELIMINARY DRAWING", 1.2)
    for xx in (X + 7, X + 17):
        line(xx, rt, xx, rt - 3 - 5 * 2.6, black, 0.2)
    yy = rt - 3 - 5 * 2.6 - 1.5; hline(yy); hdr(yy, "CLIENT :")
    cl = (info.get("client") or "TBC").upper()
    ny = wrap(X + 3, yy - 6.5, cl, CW - 6, 1.5, "Helvetica-Bold")
    wrap(X + 3, ny - 0.3, (info.get("address") or "ADDRESS TBC").upper(), CW - 6, 1.3)
    yy -= 16; hline(yy); hdr(yy, "PROJECT DEVELOPER :")
    logo = os.path.join(ASSETS, "antares_logo.png")
    lh_ = 0
    if os.path.exists(logo):
        lg = Image.open(logo); lw_ = 40; lh_ = lw_ * lg.size[1] / lg.size[0]
        c.drawImage(ImageReader(lg), P(X + (CW - lw_) / 2), P(yy - 5 - lh_), P(lw_), P(lh_), mask="auto")
    for i, s in enumerate(["ANTARES ENERGY SDN BHD", "D-21-07, MENARA MITRALAND,", "13A, JALAN PJU 5/1,", "PJU 5 KOTA DAMANSARA,", "47610 PETALING JAYA, SELANGOR"]):
        text(X + CW / 2, yy - 7 - lh_ - i * 1.7, s, 1.2, "Helvetica-Bold" if i == 0 else "Helvetica", anchor="c")
    yy -= 7 + lh_ + 9.5; hline(yy)
    hdr(yy, "C&S CONSULTANT :"); yy -= 9; hline(yy)
    hdr(yy, "M&E CONSULTANT :"); yy -= 9; hline(yy)
    hdr(yy, "PROJECT NAME :")
    wrap(X + 1.5, yy - 6, f"PROPOSAL FOR A {res['kwp']:.2f} kWp SOLAR PHOTOVOLTAIC SYSTEM AT {cl}{', ' + info['address'].upper() if info.get('address') else ''}.", CW - 3, 1.5)
    yy = 31; hline(yy); hdr(yy, "DRAWING TITLE :"); text(X + 1.5, yy - 5, "PRELIMINARY LAYOUT", 1.4)
    yy = 24; hline(yy)
    cols4 = [X, X + 15.5, X + 31, X + 46.5, X + CW]
    for i, (h_, v_) in enumerate([("DRAWN BY :", info.get("drawn_by", "")), ("CHECKED BY :", ""), ("APPROVED BY :", ""), ("DATE :", info["date"])]):
        text(cols4[i] + 1, yy - 2, h_, 1.1); text(cols4[i] + 1, yy - 5.0, v_, 1.2)
        if i:
            line(cols4[i], yy, cols4[i], yy - 7.5, black, 0.25)
    yy = 16.5; hline(yy)
    text(X + 1, yy - 2, "DRAWING NO. :", 1.1); text(X + 1, yy - 5.5, info.get("drawing_no") or "TBC", 1.3)
    line(X + 40, yy, X + 40, 8, black, 0.25); line(X + 51, yy, X + 51, 8, black, 0.25)
    text(X + 45.5, yy - 2, "PAGE", 1.1, anchor="c"); text(X + 56.5, yy - 2, "REV", 1.1, anchor="c")
    text(X + 45.5, yy - 6, "1/1", 1.3, anchor="c"); text(X + 56.5, yy - 6, "0", 1.3, anchor="c")
    c.showPage(); c.save()


def pdf_to_png(pdf, png, dpi=150):
    """预览图：有 pdftoppm 就用，没有就用 PyMuPDF，再没有就跳过。"""
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            fitz = None
    if fitz:
        try:
            d = fitz.open(pdf); d[0].get_pixmap(dpi=dpi).save(png); d.close(); return True
        except Exception:
            pass
    exe = shutil.which("pdftoppm")
    if exe:
        base = png[:-4]
        subprocess.run([exe, "-r", str(dpi), "-png", "-singlefile", pdf, base], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return os.path.exists(png)
    return False


def site_preview(polys, bldgs, png, size=1400):
    """选屋面用的总图预览：建筑编号 + 名字。"""
    from PIL import Image, ImageDraw, ImageFont
    pts = [p for b in bldgs for p in b["pts"]]
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs) - 30, max(xs) + 30, min(ys) - 30, max(ys) + 30
    s = size / max(x1 - x0, y1 - y0)
    W, H = int((x1 - x0) * s), int((y1 - y0) * s)
    im = Image.new("RGB", (W, H), (246, 246, 244)); d = ImageDraw.Draw(im)
    T = lambda x, y: ((x - x0) * s, H - (y - y0) * s)
    for L, cl, p in polys:
        q = [T(*a) for a in p]
        if all(not (-5 < x < W + 5 and -5 < y < H + 5) for x, y in q):
            continue
        d.line(q, fill=(185, 185, 185), width=1)
    try:
        f = ImageFont.truetype("arialbd.ttf", 20)
    except OSError:
        try:
            f = ImageFont.truetype("DejaVuSans-Bold.ttf", 20)
        except OSError:
            f = ImageFont.load_default()
    for b in bldgs:
        q = [T(*a) for a in b["pts"]]
        col = (34, 160, 34) if b["suggest"] else (120, 120, 120)
        d.polygon(q, outline=col, width=3)
        cx, cy = T(b["cx"], b["cy"])
        d.ellipse((cx - 16, cy - 16, cx + 16, cy + 16), fill=col)
        d.text((cx, cy), str(b["id"]), fill="white", font=f, anchor="mm")
    im.save(png)
    return png


# ------------------------------------------------------------------ 效果图 ----
def red_mask(img):
    """航拍图上手画的红框：纯红（r 高、g≈b）；红土偏橙（g>b、r 低），不碰。"""
    import cv2
    b, g, r = [img[:, :, i].astype(int) for i in range(3)]
    seed = ((r > 190) & (r - g > 90) & (np.abs(g - b) < 20)).astype(np.uint8) * 255
    loose = ((r - (g + b) / 2 > 40) & (r > 120)).astype(np.uint8) * 255   # 线边发粉的过渡像素
    mask = cv2.bitwise_and(cv2.dilate(seed, np.ones((5, 5), np.uint8)), loose)
    return cv2.dilate(cv2.bitwise_or(mask, seed), np.ones((3, 3), np.uint8), iterations=1)


def guess_quads(photo, roofs, fill=True):
    """在航拍图里找屋顶当初始绿框：多个亮度阈值下找“亮、灰、接近四边形”的大块（彩钢瓦屋面的特征）。
    找不到的屋面放一个小框在图上方，让用户拖。返回 [[x,y]*4]：后左、后右、前右、前左。"""
    import cv2
    img = cv2.imread(photo)
    H, W = img.shape[:2]
    red = red_mask(img)
    boxes = []   # 照片上已经用红框圈好的屋面：直接当绿框（最准）
    if red.any():
        cs, _ = cv2.findContours(cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8)), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cs:
            hull = cv2.convexHull(c)
            a = cv2.contourArea(hull)
            if W * H * 0.01 < a < W * H * 0.9:
                ap = cv2.approxPolyDP(hull, 0.04 * cv2.arcLength(hull, True), True)
                q = ap.reshape(-1, 2) if len(ap) == 4 else cv2.boxPoints(cv2.minAreaRect(hull))
                boxes.append((a, order_quad(q)))
        img = cv2.inpaint(img, red, 4, cv2.INPAINT_TELEA)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY); sat = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)[:, :, 1]
    cands = []
    for pct in range(55, 96, 5):
        m = ((gray >= np.percentile(gray, pct)) & (sat < 60)).astype(np.uint8) * 255
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cs:
            a = cv2.contourArea(c)
            if a < W * H * 0.004 or a > W * H * 0.6:   # 太小是杂物；太大是整张图
                continue
            hull = cv2.convexHull(c)
            sol = a / max(cv2.contourArea(hull), 1)
            ap = cv2.approxPolyDP(hull, 0.03 * cv2.arcLength(hull, True), True)
            if len(ap) == 4 and sol > 0.85:
                q = order_quad(ap.reshape(-1, 2))
                if not any(abs(x[0] - a) / a < 0.15 and math.dist(np.mean(x[1], 0), np.mean(q, 0)) < 0.05 * W for x in cands):
                    cands.append((a, q))
    cands.sort(key=lambda x: -x[0])
    boxes.sort(key=lambda x: -x[0])
    # 红框优先；再补亮色屋顶，去掉互相包含的（同一屋顶不同阈值 / 已在红框里）
    picked = list(boxes[:len(roofs)])
    for a, q in cands:
        cx, cy = np.mean(q, 0)
        if all(cv2.pointPolygonTest(np.float32(p_), (float(cx), float(cy)), False) < 0 for _, p_ in picked):
            picked.append((a, q))
    out = []
    order = sorted(range(len(roofs)), key=lambda i: -roofs[i]["L"] * roofs[i]["W"])
    for k, i in enumerate(order):
        if k < len(picked):
            out.append((i, picked[k][1]))
        elif fill:
            cx, cy, w, h = W * (0.3 + 0.15 * k), H * 0.12, W * 0.12, H * 0.05
            out.append((i, [[cx - w, cy - h], [cx + w, cy - h], [cx + w, cy + h], [cx - w, cy + h]]))
    out.sort(key=lambda x: x[0])
    res = []
    for (i, q) in out:   # 明显狭长的屋面：让绿框上边（粗线 = 长边）落在框的长边上
        r = roofs[i]; ratio = max(r["L"], r["W"]) / max(min(r["L"], r["W"]), 0.1)
        e01 = math.dist(q[0], q[1]) + math.dist(q[2], q[3]); e12 = math.dist(q[1], q[2]) + math.dist(q[3], q[0])
        if ratio > 1.6 and e12 > e01 * 1.3:
            q = q[1:] + q[:1]
        res.append([list(map(float, p)) for p in q])
    return res


def order_quad(q):
    q = np.float32(q)
    s = q.sum(1); d = np.diff(q, axis=1).ravel()
    tl, br, tr, bl = q[np.argmin(s)], q[np.argmax(s)], q[np.argmin(d)], q[np.argmax(d)]
    return [[float(tl[0]), float(tl[1])], [float(tr[0]), float(tr[1])], [float(br[0]), float(br[1])], [float(bl[0]), float(bl[1])]]


def _prep_photo(photo, upscale_to=1800):
    """读航拍图：小图放大（最多 4 倍）+ 锐化，擦掉手画的红框。返回 (PIL RGBA, 放大倍数)。"""
    import cv2
    from PIL import Image
    img = cv2.imread(photo)
    K = max(1, min(4, int(round(upscale_to / max(img.shape[:2])))))
    mask = red_mask(img)
    if K > 1:
        img = cv2.resize(img, None, fx=K, fy=K, interpolation=cv2.INTER_LANCZOS4)
        mask = cv2.resize(mask, None, fx=K, fy=K, interpolation=cv2.INTER_NEAREST)
    if mask.any():
        img = cv2.inpaint(img, cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=1), 4, cv2.INPAINT_TELEA)
    if K > 1:
        img = cv2.addWeighted(img, 1.5, cv2.GaussianBlur(img, (0, 0), 2.0), -0.5, 0)
    return Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)).convert("RGBA"), K


def _font(bold, s):
    from PIL import ImageFont
    for n in (("arialbd.ttf", "DejaVuSans-Bold.ttf") if bold else ("arial.ttf", "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(n, s)
        except OSError:
            pass
    return ImageFont.load_default()


def paint(base, polys, labels, out_png, info, kwp):
    """把组件（每块 4 个像素点）逐块画到底图上 + 标签 + 底部白条 + 前后对比。
    labels: [(cx, cy, 第一行, 第二行)]；info: client, address, inverters, n_modules, module_txt（不给就用默认组件）。"""
    from PIL import Image, ImageDraw, ImageFilter
    before = base.copy()
    W, H = base.size
    SS = 2
    ov = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0)); sh = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d, ds = ImageDraw.Draw(ov), ImageDraw.Draw(sh)
    lerp = lambda a, b_, t: (a[0] + (b_[0] - a[0]) * t, a[1] + (b_[1] - a[1]) * t)
    edge = max(1, SS if W > 1500 else 1)
    for q in polys:
        pts = [(float(x) * SS, float(y) * SS) for x, y in q]
        ds.polygon([(x + 1.5 * SS, y + 2 * SS) for x, y in pts], fill=(0, 0, 0, 90))
        cx = sum(p[0] for p in pts) / 4 / (W * SS); cy = sum(p[1] for p in pts) / 4 / (H * SS)
        top = int(28 + 22 * (0.55 * cx + 0.45 * (1 - cy)))
        d.polygon(pts, fill=(top - 6, top + 4, top + 32, 255))
        a0, a1, a2, a3 = pts if math.dist(pts[0], pts[1]) <= math.dist(pts[1], pts[2]) else [pts[1], pts[2], pts[3], pts[0]]   # a0->a1 短边
        if math.dist(a0, a3) > 6 * SS:   # 太小的就不画电池片线
            for t in (1 / 3, 2 / 3):
                d.line([lerp(a0, a1, t), lerp(a3, a2, t)], fill=(70, 90, 130, 160), width=1)
            d.line([lerp(a0, a3, 0.5), lerp(a1, a2, 0.5)], fill=(150, 160, 180, 200), width=1)
        d.polygon(pts, outline=(196, 202, 210, 255), width=edge)
    sh = sh.filter(ImageFilter.GaussianBlur(1.5 * SS)).resize((W, H), Image.LANCZOS)
    ov = ov.resize((W, H), Image.LANCZOS)
    out = Image.alpha_composite(Image.alpha_composite(base, sh), ov)
    dr = ImageDraw.Draw(out)
    fs = max(18, W // 60)
    placed = []
    for cx, cy, l1, l2 in labels:
        f1, f2 = _font(True, fs), _font(False, int(fs * 0.8))
        w = max(dr.textlength(l1, font=f1), dr.textlength(l2, font=f2)) + 28
        x = min(W - w - 10, cx + W * 0.06); y = max(10, cy - H * 0.12)
        while any(abs(y - py) < fs * 3 and abs(x - px) < w for px, py in placed):   # 标签别叠在一起
            y += fs * 3
        placed.append((x, y))
        dr.line([(cx, cy), (x + w / 2, y + fs * 2.6)], fill=(255, 255, 255, 230), width=3)
        dr.ellipse((cx - 7, cy - 7, cx + 7, cy + 7), fill=(227, 32, 27, 255), outline="white", width=2)
        dr.rounded_rectangle((x, y, x + w, y + fs * 2.7), 10, fill=(10, 30, 60, 215), outline=(255, 255, 255, 230), width=2)
        dr.text((x + 14, y + fs * 0.25), l1, font=f1, fill="white")
        dr.text((x + 14, y + fs * 1.5), l2, font=f2, fill=(255, 214, 90))
    bar = int(W * 0.1)
    final = Image.new("RGB", (W, H + bar), "white")
    final.paste(out.convert("RGB"), (0, 0))
    fd = ImageDraw.Draw(final)
    fd.rectangle((0, H, W, H + 8), fill=(227, 32, 27))
    logo = os.path.join(ASSETS, "antares_logo.png")
    if os.path.exists(logo):
        lg = Image.open(logo).convert("RGBA"); lw = int(W * 0.2); lg = lg.resize((lw, int(lw * lg.size[1] / lg.size[0])), Image.LANCZOS)
        final.paste(lg, (W - lw - 30, H + int(bar * 0.25)), lg)
    invs = " + ".join(f"{v} x {k}" for k, v in (info.get("inverters") or {}).items())
    mod = info.get("module_txt") or f"{MODULE['brand']} {MODULE['name']}"
    cap = f"{kwp / 1000:,.2f} MWp" if kwp >= 10000 else f"{kwp:,.2f} kWp"
    kind = info.get("kind", "ROOFTOP")
    fd.text((30, H + bar * 0.14), f"PROPOSED {cap} {kind + ' ' if kind else ''}SOLAR PV SYSTEM", font=_font(True, int(bar * 0.22)), fill=(10, 30, 60))
    fd.text((30, H + bar * 0.47), (info.get("client") or "").upper() + (f"  |  {info['address'].upper()}" if info.get("address") else ""), font=_font(False, int(bar * 0.15)), fill=(40, 40, 40))
    fd.text((30, H + bar * 0.74), f"{info.get('n_modules', 0):,} x {mod}  |  " + (f"SUNGROW {invs}  |  " if invs else "") + "ARTIST'S IMPRESSION - FOR PROPOSAL ONLY",
            font=_font(False, int(bar * 0.11)), fill=(90, 90, 90))
    final.save(out_png)
    pair = Image.new("RGB", (W * 2 + 30, H + 90), "white")
    pair.paste(before.convert("RGB"), (0, 90)); pair.paste(out.convert("RGB"), (W + 30, 90))
    pd = ImageDraw.Draw(pair)
    pd.text((20, 22), "BEFORE - EXISTING", font=_font(True, 42), fill=(10, 30, 60))
    pd.text((W + 50, 22), f"AFTER - {cap} {kind + ' ' if kind else ''}PV", font=_font(True, 42), fill=(10, 30, 60))
    pair_png = out_png[:-4] + "_前后对比.png"
    pair.save(pair_png)
    return out_png, pair_png


def render(photo, roofs, quads, out_png, info, kwp):
    """quads[i]: 屋面 i 在照片上的四个角（后左、后右、前右、前左；“前”= 离镜头近的那条长边）。"""
    import cv2
    base, K = _prep_photo(photo)
    polys, labels = [], []
    for rf, q in zip(roofs, quads):
        Lr, Wr = rf["L"], rf["W"]
        Hm = cv2.getPerspectiveTransform(np.float32([(0, Wr), (Lr, Wr), (Lr, 0), (0, 0)]), np.float32(q) * K)
        for u, v, du, dv, s in rf["mods"]:
            polys.append(cv2.perspectiveTransform(np.float32([(u, v), (u + du, v), (u + du, v + dv), (u, v + dv)]).reshape(-1, 1, 2), Hm).reshape(-1, 2))
        labels.append((sum(p[0] for p in q) / 4 * K, sum(p[1] for p in q) / 4 * K,
                       f"ROOF {rf['tag']} - {rf['name'][:24].upper()}", f"{len(rf['mods'])} x {MODULE['wp']} Wp  |  {rf['kwp']:.2f} kWp"))
    return paint(base, polys, labels, out_png, info, kwp)


# ------------------------------------------------------------------ 只有航拍图 ----
def _edges(q):
    """四边形 q0..q3（q0->q1 = 长边）的平均长、宽。"""
    return (math.dist(q[0], q[1]) + math.dist(q[2], q[3])) / 2, (math.dist(q[1], q[2]) + math.dist(q[3], q[0])) / 2


def guess_roofs(photo, n=3):
    """没有 CAD 时的初始绿框：红框 / 亮灰色大四边形，最多 n 个，太小的（<最大的 1/4）不要。粗线（q0->q1）放在长边上。"""
    try:
        qs = guess_quads(photo, [{"L": 1, "W": 1}] * n, fill=False)
    except Exception:
        return []
    area = lambda q: _area(q)
    qs = [q for q in qs if area(q) > 0]
    if qs:
        big = max(area(q) for q in qs)
        qs = [q for q in qs if area(q) >= big / 4]
    out = []
    for q in qs:
        l, w = _edges(q)
        out.append(q[1:] + q[:1] if w > l * 1.05 else q)
    return out


def photo_homography(roofs):
    """roofs: [{"quad": 4 点像素（后左、后右、前右、前左）, "L": 米或 None, "W": 米或 None}]。
    取第一个长宽都填了的屋面当基准（只填了一个就按照片上的长宽比估另一个，正上方拍的才准），
    求 照片像素 -> 地面米（y 朝上，基准屋面前左角为原点）的单应矩阵。返回 (H, 基准序号, L, W)。"""
    import cv2
    ref = next((r for r in roofs if r.get("L") and r.get("W")), None)
    if ref:
        L, W = float(ref["L"]), float(ref["W"])
    else:
        ref = next((r for r in roofs if r.get("L") or r.get("W")), None)
        if not ref:
            raise ValueError("至少填一个屋面的长度（谷歌地图右键「测量距离」，或问业主要尺寸）")
        pl, pw = _edges(ref["quad"])
        L, W = (float(ref["L"]), float(ref["L"]) * pw / pl) if ref.get("L") else (float(ref["W"]) * pl / pw, float(ref["W"]))
    q = ref["quad"]
    H = cv2.getPerspectiveTransform(np.float32([q[3], q[2], q[1], q[0]]), np.float32([(0, 0), (L, 0), (L, W), (0, W)]))
    return H, roofs.index(ref), L, W


def px2m(H, pts):
    import cv2
    return cv2.perspectiveTransform(np.float64(pts).reshape(-1, 1, 2), np.float64(H)).reshape(-1, 2)


def photo_buildings(roofs, H, ref_i, refL, refW):
    """把框好的屋面换成和 CAD 建筑一样的结构（cx, cy, angle, L, W, pts 都是米），另带 quad（像素，q0->q1 = 长边）。
    填了的尺寸优先；没填的按透视算。"""
    out = []
    for i, r in enumerate(roofs):
        q = [[float(x), float(y)] for x, y in r["quad"]]
        w = px2m(H, q)
        eL, eW = _edges(w)
        L = float(r.get("L") or (refL if i == ref_i else eL))
        W = float(r.get("W") or (refW if i == ref_i else eW))
        if W > L:   # 让 q0->q1 永远是长边
            q = q[1:] + q[:1]; w = np.roll(w, -1, axis=0); L, W = W, L
        eu = (w[2] - w[3]) + (w[1] - w[0])
        ang = math.degrees(math.atan2(eu[1], eu[0])) % 360
        cx, cy = w.mean(0)
        ridge = r.get("ridge") if r.get("ridge") in ("long", "short", "flat") else "long"
        out.append({"id": i + 1, "name": (r.get("name") or "").strip()[:40], "L": round(L, 2), "W": round(W, 2), "angle": ang,
                    "cx": float(cx), "cy": float(cy), "area": round(L * W, 1), "layer": "PHOTO", "pts": [tuple(map(float, p)) for p in w],
                    "suggest": True, "future": False, "quad": q, "ridge": ridge})
    return out


def photo_north(H, quad, up="N"):
    """照片正上方是哪个方向 -> 米坐标里正北的数学角。谷歌卫星截图都是北朝上。"""
    vec = {"N": (0, -1), "E": (-1, 0), "S": (0, 1), "W": (1, 0)}.get(up, (0, -1))
    cx, cy = np.mean(np.float64(quad), 0)
    a, b = px2m(H, [(cx, cy), (cx + vec[0] * 30, cy + vec[1] * 30)])
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))


def ortho_base(photo, H, bldgs, out_jpg, margin=25.0, max_px=2500):
    """按单应矩阵把航拍图校正成正射底图（米坐标），范围 = 所有屋面外扩 margin 米。返回 (路径, (x0, y0, x1, y1))。"""
    import cv2
    pts = np.float64([p for b in bldgs for p in b["pts"]])
    x0, y0 = pts.min(0) - margin
    x1, y1 = pts.max(0) + margin
    k = min(12.0, max_px / max(x1 - x0, y1 - y0))
    Wo, Ho = int((x1 - x0) * k), int((y1 - y0) * k)
    M = np.array([[k, 0, -x0 * k], [0, -k, y1 * k], [0, 0, 1]]) @ np.float64(H)
    img = cv2.imread(photo)
    red = red_mask(img)
    if red.any():
        img = cv2.inpaint(img, red, 4, cv2.INPAINT_TELEA)
    out = cv2.warpPerspective(img, M, (Wo, Ho), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=(242, 244, 244))
    Mi = np.linalg.inv(M)   # 斜拍图地平线以外的点会映射到镜头背后（分母 <= 0）：涂成底色
    yy, xx = np.mgrid[0:Ho, 0:Wo]
    den = Mi[2, 0] * xx + Mi[2, 1] * yy + Mi[2, 2]
    out[den <= 0] = (242, 244, 244)
    cv2.imwrite(out_jpg, out, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return out_jpg, (float(x0), float(y0), float(x1), float(y1))


# ------------------------------------------------------------------ 屋顶风机 ----
def roof_homography(quad, L, W, k=1.0):
    """屋面 (u, v) 米 × k -> 照片像素。和 render 同一个约定：(0, W)=q0 后左，(L, W)=q1，(L, 0)=q2，(0, 0)=q3 前左。"""
    import cv2
    return cv2.getPerspectiveTransform(np.float32([(0, W * k), (L * k, W * k), (L * k, 0), (0, 0)]), np.float32(quad))


def detect_fans(img, quad, L, W, k=20.0):
    """在航拍图的这个屋面里找涡轮风机：把屋面校正成正视图（k 像素/米），找比周围暗、0.6–4.5 m 大小的团块。
    img = cv2 BGR 图（已擦掉红框）。返回 [(u, v)] 米。"""
    import cv2
    k = min(k, 3000 / max(L, W))
    Wp, Hp = int(L * k), int(W * k)
    Hr = cv2.getPerspectiveTransform(np.float32([(0, 0), (Wp, 0), (Wp, Hp), (0, Hp)]), np.float32(quad))   # 正视图像素 -> 照片（行 0 = 后边）
    roof = cv2.warpPerspective(img, Hr, (Wp, Hp), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR)
    g = cv2.cvtColor(roof, cv2.COLOR_BGR2GRAY)
    diff = cv2.subtract(cv2.medianBlur(g, int(3 * k) | 1), g)
    m = (diff > 35).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, int(0.45 * k)),) * 2))   # 去掉瓦楞线、接缝
    grp = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, int(1.0 * k)),) * 2))   # 风机本体和影子并成一个
    n, lab, st, _ = cv2.connectedComponentsWithStats(grp)
    out = []
    for i in range(1, n):
        x, y, w, h, _ = st[i]
        sel = (lab == i) & (m > 0)
        if sel.sum() < 0.6 * k * k or max(w, h) > 4.5 * k:
            continue
        ys, xs = np.nonzero(sel)
        cx, cy = xs.mean(), ys.mean()
        if 0.5 * k < cx < Wp - 0.5 * k and 0.5 * k < cy < Hp - 0.5 * k:
            out.append((round(float(cx / k), 2), round(float(W - cy / k), 2)))
    return out


def fans_to_px(quad, L, W, uvs):
    import cv2
    if not uvs:
        return []
    return [[round(float(x), 1), round(float(y), 1)] for x, y in
            cv2.perspectiveTransform(np.float64(uvs).reshape(-1, 1, 2), np.float64(roof_homography(quad, L, W))).reshape(-1, 2)]


def px_to_fans(quad, L, W, pts):
    """照片上点的位置 -> 这个屋面里的 (u, v)；不在屋面里的不要。"""
    import cv2
    if not pts:
        return []
    uv = cv2.perspectiveTransform(np.float64(pts).reshape(-1, 1, 2), np.linalg.inv(np.float64(roof_homography(quad, L, W)))).reshape(-1, 2)
    return [(round(float(u), 2), round(float(v), 2)) for u, v in uv if 0 <= u <= L and 0 <= v <= W]


def merge_fans(auto, add, dele, tol=1.2):
    """自动找到的 - 用户点掉的（tol 米内） + 用户点上的。"""
    keep = [a for a in auto if all(math.dist(a, d) > tol for d in dele)]
    return keep + [a for a in add if all(math.dist(a, k) > 0.3 for k in keep)]


# ------------------------------------------------------------------ 工程师出的 PDF 图纸 ----
PDF_RE = {
    "kwp": r"DC\s+SYSTEM\s+CAPACITY\s*(?:\([^)]*\)\s*)?([\d,]+\.?\d*\s*[kM])Wp",
    "modules": r"TOTAL\s+PV\s+MODULES?\s*(?:\([^)]*\)\s*)?([\d,]+)\s*PCS",
    "strings": r"NO\.?\s+OF\s+STRINGS?\s*(?:\([^)]*\)\s*)?([\d,]+)",
    "kwac": r"TOTAL\s+INVERTER\s+AC\s+CAPACITY\s*(?:\([^)]*\)\s*)?([\d,]+\.?\d*\s*[kM])Wac",
    "dcac": r"DC\s*/?\s*AC\s+RATIO\s*([\d.]+)",
    "wp": r"(\d{3})\s*Wp\b",
    "model": r"PV\s+MODULE\s+MODEL\s*\n?\s*([^\n]+)",
    "coord": r"COORDINATE\s*\n?\s*(-?\d+\.\d+)\s*,\s*(-?\d+\.\d+)",
    "drawing_no": r"\b([A-Z]{2}\d{2,3}(?:-[A-Z0-9]+){2,})\b",
}


def _is_blue(c):
    return c is not None and len(c) >= 3 and c[2] > 0.35 and c[2] - c[0] > 0.2


def _mesh_modules(mesh, text):
    """CAD 实心填充导出的组件（一块组件 = 一个深蓝三角形 + 几个浅蓝三角形）。
    深蓝那种每块组件正好一个 → 用它数块数；所有蓝三角形画成掩膜 → 连通块 = 一排排支架；
    每排按块数和组件长宽比（2.1）切成一格一格。返回 (组件四角列表, (短边, 长边)) 或 None。"""
    import cv2
    by = {}
    for c, tris in mesh:
        by.setdefault(c, []).append(tris)
    dark = min((c for c in by if len(by[c]) >= 20), key=sum, default=None)
    if dark is None:
        return None
    marks = np.float64([np.mean([p for t in tris for p in t], 0) for tris in by[dark]])
    allp = np.float64([p for c in by for tris in by[c] for t in tris for p in t])
    sz = np.median([np.ptp(np.float64([p for t in tris for p in t]), 0).max() for tris in by[dark][:500]])
    x0, y0 = allp.min(0) - sz; x1, y1 = allp.max(0) + sz
    s = min(6.0 / max(sz, 1e-3), math.sqrt(2.5e7 / max((x1 - x0) * (y1 - y0), 1e-6)))
    W, H = int((x1 - x0) * s) + 2, int((y1 - y0) * s) + 2
    mask = np.zeros((H, W), np.uint8)
    for c in by:
        tri = np.int32([[((x - x0) * s, (y - y0) * s) for x, y in t] for tris in by[c] for t in tris])
        cv2.fillPoly(mask, list(tri), 255)
    mask = cv2.dilate(mask, np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask)
    ij = ((marks - [x0, y0]) * s).astype(int)
    li = lab[np.clip(ij[:, 1], 0, H - 1), np.clip(ij[:, 0], 0, W - 1)]
    A, mods, sizes = 2.1, [], []
    for L_ in np.unique(li):
        if L_ == 0:
            continue
        k = int((li == L_).sum())
        bx, by_, bw, bh = st[L_, :4]
        ys, xs = np.nonzero(lab[by_:by_ + bh, bx:bx + bw] == L_)
        xs, ys = xs + bx, ys + by_
        (cx, cy), (w, h), ang = cv2.minAreaRect(np.float32(np.c_[xs, ys]))
        if w < h:
            w, h, ang = h, w, ang + 90
        Lm = math.sqrt(w * h * A / k)   # 组件长边（像素）
        best_ = None
        for along_h in (True, False):   # 组件长边沿排的短向（竖放）或长向（横放）
            r = max(1, round(h / (Lm if along_h else Lm / A)))
            c = math.ceil(k / r)
            err = abs(h / r - (Lm if along_h else Lm / A)) / Lm
            if not best_ or err < best_[0]:
                best_ = (err, r, c, along_h)
        _, r, c, along_h = best_
        cw, ch = w / c, h / r
        sizes.append(sorted((cw / s, ch / s)))
        t = math.radians(ang); ux, uy = math.cos(t), math.sin(t); vx, vy = -uy, ux
        for q in range(k):
            i, j = q % c, q // c
            u0, v0 = -w / 2 + i * cw, -h / 2 + j * ch
            pts = [(u0, v0), (u0 + cw, v0), (u0 + cw, v0 + ch), (u0, v0 + ch)]
            mods.append([[round((cx + u * ux + v * vx) / s + x0, 2), round((cy + u * uy + v * vy) / s + y0, 2)] for u, v in pts])
    if not mods:
        return None
    sizes = np.float64(sizes)
    return mods, (float(np.median(sizes[:, 0])), float(np.median(sizes[:, 1])))


def pdf_layout(pdf_path):
    """从工程师 / 别人出的排布图 PDF 里读：组件（矢量小矩形，蓝色）、底图（卫星图）、SITE INFORMATION 的数字。
    组件坐标是 PDF 点（y 朝下）。读不出组件（扫描件 / 整块填色）就报错，让用户要矢量 PDF 或 CAD。"""
    import pymupdf as fitz
    doc = fitz.open(pdf_path)
    best = None
    import cv2
    for pno, pg in enumerate(doc):
        cands, blues, mesh = [], [], []
        area_max = pg.rect.width * pg.rect.height * 0.002
        for dr in pg.get_drawings():
            fill = dr.get("fill")
            blue = _is_blue(fill)
            if blue:
                r = dr["rect"]; blues.append(((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))
            its = dr["items"]
            shapes = []
            if blue and len(its) in (3, 6) and all(it[0] == "l" for it in its):
                # CAD 导出的实心填充：一块组件拆成好几个填色三角形（地面电站 / 斜着排的阵列常见）
                mesh.append((tuple(round(x, 2) for x in fill[:3]), [[(it[1].x, it[1].y) for it in its[k:k + 3]] for k in range(0, len(its), 3)]))
                continue
            if its and all(it[0] == "l" for it in its) and 3 <= len(its) <= 4:   # 用 4 条线画的框（比如本工具自己出的图）
                shapes.append([(it[1].x, it[1].y) for it in its] + [(its[-1][2].x, its[-1][2].y)])
            else:
                for it in its:
                    if it[0] == "re":
                        r = it[1]; shapes.append([(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)])
                    elif it[0] == "qu":
                        q = it[1]; shapes.append([(q.ul.x, q.ul.y), (q.ur.x, q.ur.y), (q.lr.x, q.lr.y), (q.ll.x, q.ll.y)])
            for pts in shapes:
                if len(pts) == 4:
                    a, b = math.dist(pts[0], pts[1]), math.dist(pts[1], pts[2])
                else:   # 多边形 → 最小外接矩形（斜着排的阵列也认）
                    (cx, cy), (a, b), ang = cv2.minAreaRect(np.float32(pts))
                    if a * b <= 0:
                        continue
                    pts = [tuple(map(float, p)) for p in cv2.boxPoints(((cx, cy), (a, b), ang))]
                lo, hi = min(a, b), max(a, b)
                if lo < 0.2 or hi / lo < 1.6 or hi / lo > 2.8 or a * b > area_max:
                    continue
                cands.append((pts, lo, hi, blue))
        if len(mesh) >= 20:
            m = _mesh_modules(mesh, pg.get_text())
            if m and (not best or len(m[0]) > len(best[1])):
                best = (pno, m[0], m[1])
        if not cands:
            continue
        # 组件 = 自己是蓝色的，或者里面有蓝色填充的小块；尺寸取最多的那种（按比例分档，小比例尺的图也行）
        grid = {}
        g = max(1.0, sorted(c[2] for c in cands)[len(cands) // 2])
        for x, y in blues:
            grid.setdefault((int(x // g), int(y // g)), []).append((x, y))
        def has_blue(pts):
            xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
            x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
            for i in range(int(x0 // g), int(x1 // g) + 1):
                for j in range(int(y0 // g), int(y1 // g) + 1):
                    for x, y in grid.get((i, j), ()):
                        if x0 < x < x1 and y0 < y < y1:
                            return True
            return False
        mods = [c for c in cands if c[3] or has_blue(c[0])]
        if not mods:
            continue
        bin_ = lambda v: round(math.log(v) * 20)
        kb = Counter((bin_(c[1]), bin_(c[2])) for c in mods).most_common(1)[0][0]
        same = [c for c in mods if (bin_(c[1]), bin_(c[2])) == kb]
        size = (sorted(c[1] for c in same)[len(same) // 2], sorted(c[2] for c in same)[len(same) // 2])
        keep, seen = [], {}
        d = size[0] * 0.3
        for pts, lo, hi, _ in mods:
            if abs(lo - size[0]) > size[0] * 0.15 or abs(hi - size[1]) > size[1] * 0.15:
                continue
            cx = sum(p[0] for p in pts) / 4; cy = sum(p[1] for p in pts) / 4
            k = (int(cx // d), int(cy // d))
            if any(abs(cx - x) < d and abs(cy - y) < d for i in (-1, 0, 1) for j in (-1, 0, 1) for x, y in seen.get((k[0] + i, k[1] + j), ())):
                continue
            seen.setdefault(k, []).append((cx, cy)); keep.append([[round(x, 2), round(y, 2)] for x, y in pts])
        if not best or len(keep) > len(best[1]):
            best = (pno, keep, size)
    if not best:
        raise ValueError("这份 PDF 里读不出组件（可能是扫描件，或组件不是一块块画的）。请要工程师的矢量 PDF 或 CAD。")
    pno, mods, size = best
    pg = doc[pno]
    text = pg.get_text()
    info = {}
    for k, rx in PDF_RE.items():
        m = re.search(rx, text, re.I)
        if m:
            info[k] = m.groups() if k == "coord" else m.group(1).strip()
    for k in ("kwp", "kwac", "dcac"):
        if k in info:
            try:
                v = info[k].replace(",", "").strip()
                info[k] = float(v.rstrip("kKmM").strip()) * (1000 if v[-1:] in "mM" else 1)
            except ValueError:
                info.pop(k)
    for k in ("modules", "strings", "wp"):
        if k in info:
            info[k] = int(str(info[k]).replace(",", ""))
    info["inverters"] = {m.group(1).upper(): int(m.group(2)) for m in re.finditer(r"(SG\d+[A-Z0-9-]*)\s*-\s*(\d+)\s*UNITS?", text, re.I)}
    m = re.search(r"PROPOSAL FOR A[\s\S]{0,400}?\.(?:\s|$)", text)
    info["project"] = " ".join(m.group(0).split()) if m else ""
    info["kind"] = "GROUND-MOUNTED" if re.search(r"GROUND[\s-]*MOUNT|QUARRY|\bMINE\b|SOLAR\s+FARM|LSS", text, re.I) else ("ROOFTOP" if re.search(r"ROOF\s*TOP|ROOF\s+MOUNT|METAL\s+DECK", text, re.I) else "")
    # 底图：盖住组件最多的那张图片；图例里的组件符号（在底图外）不算
    ctr = lambda q: (sum(p[0] for p in q) / 4, sum(p[1] for p in q) / 4)
    base = None
    for im in pg.get_images(full=True):
        for r in pg.get_image_rects(im[0]):
            n_in = sum(1 for q in mods if r.x0 <= ctr(q)[0] <= r.x1 and r.y0 <= ctr(q)[1] <= r.y1)
            if n_in > len(mods) * 0.5 and (not base or n_in > base[2]):
                base = (im[0], (r.x0, r.y0, r.x1, r.y1), n_in)
    if base:
        x0, y0, x1, y1 = base[1]
        mods = [q for q in mods if x0 <= ctr(q)[0] <= x1 and y0 <= ctr(q)[1] <= y1]
    else:   # 没底图：图例框（LEGEND 字下面那块）里的组件符号不算
        for rr in pg.search_for("LEGEND"):
            lx, ly0, ly1 = rr.x0 - 15, rr.y0 - 10, rr.y0 + pg.rect.height * 0.3
            mods = [q for q in mods if not (ctr(q)[0] > lx and ly0 < ctr(q)[1] < ly1)]
    if not mods:
        raise ValueError("这份 PDF 里读不出组件（只找到图例里的符号）。请要工程师的矢量 PDF 或 CAD。")
    info["per_line"] = bool(re.search(r"(?:FOR|PER)\s+EACH\s+(?:LINE|BLOCK|PHASE|ZONE)|PER\s+(?:LINE|BLOCK)", text, re.I))
    if not base and len(mods) > 50:   # 没底图：去掉零星一两块（多半是图例符号）
        mods = [mods[k] for g in pdf_clusters(mods, size) if len(g) > 2 for k in g]
    xs = [p[0] for q in mods for p in q]; ys = [p[1] for q in mods for p in q]
    bbox = (min(xs), min(ys), max(xs), max(ys))
    return {"page": pno, "page_size": (pg.rect.width, pg.rect.height), "mods": mods, "size": size, "bbox": bbox,
            "info": info, "base_xref": base[0] if base else None, "base_rect": base[1] if base else None}


def pdf_checks(lay):
    """图上数的组件、写的数字之间对一对。返回 [(ok, 说明)]。"""
    i, n, out = lay["info"], len(lay["mods"]), []
    if i.get("modules") and i.get("per_line") and n != i["modules"] and n % i["modules"] == 0:
        out.append((True, f"图上画了 {n:,} 块 = 表里每条 LINE {i['modules']:,} 块 × {n // i['modules']}（表是按一条 LINE 写的，kWp 按全图算）"))
    elif i.get("modules"):
        out.append((i["modules"] == n, f"图上画了 {n:,} 块组件，表里写 {i['modules']:,} 块" + ("" if i["modules"] == n else f"（差 {n - i['modules']:+,} 块）")))
    else:
        out.append((None, f"图上画了 {n:,} 块组件（表里没读到 TOTAL PV MODULE）"))
    if i.get("wp") and i.get("kwp"):
        calc = (i.get("modules") or n) * i["wp"] / 1000
        out.append((abs(calc - i["kwp"]) < 0.01 * i["kwp"], f"{i.get('modules') or n:,} 块 × {i['wp']} Wp = {calc:,.2f} kWp，表里写 {i['kwp']:,.2f} kWp"))
    if i.get("kwp") and i.get("kwac") and i.get("dcac"):
        r = i["kwp"] / i["kwac"]
        out.append((abs(r - i["dcac"]) < 0.015, f"DC/AC = {i['kwp']:,.2f} ÷ {i['kwac']:,.0f} = {r:.2f}，表里写 {i['dcac']}"))
    if i.get("inverters") and i.get("kwac"):
        kw = sum(int(re.search(r"SG(\d+)", k).group(1)) * v for k, v in i["inverters"].items())
        out.append((abs(kw - i["kwac"]) < 1, f"逆变器 {' + '.join(f'{v}×{k}' for k, v in i['inverters'].items())} = {kw} kWac，表里写 {i['kwac']:,.0f} kWac"))
    return out


def pdf_extract(pdf_path, lay, out_dir):
    """存两张图：整页预览 page.png（看图用）和底图 base.png（卫星图，出俯视效果图用）。"""
    import pymupdf as fitz
    doc = fitz.open(pdf_path)
    doc[lay["page"]].get_pixmap(dpi=110).save(os.path.join(out_dir, "page.png"))
    if lay["base_xref"]:
        pix = fitz.Pixmap(doc, lay["base_xref"])
        if pix.n - pix.alpha > 3:
            pix = fitz.Pixmap(fitz.csRGB, pix)
        if pix.alpha:
            pix = fitz.Pixmap(pix, 0)
        pix.save(os.path.join(out_dir, "base.png"))
        return os.path.join(out_dir, "base.png")
    return None


def pdf_clusters(mods, size):
    """组件按位置分区（隔开超过 2 块长边的算两块），给效果图贴标签用。返回 [[组件序号]]。"""
    import cv2
    pts = np.float64([[sum(p[0] for p in q) / 4, sum(p[1] for p in q) / 4] for q in mods])
    s = 2.0 / size[0]   # 1 个短边 = 2 像素
    x0, y0 = pts.min(0)
    W, H = int((pts[:, 0].max() - x0) * s) + 5, int((pts[:, 1].max() - y0) * s) + 5
    m = np.zeros((H, W), np.uint8)
    ij = ((pts - [x0, y0]) * s).astype(int) + 2
    m[ij[:, 1], ij[:, 0]] = 255
    m = cv2.dilate(m, np.ones((int(2.0 * size[1] * s) | 1,) * 2, np.uint8))
    n, lab = cv2.connectedComponents(m)
    groups = {}
    for k, (i, j) in enumerate(ij):
        groups.setdefault(lab[j, i], []).append(k)
    return sorted(groups.values(), key=len, reverse=True)


def pdf_base_render(base_png, lay, out_png, info, kwp, wp):
    """直接用 PDF 里的卫星底图出俯视效果图（不用点任何东西）。"""
    from PIL import Image
    im = Image.open(base_png)
    x0, y0, x1, y1 = lay["base_rect"]
    base, K = _prep_photo(base_png, upscale_to=2400)
    if max(base.size) > 2800:   # 卫星底图常常很大：缩到 2800，不然画几千块组件要一分钟
        f = 2800 / max(base.size)
        base = base.resize((round(base.size[0] * f), round(base.size[1] * f)), Image.LANCZOS); K *= f
    sx, sy = im.size[0] * K / (x1 - x0), im.size[1] * K / (y1 - y0)
    polys = [[((x - x0) * sx, (y - y0) * sy) for x, y in q] for q in lay["mods"]]
    return paint(base, polys, _pdf_labels(lay, polys, wp), out_png, info, kwp)


def _pdf_labels(lay, polys, wp):
    out = []
    for g_i, g in enumerate(pdf_clusters(lay["mods"], lay["size"])[:6]):
        cx = sum(sum(p[0] for p in polys[k]) / 4 for k in g) / len(g); cy = sum(sum(p[1] for p in polys[k]) / 4 for k in g) / len(g)
        out.append((cx, cy, f"AREA {chr(65 + g_i)}", f"{len(g):,} x {wp} Wp  |  {len(g) * wp / 1000:,.2f} kWp"))
    return out


def pdf_photo_render(photo, lay, quad, out_png, info, kwp, wp):
    """用航拍图出效果图：quad = 组件外框（PDF 上的矩形，左上、右上、右下、左下）在照片上的四个点。"""
    import cv2
    base, K = _prep_photo(photo)
    x0, y0, x1, y1 = lay["bbox"]
    Hm = cv2.getPerspectiveTransform(np.float32([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]), np.float32(quad) * K)
    polys = [cv2.perspectiveTransform(np.float32(q).reshape(-1, 1, 2), Hm).reshape(-1, 2) for q in lay["mods"]]
    return paint(base, polys, _pdf_labels(lay, polys, wp), out_png, info, kwp)


def pdf_guess_quad(base_png, lay, photo):
    """有卫星底图时，试着用特征点把底图对到航拍图上，自动给出四个点；对不上就返回 None（前端放个默认框让用户拖）。"""
    import cv2
    try:
        a = cv2.imread(base_png, cv2.IMREAD_GRAYSCALE); b = cv2.imread(photo, cv2.IMREAD_GRAYSCALE)
        sift = cv2.SIFT_create(4000)
        ka, da = sift.detectAndCompute(a, None); kb, db = sift.detectAndCompute(b, None)
        if da is None or db is None:
            return None
        mt = [m for m, n in cv2.BFMatcher().knnMatch(da, db, k=2) if m.distance < 0.75 * n.distance]
        if len(mt) < 20:
            return None
        Hm, inl = cv2.findHomography(np.float32([ka[m.queryIdx].pt for m in mt]), np.float32([kb[m.trainIdx].pt for m in mt]), cv2.RANSAC, 5.0)
        if Hm is None or inl.sum() < 20:
            return None
        bx0, by0, bx1, by1 = lay["base_rect"]
        sx, sy = a.shape[1] / (bx1 - bx0), a.shape[0] / (by1 - by0)
        x0, y0, x1, y1 = lay["bbox"]
        pts = np.float32([((x - bx0) * sx, (y - by0) * sy) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]).reshape(-1, 1, 2)
        q = cv2.perspectiveTransform(pts, Hm).reshape(-1, 2)
        h, w = b.shape
        if not all(-0.2 * w < x < 1.2 * w and -0.2 * h < y < 1.2 * h for x, y in q) or cv2.contourArea(q) < 0.01 * w * h:
            return None
        return [[float(x), float(y)] for x, y in q]
    except Exception:
        return None
