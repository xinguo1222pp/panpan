#!/usr/bin/env python3
"""盼盼 (panpan) core engine. Pure stdlib. All commands print JSON to stdout.

State lives in one JSON file (see --data / $PANPAN_DATA). All money is virtual:
the "budget" is a number the user sets for themselves; nothing is charged.
"""
import argparse, calendar, datetime as dt, json, math, os, random, sys

PLACEHOLDER_URL = "https://github.com/YOUR_NAME/panpan"
DEFAULT_CFG = {
    "name": "",
    "github_url": PLACEHOLDER_URL,
    "ticket_base": 100,   # completion % at which ticket counting starts
    "ticket_step": 50,    # every extra N% above base = 1 lottery ticket
    "week_cap": 200,      # a single weekly score can't exceed this (anti-inflation)
}


# ---------- storage ----------
def data_path(args):
    return getattr(args, "data", None) or os.environ.get("PANPAN_DATA") or os.path.expanduser("~/.panpan/data.json")


def load(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        d.setdefault("config", {})
        for k, v in DEFAULT_CFG.items():
            d["config"].setdefault(k, v)
        d.setdefault("months", {})
        return d
    return {"version": 1, "config": dict(DEFAULT_CFG), "months": {}}


def save(path, d):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def out(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def die(msg, **extra):
    out({"ok": False, "error": msg, **extra})
    sys.exit(1)


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


# ---------- calendar ----------
def month_days(key):
    y, m = map(int, key.split("-"))
    return calendar.monthrange(y, m)[1]


def n_weeks(key):
    return math.ceil(month_days(key) / 7)


def week_range(key, w):
    days = month_days(key)
    return (w - 1) * 7 + 1, min(w * 7, days)


def pick_month(d, args):
    key = getattr(args, "month", None)
    if key:
        return key
    cur = dt.date.today().strftime("%Y-%m")
    if cur in d["months"] or not d["months"]:
        return cur
    return sorted(d["months"])[-1]


def get_month(d, key):
    if key not in d["months"]:
        die(f"月份 {key} 还没有初始化，先运行 init", hint="python panpan.py init --month %s --budget 500" % key)
    return d["months"][key]


# ---------- scoring ----------
def week_score(w):
    r = w.get("reviews") or []
    return r[-1]["score"] if r else None


def tickets_for(c, cfg):
    base, step = cfg["ticket_base"], cfg["ticket_step"]
    return max(0, int(math.floor((c - base) / step + 1e-9)))


def balance(m):
    return round(m["budget"] + sum(t["amount"] for t in m["topups"]) - sum(x["cost"] for x in m["draws"]), 2)


def pool_stats(pool):
    tw = sum(p["weight"] for p in pool)
    if not pool or tw <= 0:
        return None
    items = [{**p, "prob": round(p["weight"] / tw, 4)} for p in sorted(pool, key=lambda p: p["cost"])]
    ev = round(sum(p["cost"] * p["weight"] / tw for p in pool), 2)
    return {"items": items, "expected_cost_per_draw": ev, "max_cost": max(p["cost"] for p in pool)}


def compute(key, m, cfg):
    goals, tw_all, proj_acc, sf_acc, sf_w = [], 0.0, 0.0, 0.0, 0.0
    unscored = 0
    for g in m["goals"]:
        ws = g["weeks"]
        scores = {k: week_score(v) for k, v in ws.items()}
        scored = [s for s in scores.values() if s is not None]
        unscored += len(ws) - len(scored)
        proj = sum(scored) / len(ws) if ws else 0.0
        sofar = sum(scored) / len(scored) if scored else None
        goals.append({
            "id": g["id"], "title": g["title"], "weight": g["weight"],
            "weeks": {k: {"target": v["target"], "criteria": v["criteria"], "score": scores[k]} for k, v in sorted(ws.items(), key=lambda kv: int(kv[0]))},
            "completion": round(proj, 1),            # missing weeks count as 0
            "completion_so_far": None if sofar is None else round(sofar, 1),
        })
        tw_all += g["weight"]
        proj_acc += g["weight"] * proj
        if sofar is not None:
            sf_acc += g["weight"] * sofar
            sf_w += g["weight"]
    month_c = proj_acc / tw_all if tw_all else 0.0
    month_sf = sf_acc / sf_w if sf_w else None
    return {
        "month": key, "goals": goals, "unscored_weeks": unscored,
        "completion": round(month_c, 1),
        "completion_so_far": None if month_sf is None else round(month_sf, 1),
        "tickets_if_settled_now": tickets_for(month_c, cfg),
    }


def risk_report(m, tickets_left):
    ps = pool_stats(m["pool"])
    bal = balance(m)
    if not ps or tickets_left <= 0:
        return {"balance": bal, "tickets_left": tickets_left}
    exp = round(ps["expected_cost_per_draw"] * tickets_left, 2)
    worst = round(ps["max_cost"] * tickets_left, 2)
    r = {"balance": bal, "tickets_left": tickets_left, "expected_total_cost": exp, "worst_case_cost": worst,
         "balance_covers_expected": bal >= exp, "balance_covers_worst_case": bal >= worst}
    if bal < ps["max_cost"]:
        r["warning"] = f"余额 {bal} 小于奖池最大奖品 {ps['max_cost']}，抽中大奖时会出现缺口"
    elif bal < exp:
        r["warning"] = f"余额 {bal} 低于预期花费 {exp}，建议充值或调低奖池"
    return r


# ---------- commands ----------
def cmd_init(a, d, path):
    key = a.month or dt.date.today().strftime("%Y-%m")
    if key in d["months"] and not a.force:
        die(f"{key} 已存在，加 --force 会覆盖（丢失该月全部数据）")
    d["months"][key] = {"budget": float(a.budget), "topups": [], "goals": [], "pool": [], "draws": [],
                        "settled": None, "created": now()}
    if a.name:
        d["config"]["name"] = a.name
    if a.github_url:
        d["config"]["github_url"] = a.github_url
    save(path, d)
    out({"ok": True, "month": key, "budget": float(a.budget), "weeks": n_weeks(key),
         "week_ranges": {str(w): "%d-%d日" % week_range(key, w) for w in range(1, n_weeks(key) + 1)},
         "next": "用 add-goal 添加目标；每个目标必须拆成周目标并写明验收标准"})


def cmd_config(a, d, path):
    c = d["config"]
    for k in ("name", "github_url", "ticket_base", "ticket_step", "week_cap"):
        v = getattr(a, k, None)
        if v is not None:
            c[k] = type(DEFAULT_CFG[k])(v)
    save(path, d)
    out({"ok": True, "config": c})


def cmd_add_goal(a, d, path):
    key = pick_month(d, a)
    m = get_month(d, key)
    if m["settled"]:
        die("该月已结算，不能再加目标")
    weeks, warnings = {}, []
    for spec in a.week:
        parts = [p.strip() for p in spec.split("|")]
        if len(parts) < 3 or not parts[0].isdigit():
            die("--week 格式：'周序号|本周目标|验收标准'，如 --week '1|写完第1章|字数≥3000'", got=spec)
        w = int(parts[0])
        if not 1 <= w <= n_weeks(key):
            die(f"周序号 {w} 超出范围 1-{n_weeks(key)}")
        if len(parts[2]) < 3:
            die(f"第{w}周验收标准太笼统。需要可检验的标准（数量/产出物/是否完成某事）")
        weeks[str(w)] = {"target": parts[1], "criteria": parts[2], "reviews": []}
    if not weeks:
        die("至少要有一个周目标。盼盼的目标不是单纯切时间，每个目标至少要落到某一周的具体产出")
    missing = [w for w in range(1, n_weeks(key) + 1) if str(w) not in weeks]
    if missing:
        warnings.append(f"这个目标没有覆盖第 {missing} 周（未覆盖的周不计入该目标）")
    gid = "G%d" % (max([int(g["id"][1:]) for g in m["goals"]] or [0]) + 1)
    m["goals"].append({"id": gid, "title": a.title, "weight": float(a.weight), "weeks": weeks})
    save(path, d)
    out({"ok": True, "goal_id": gid, "month": key, "weeks_defined": sorted(map(int, weeks)), "warnings": warnings})


def cmd_remove_goal(a, d, path):
    key = pick_month(d, a)
    m = get_month(d, key)
    if m["settled"]:
        die("该月已结算")
    before = len(m["goals"])
    m["goals"] = [g for g in m["goals"] if g["id"] != a.goal]
    if len(m["goals"]) == before:
        die(f"没有目标 {a.goal}")
    save(path, d)
    out({"ok": True, "removed": a.goal})


def cmd_checkin(a, d, path):
    key = pick_month(d, a)
    m = get_month(d, key)
    if m["settled"]:
        die("该月已结算，不能再打分")
    g = next((g for g in m["goals"] if g["id"] == a.goal), None)
    if not g:
        die(f"没有目标 {a.goal}", goals=[x["id"] for x in m["goals"]])
    w = g["weeks"].get(str(a.week))
    if not w:
        die(f"目标 {a.goal} 没有第 {a.week} 周的计划", defined=sorted(map(int, g["weeks"])))
    cap = d["config"]["week_cap"]
    score = max(0.0, min(float(a.score), cap))
    w["reviews"].append({"score": score, "raw_score": float(a.score), "note": a.note or "", "evidence": a.evidence or "",
                         "by": a.by, "at": now()})
    save(path, d)
    res = {"ok": True, "goal": a.goal, "week": a.week, "score": score, "capped": score != float(a.score)}
    res.update(compute(key, m, d["config"]))
    out(res)


def cmd_status(a, d, path):
    key = pick_month(d, a)
    m = get_month(d, key)
    res = compute(key, m, d["config"])
    used = len(m["draws"])
    left = (m["settled"]["tickets"] - used) if m["settled"] else res["tickets_if_settled_now"]
    res.update({"budget": m["budget"], "balance": balance(m), "settled": m["settled"],
                "tickets_used": used, "tickets_left": left,
                "pool": pool_stats(m["pool"]), "risk": risk_report(m, left),
                "week_ranges": {str(w): "%d-%d日" % week_range(key, w) for w in range(1, n_weeks(key) + 1)},
                "github_url_is_placeholder": d["config"]["github_url"] == PLACEHOLDER_URL})
    out(res)


def build_pool(items, force):
    pool = []
    for it in items:
        if not {"name", "cost", "weight"} <= set(it):
            die("奖池每项需要 name/cost/weight", got=it)
        if it["cost"] < 0 or it["weight"] <= 0:
            die("cost 不能为负，weight 必须 >0", got=it)
        pool.append({"name": str(it["name"]), "cost": float(it["cost"]), "weight": float(it["weight"])})
    srt = sorted(pool, key=lambda p: p["cost"])
    problems = []
    for lo, hi in zip(srt, srt[1:]):
        if hi["cost"] > lo["cost"] and hi["weight"] > lo["weight"]:
            problems.append(f"「{hi['name']}」(金额{hi['cost']}) 权重 {hi['weight']} 高于更便宜的「{lo['name']}」(金额{lo['cost']}) 权重 {lo['weight']}；金额越大中奖率应越低")
    if problems and not force:
        die("奖池不满足'金额越大、中奖率越低'", problems=problems, hint="调整权重，或加 --force 强行保存")
    return pool, problems


def cmd_set_pool(a, d, path):
    key = pick_month(d, a)
    m = get_month(d, key)
    if m["settled"] and m["draws"]:
        die("已经开始抽奖，不能改奖池")
    src = a.json
    if os.path.exists(src):
        with open(src, encoding="utf-8") as f:
            src = f.read()
    try:
        items = json.loads(src)
    except json.JSONDecodeError as e:
        die(f"JSON 解析失败：{e}")
    m["pool"], problems = build_pool(items, a.force)
    save(path, d)
    ps = pool_stats(m["pool"])
    out({"ok": True, "pool": ps, "forced_with_problems": problems,
         "balance": balance(m),
         "warning": (f"余额 {balance(m)} 小于最大奖品 {ps['max_cost']}" if ps and balance(m) < ps["max_cost"] else None)})


def cmd_suggest_pool(a, d, path):
    key = pick_month(d, a)
    m = get_month(d, key)
    b = m["budget"]
    tiers = [(0.02, 40), (0.05, 25), (0.10, 17), (0.25, 10), (0.50, 6), (1.00, 2)]
    out({"note": "这是按预算比例生成的参考档位，名字请用户自己改（可以很离谱）。成本越高权重越低。",
         "suggested": [{"name": f"第{i+1}档奖励", "cost": round(b * r, 2), "weight": w} for i, (r, w) in enumerate(tiers)]})


def cmd_topup(a, d, path):
    key = pick_month(d, a)
    m = get_month(d, key)
    m["topups"].append({"amount": float(a.amount), "at": now(), "note": a.note or ""})
    save(path, d)
    out({"ok": True, "balance": balance(m)})


def cmd_settle(a, d, path):
    key = pick_month(d, a)
    m = get_month(d, key)
    if m["settled"]:
        die("该月已结算", settled=m["settled"])
    if not m["goals"]:
        die("还没有任何目标")
    res = compute(key, m, d["config"])
    if res["unscored_weeks"] and not a.force:
        die(f"还有 {res['unscored_weeks']} 个周目标没打分，结算时会按 0 计。确认请加 --force", status=res)
    t = tickets_for(res["completion"], d["config"])
    m["settled"] = {"at": now(), "completion": res["completion"], "tickets": t}
    save(path, d)
    out({"ok": True, "completion": res["completion"], "tickets": t, "risk": risk_report(m, t),
         "pool_set": bool(m["pool"]), "next": "有券则 draw 抽奖，然后 poster 生成海报" if t else "没有抽奖券，直接 poster 生成海报"})


def cmd_draw(a, d, path):
    key = pick_month(d, a)
    m = get_month(d, key)
    if not m["settled"]:
        die("先 settle 结算本月")
    left = m["settled"]["tickets"] - len(m["draws"])
    if left <= 0:
        die("没有剩余抽奖券")
    if not m["pool"]:
        die("奖池为空，先 set-pool")
    n = left if a.n is None else min(a.n, left)
    ps = pool_stats(m["pool"])
    rng = random.SystemRandom()
    results = []
    for _ in range(n):
        p = rng.choices(m["pool"], weights=[x["weight"] for x in m["pool"]], k=1)[0]
        before = balance(m)
        rec = {"id": len(m["draws"]) + 1, "at": now(), "prize": p["name"], "cost": p["cost"],
               "balance_before": before, "balance_after": round(before - p["cost"], 2),
               "enough": before >= p["cost"], "shortfall": round(max(0, p["cost"] - before), 2), "fulfilled": False}
        m["draws"].append(rec)
        results.append(rec)
    save(path, d)
    out({"ok": True, "draws": results, "balance": balance(m), "tickets_left": left - n,
         "overdrawn": balance(m) < 0,
         "alert": ("余额不足：已抽中的奖品总额超出余额 %.2f，需要 topup 补足后再兑现" % -balance(m)) if balance(m) < 0 else None})


def cmd_fulfill(a, d, path):
    key = pick_month(d, a)
    m = get_month(d, key)
    r = next((x for x in m["draws"] if x["id"] == a.draw_id), None)
    if not r:
        die("没有这次抽奖记录")
    r["fulfilled"] = True
    r["fulfilled_at"] = now()
    save(path, d)
    out({"ok": True, "draw": r, "balance": balance(m)})


def cmd_history(a, d, path):
    rows = []
    for k in sorted(d["months"]):
        m = d["months"][k]
        c = compute(k, m, d["config"])
        rows.append({"month": k, "completion": m["settled"]["completion"] if m["settled"] else c["completion"],
                     "settled": bool(m["settled"]), "tickets": m["settled"]["tickets"] if m["settled"] else None,
                     "draws": [x["prize"] for x in m["draws"]], "balance": balance(m)})
    out({"months": rows})


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data", default=argparse.SUPPRESS, help="状态文件路径 (默认 $PANPAN_DATA 或 ~/.panpan/data.json)")
    common.add_argument("--month", default=argparse.SUPPRESS, help="YYYY-MM，默认当前月")
    ap = argparse.ArgumentParser(description="盼盼：月度目标 + 完成度 + 抽奖")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, **kw):
        p = sub.add_parser(name, parents=[common], **kw)
        p.set_defaults(fn=fn)
        return p

    p = add("init", cmd_init); p.add_argument("--budget", type=float, required=True); p.add_argument("--name"); p.add_argument("--github-url"); p.add_argument("--force", action="store_true")
    p = add("config", cmd_config)
    p.add_argument("--name"); p.add_argument("--github_url", "--github-url", dest="github_url")
    p.add_argument("--ticket_base", "--ticket-base", dest="ticket_base", type=float)
    p.add_argument("--ticket_step", "--ticket-step", dest="ticket_step", type=float)
    p.add_argument("--week_cap", "--week-cap", dest="week_cap", type=float)
    p = add("add-goal", cmd_add_goal); p.add_argument("--title", required=True); p.add_argument("--weight", type=float, default=1.0); p.add_argument("--week", action="append", default=[], help="'周序号|本周目标|验收标准'，可重复")
    p = add("remove-goal", cmd_remove_goal); p.add_argument("--goal", required=True)
    p = add("checkin", cmd_checkin); p.add_argument("--goal", required=True); p.add_argument("--week", type=int, required=True); p.add_argument("--score", type=float, required=True); p.add_argument("--note"); p.add_argument("--evidence"); p.add_argument("--by", default="ai", choices=["ai", "self", "github"])
    add("status", cmd_status)
    add("suggest-pool", cmd_suggest_pool)
    p = add("set-pool", cmd_set_pool); p.add_argument("--json", required=True, help='JSON 字符串或文件：[{"name":..,"cost":..,"weight":..}]'); p.add_argument("--force", action="store_true")
    p = add("topup", cmd_topup); p.add_argument("--amount", type=float, required=True); p.add_argument("--note")
    p = add("settle", cmd_settle); p.add_argument("--force", action="store_true")
    p = add("draw", cmd_draw); p.add_argument("--n", type=int)
    p = add("fulfill", cmd_fulfill); p.add_argument("--draw-id", type=int, required=True)
    add("history", cmd_history)

    a = ap.parse_args()
    path = data_path(a)
    d = load(path)
    a.fn(a, d, path)


if __name__ == "__main__":
    main()
