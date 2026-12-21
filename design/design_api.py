"""仪表盘「设计图纸」「效果图」的后端：server.py 只转发，逻辑都在这里和 design_engine.py。

/design-parse   拖入 CAD + 航拍图 -> 建筑清单（自动勾好建议装的屋面）+ 总图预览
                只拖航拍图 -> mode=photo：返回初始绿框，前端框屋面、填尺寸
                拖工程师出的 PDF 排布图（可带航拍图）-> mode=pdf：读组件和数字、核对，直接出效果图
/design-make    勾好的屋面 -> 排布 + A3 图纸 PDF；选了客户就存进 <客户>\\05-方案 并写回项目卡
                photo 模式：带 roofs（绿框 + 长宽），按透视量出其余屋面，底图用校正后的航拍图
/design-quads   效果图第一步：在航拍图上自动找屋面，给出绿框
/design-render  绿框确认后 -> 效果图 + 前后对比
/design-file    读本次任务里的图片 / PDF
"""
import base64, json, math, os, pickle, re, shutil, time

import design_engine as de

ALLOWED = (".pdf", ".dwg", ".dxf", ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")


def _save(d, name, obj):
    with open(os.path.join(d, name), "wb") as f:
        pickle.dump(obj, f)


def _load(d, name):
    with open(os.path.join(d, name), "rb") as f:
        return pickle.load(f)


def _card(card_path):
    if not card_path:
        return None
    try:
        return json.load(open(card_path, encoding="utf-8"))
    except Exception:
        return None


def _v(card, g, k):
    x = ((card or {}).get(g) or {}).get(k)
    return x.get("v") if isinstance(x, dict) else x


def parse(req, card_path=None):
    files = req.get("files") or []
    if not files:
        raise ValueError("请把 CAD（DWG/DXF）或航拍图拖进来")
    jid, d = de.new_job()
    cad = photo = pdf = None
    for f in files:
        name = os.path.basename(f.get("name") or "file")
        ext = os.path.splitext(name)[1].lower()
        if ext not in ALLOWED:
            continue
        safe = re.sub(r"[^\w.\-\u4e00-\u9fff]+", "_", name)
        p = os.path.join(d, safe)
        with open(p, "wb") as fh:
            fh.write(base64.b64decode(f["b64"]))
        if ext == ".pdf":
            pdf = pdf or p
        elif ext in (".dwg", ".dxf") and not cad:
            cad = p
        elif ext not in (".dwg", ".dxf") and not photo:
            from PIL import Image
            im = Image.open(p).convert("RGB")
            photo = os.path.join(d, "photo.png"); im.save(photo)
    card = _card(card_path)
    if pdf:
        return _parse_pdf(jid, d, pdf, photo, card)
    ll = re.findall(r"-?\d+\.\d+", str(_v(card, "customer", "lat_lon") or ""))
    hint = (float(ll[0]), float(ll[1])) if len(ll) >= 2 else None
    if not cad:
        if not photo:
            raise ValueError("没收到 CAD（.dwg / .dxf）或航拍图（.jpg / .png）")
        from PIL import Image
        w, h = Image.open(photo).size
        _save(d, "geo.pkl", {"mode": "photo", "polys": [], "texts": [], "bldgs": [], "north": 90.0, "cad_name": "",
                             "photo": photo, "lat": hint[0] if hint else None, "lon": hint[1] if hint else None})
        return {"job": jid, "mode": "photo", "photo": True, "w": w, "h": h, "quads": de.guess_roofs(photo),
                "lat": hint[0] if hint else None, "lon": hint[1] if hint else None, "latlon_how": "项目卡坐标" if hint else "",
                "client": _v(card, "customer", "name") or "", "address": _v(card, "customer", "address") or ""}
    dxf = de.to_dxf(cad)
    polys, texts = de.read_geometry(dxf)
    bl = de.buildings(polys, texts)
    if not bl:
        raise ValueError("CAD 里没找到建筑轮廓（闭合的建筑外框线）。请确认是总平面图。")
    north = de.north_angle(polys, texts)
    addr = str(_v(card, "customer", "address") or "") + " " + " ".join(s for L, s, x, y in texts if len(s) < 60)
    g = de.georef(bl[0]["cx"], bl[0]["cy"], hint, addr)
    lat, lon, how = (g[0], g[1], g[3]) if g else (hint[0], hint[1], "项目卡坐标") if hint else (None, None, "")
    _save(d, "geo.pkl", {"polys": polys, "texts": texts, "bldgs": bl, "north": north, "cad_name": os.path.basename(cad),
                         "photo": photo, "lat": lat, "lon": lon})
    de.site_preview(polys, bl, os.path.join(d, "site.png"))
    name = _v(card, "customer", "name") or ""
    return {"job": jid, "photo": bool(photo), "lat": lat, "lon": lon, "latlon_how": how, "north_found": north != 90.0,
            "client": name, "address": _v(card, "customer", "address") or "",
            "buildings": [{k: b[k] for k in ("id", "name", "L", "W", "area", "suggest")} for b in bl[:30]]}


def _parse_pdf(jid, d, pdf, photo, card):
    """工程师的 PDF 排布图：读组件 + 数字、核对，存好预览和卫星底图。"""
    lay = de.pdf_layout(pdf)
    base = de.pdf_extract(pdf, lay, d)
    checks = de.pdf_checks(lay)
    i = lay["info"]
    _save(d, "geo.pkl", {"mode": "pdf", "pdf": pdf, "pdf_name": os.path.basename(pdf), "photo": photo, "lay": lay, "base": base})
    x0, y0, x1, y1 = lay["bbox"]
    out = {"job": jid, "mode": "pdf", "photo": bool(photo), "base": bool(base), "info": i, "n_counted": len(lay["mods"]),
           "checks": [{"ok": ok, "t": t} for ok, t in checks], "client": _v(card, "customer", "name") or "",
           "address": _v(card, "customer", "address") or "",
           # 前端实时预览用：组件在外框里的相对坐标（0–1）
           "units": [[[round((x - x0) / (x1 - x0), 4), round((y - y0) / (y1 - y0), 4)] for x, y in q] for q in lay["mods"]],
           "aspect": (x1 - x0) / max(y1 - y0, 1e-6)}
    if photo:
        from PIL import Image
        out["w"], out["h"] = Image.open(photo).size
        out["quad"] = de.pdf_guess_quad(base, lay, photo) if base else None
    return out


def _pdf_render(d, G, req, card_path):
    lay, i = G["lay"], G["lay"]["info"]
    wp = i.get("wp") or de.MODULE["wp"]
    n = len(lay["mods"])
    kwp = round(n * wp / 1000, 2)   # 效果图和图上画的组件一致；和表里写的对不上时前端已提醒
    model = i.get("model") or ""
    info = {"client": req.get("client") or "", "address": req.get("address") or "", "inverters": i.get("inverters") or {},
            "n_modules": n, "module_txt": re.sub(r"\s+-\s+", " ", model).strip() or None, "kind": i.get("kind", "")}
    out_png = os.path.join(d, "render.png")
    if req.get("use") == "photo":
        if not G.get("photo"):
            raise ValueError("这次没拖航拍图")
        q = req.get("quad") or []
        if len(q) != 4:
            raise ValueError("四个点没放好")
        out, pair = de.pdf_photo_render(G["photo"], lay, q, out_png, info, kwp, wp)
    else:
        if not G.get("base"):
            raise ValueError("这份 PDF 里没有卫星底图，请把航拍图一起拖进来")
        out, pair = de.pdf_base_render(G["base"], lay, out_png, info, kwp, wp)
    saved = None
    if card_path:
        saved = [_to_client(card_path, out, f"效果图-{kwp:.0f}kWp", ".png"), _to_client(card_path, pair, f"效果图前后对比-{kwp:.0f}kWp", ".png")]
        c = json.load(open(card_path, encoding="utf-8"))
        today = time.strftime("%Y-%m-%d")
        c["design"] = {"date": today, "src": "工程师 PDF " + G["pdf_name"], "kwp": kwp, "n_modules": n, "module": model,
                       "inverters": [f"{v}× {k}" for k, v in (i.get("inverters") or {}).items()], "kwac": i.get("kwac"), "dcac": i.get("dcac"),
                       "pdf": G["pdf"], "render": saved[0]}
        site = c.setdefault("site", {})
        old = site.get("roof_kwp_max")
        if isinstance(old, dict) and old.get("v") not in (None, "") and old.get("src") not in ("design", "tbc", "assume", "calc"):
            site["roof_kwp_max_prev"] = old
        site["roof_kwp_max"] = {"v": kwp, "src": "design", "unit": "kWp", "note": f"工程师图纸 {G['pdf_name']}｜{n} 块（{today} 数的）"}
        json.dump(c, open(card_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return {"ok": True, "saved": saved, "kwp": kwp}


def make(req, card_path=None):
    d = de.job_dir(req.get("job"))
    G = _load(d, "geo.pkl")
    if G.get("mode") == "photo":
        G = _photo_roofs(d, G, req)
        picks = [{"id": b["id"], "ridge": b["ridge"]} for b in G["bldgs"]]
        keep, fpx = _keepouts(G["photo"], [(b["id"], b["quad"], b["L"], b["W"]) for b in G["bldgs"]], req)
    else:   # CAD：这时还没有屋面在照片上的位置，风机在出效果图那一步找，再重排
        picks = [p for p in req.get("picks") or [] if p.get("on", True)]
        keep, fpx = {}, None
    if not picks:
        raise ValueError("至少勾一个屋面")
    return _build(d, G, picks, req.get("info") or {}, keep, fpx, card_path)


def _keepouts(photo, roofs_geo, req):
    """每个屋面：自动找风机 - 用户点掉的 + 用户点上的。roofs_geo: [(建筑 id, 绿框, L, W)]。返回 ({id: [(u, v)]}, 照片像素列表)。"""
    import cv2
    img = cv2.imread(photo)
    red = de.red_mask(img)
    if red.any():
        img = cv2.inpaint(img, red, 4, cv2.INPAINT_TELEA)
    add = [p for p in req.get("fans_add") or [] if len(p) == 2]
    dele = [p for p in req.get("fans_del") or [] if len(p) == 2]
    keep, px = {}, []
    for bid, q, L, W in roofs_geo:
        uv = de.merge_fans(de.detect_fans(img, q, L, W), de.px_to_fans(q, L, W, add), de.px_to_fans(q, L, W, dele))
        keep[bid] = uv
        px += de.fans_to_px(q, L, W, uv)
    return keep, px


def _build(d, G, picks, i, keep, fpx, card_path=None, replace=None):
    """排布 + 出图 + 存客户文件夹；make 和（CAD 模式按风机重排时的）render 共用。"""
    photo_mode = G.get("mode") == "photo"
    res = de.design(G["bldgs"], picks, keepouts=keep)
    if not res["roofs"]:
        raise ValueError("勾的屋面太小，排不下一整串组件")
    lat = i.get("lat") if i.get("lat") not in (None, "") else G["lat"]
    lon = i.get("lon") if i.get("lon") not in (None, "") else G["lon"]
    lat = float(lat) if lat not in (None, "") else None
    lon = float(lon) if lon not in (None, "") else None
    info = {"client": i.get("client") or "", "address": i.get("address") or "", "drawn_by": i.get("drawn_by") or "",
            "drawing_no": i.get("drawing_no") or "", "date": time.strftime("%d/%m/%Y"), "lat": lat, "lon": lon,
            "cad_name": G["cad_name"], "north": G["north"], "src": "photo" if photo_mode else "cad"}
    pdf = os.path.join(d, "layout.pdf")
    de.draw_sheet(pdf, G["polys"], G["bldgs"], res, info, G.get("photo"), G.get("base") if photo_mode else None)
    de.pdf_to_png(pdf, os.path.join(d, "layout.png"), 110)
    payload = de.pvsim_payload(G["bldgs"], res, lat, lon, G["north"])
    saved = None
    if card_path:
        if replace and os.path.exists(replace):   # 同一次设计重排：换掉刚才存的那份，不留两份
            os.remove(replace)
        saved = _to_client(card_path, pdf, f"初步排布图-{res['kwp']:.0f}kWp", ".pdf")
        _writeback(card_path, res, saved, "航拍图量的尺寸" if photo_mode else "CAD")
    _save(d, "design.pkl", {"res": res, "info": info, "picks": picks, "info_req": i, "keep": keep, "saved": saved})
    by = {b["id"]: b for b in G["bldgs"]}
    n_fans = sum(len(r["fans"]) for r in res["roofs"])
    return {"ok": True, "mode": G.get("mode", "cad"), "quads": [by[r["id"]]["quad"] for r in res["roofs"]] if photo_mode else None,
            "fans": fpx, "n_fans": n_fans, "kwp": res["kwp"], "n_modules": res["n_modules"], "strings": res["strings"], "kwac": res["kwac"],
            "dcac": res["dcac"], "inverters": res["inverters"],
            "roofs": [{"tag": r["tag"], "name": r["name"], "L": r["L"], "W": r["W"], "n": len(r["mods"]), "kwp": r["kwp"], "fans": len(r["fans"]),
                       "inv": [f"{x[0]}（{x[2]} 串）" for x in r["inv"]]} for r in res["roofs"]],
            "pvsim": payload, "saved": saved, "png": os.path.exists(os.path.join(d, "layout.png"))}


def _num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if 3 <= x <= 1000 else None


def _photo_roofs(d, G, req):
    """photo 模式：前端框好的屋面 + 尺寸 -> 透视校正 -> 建筑清单 + 正射底图，存回 geo.pkl。"""
    rin = []
    for r in req.get("roofs") or []:
        q = r.get("quad") or []
        if len(q) != 4:
            continue
        rin.append({"quad": [[float(p[0]), float(p[1])] for p in q], "L": _num(r.get("L")), "W": _num(r.get("W")),
                    "name": str(r.get("name") or ""), "ridge": r.get("ridge")})
    if not rin:
        raise ValueError("至少在航拍图上框一个屋面")
    H, ref_i, rL, rW = de.photo_homography(rin)
    bl = de.photo_buildings(rin, H, ref_i, rL, rW)
    if any(not 4 <= b["W"] <= b["L"] <= 1000 for b in bl):
        raise ValueError("算出来的屋面尺寸不对（" + "、".join(f"{chr(65 + i)} {b['L']:.0f}×{b['W']:.0f} m" for i, b in enumerate(bl))
                         + "）。检查绿框四个角是否对准屋角、填的长宽是否对应粗线那条边。")
    G = dict(G, bldgs=bl, north=de.photo_north(H, bl[ref_i]["quad"], (req.get("info") or {}).get("up", "N")),
             base=de.ortho_base(G["photo"], H, bl, os.path.join(d, "ortho.jpg")), H=H.tolist(), cad_name="AERIAL PHOTO")
    _save(d, "geo.pkl", G)
    return G


def quads(req):
    d = de.job_dir(req.get("job"))
    G = _load(d, "geo.pkl")
    if not G.get("photo"):
        raise ValueError("这次没有航拍图。请回到第一步把航拍图一起拖进来。")
    D = _load(d, "design.pkl")
    from PIL import Image
    w, h = Image.open(G["photo"]).size
    if G.get("mode") == "photo":   # 第 2 步已经框好了
        by = {b["id"]: b for b in G["bldgs"]}
        q = [by[r["id"]]["quad"] for r in D["res"]["roofs"]]
    else:
        q = de.guess_quads(G["photo"], D["res"]["roofs"])
    return {"w": w, "h": h, "roofs": [{"tag": r["tag"], "name": r["name"], "L": r["L"], "W": r["W"], "quad": qq}
                                      for r, qq in zip(D["res"]["roofs"], q)]}


def render(req, card_path=None):
    d = de.job_dir(req.get("job"))
    G = _load(d, "geo.pkl")
    if G.get("mode") == "pdf":
        return _pdf_render(d, G, req, card_path)
    D = _load(d, "design.pkl")
    qs = req.get("quads") or []
    roofs = D["res"]["roofs"]
    if len(qs) != len(roofs):
        raise ValueError("绿框数量和屋面数量对不上，请刷新重来")
    remade, fpx = None, None
    if G.get("mode") != "photo":   # CAD：绿框定了才知道风机在屋面哪里 -> 找风机，和上次不一样就重排、重出图纸
        qmap = {r["id"]: q for r, q in zip(roofs, qs)}
        keep, fpx = _keepouts(G["photo"], [(r["id"], qmap[r["id"]], r["L"], r["W"]) for r in roofs], req)
        nz = lambda k: {a: b for a, b in (k or {}).items() if b}
        if D.get("picks") and nz(keep) != nz(D.get("keep")):
            remade = _build(d, G, D["picks"], D.get("info_req") or {}, keep, fpx, card_path, D.get("saved"))
            D = _load(d, "design.pkl")
            roofs = D["res"]["roofs"]
            qs = [qmap[r["id"]] for r in roofs]
    info = dict(D["info"]); info["inverters"] = D["res"]["inverters"]; info["n_modules"] = D["res"]["n_modules"]
    out, pair = de.render(G["photo"], roofs, qs, os.path.join(d, "render.png"), info, D["res"]["kwp"])
    saved = None
    if card_path:
        saved = [_to_client(card_path, out, f"效果图-{D['res']['kwp']:.0f}kWp", ".png"),
                 _to_client(card_path, pair, f"效果图前后对比-{D['res']['kwp']:.0f}kWp", ".png")]
        c = json.load(open(card_path, encoding="utf-8"))
        c.setdefault("design", {})["render"] = saved[0]
        json.dump(c, open(card_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return {"ok": True, "saved": saved, "fans": fpx, "remade": remade}


def file_path(jid, name):
    d = de.job_dir(jid)
    if name not in ("site.png", "layout.png", "layout.pdf", "render.png", "render_前后对比.png", "photo.png", "page.png", "base.png"):
        raise ValueError("文件名不对")
    p = os.path.join(d, name)
    if not os.path.exists(p):
        raise ValueError("文件还没生成")
    return p


def _to_client(card_path, src, stem, ext):
    folder = os.path.dirname(card_path)
    sub = next((os.path.join(folder, n) for n in os.listdir(folder) if n.startswith("05") and os.path.isdir(os.path.join(folder, n))),
               os.path.join(folder, "05-方案"))
    os.makedirs(sub, exist_ok=True)
    dst = os.path.join(sub, f"{stem}-{time.strftime('%Y%m%d')}{ext}")
    k = 2
    while os.path.exists(dst):
        dst = os.path.join(sub, f"{stem}-{time.strftime('%Y%m%d')}-{k}{ext}"); k += 1
    shutil.copy2(src, dst)
    return dst


def _writeback(card_path, res, pdf, src="CAD"):
    """只写 design 快照 + site.roof_kwp_max（屋面可装）；plan.pv_kwp 留给发电模拟写回。旧值留 *_prev。"""
    c = json.load(open(card_path, encoding="utf-8"))
    today = time.strftime("%Y-%m-%d")
    note = f"设计图纸 {today}（{src}）｜{res['n_modules']} 块 {de.MODULE['name']}｜" + "、".join(f"{r['name']} {r['L']:.1f}×{r['W']:.1f} m" for r in res["roofs"])
    site = c.setdefault("site", {})
    old = site.get("roof_kwp_max")
    if isinstance(old, dict) and old.get("v") not in (None, "") and old.get("src") not in ("design", "tbc", "assume", "calc"):
        site["roof_kwp_max_prev"] = old
    site["roof_kwp_max"] = {"v": res["kwp"], "src": "design", "unit": "kWp", "note": note}
    c["design"] = {"date": today, "kwp": res["kwp"], "n_modules": res["n_modules"], "module": de.MODULE["name"],
                   "inverters": [f"{v}× {k}" for k, v in res["inverters"].items()], "kwac": res["kwac"], "dcac": res["dcac"],
                   "roofs": [{"name": r["name"], "L": r["L"], "W": r["W"], "n": len(r["mods"]), "kwp": r["kwp"]} for r in res["roofs"]],
                   "pdf": pdf, "render": (c.get("design") or {}).get("render")}
    json.dump(c, open(card_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
