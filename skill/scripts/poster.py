#!/usr/bin/env python3
"""盼盼 poster: renders a shareable 1080x1920 PNG with a QR code to the project's GitHub.

Usage: python poster.py [--data FILE] [--month YYYY-MM] [--out poster.png]
Needs: pillow, qrcode  (pip install pillow "qrcode[pil]")
"""
import argparse, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import panpan as pp
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
FONT_CANDIDATES = [
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 2),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", 2),
    ("C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc", 0),
    ("/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/PingFang.ttc", 0),
    ("/System/Library/Fonts/STHeiti Medium.ttc", "/System/Library/Fonts/STHeiti Light.ttc", 0),
]
INK, MUTED, ACCENT, GOLD, GREEN, GREY = (50, 36, 30), (140, 120, 108), (214, 69, 47), (232, 168, 32), (70, 160, 110), (226, 214, 204)


def find_fonts():
    for bold, reg, idx in FONT_CANDIDATES:
        if os.path.exists(bold) and os.path.exists(reg):
            return lambda s: ImageFont.truetype(bold, s, index=idx), lambda s: ImageFont.truetype(reg, s, index=idx)
    sys.exit("找不到中文字体。请安装 Noto Sans CJK 或把字体路径加到 poster.py 的 FONT_CANDIDATES")


def fit(draw, text, font, max_w):
    if draw.textlength(text, font=font) <= max_w:
        return text
    while text and draw.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return text + "…"


def center(draw, y, text, font, fill, w=W):
    draw.text(((w - draw.textlength(text, font=font)) / 2, y), text, font=font, fill=fill)


def make_qr(url, size):
    try:
        import qrcode
    except ImportError:
        import subprocess
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "qrcode[pil]", "--break-system-packages"], check=False)
        import qrcode
    qr = qrcode.QRCode(border=1, box_size=10, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(url)
    qr.make(fit=True)
    return qr.make_image(fill_color=INK, back_color="white").convert("RGB").resize((size, size), Image.NEAREST)


def tier(c):
    if c >= 200: return "传奇月份"
    if c >= 150: return "超额完成"
    if c >= 100: return "目标达成"
    if c >= 60: return "稳步前进"
    return "下个月再来"


def score_color(s):
    if s is None: return GREY
    if s >= 150: return GOLD
    if s >= 100: return GREEN
    if s >= 60: return (240, 160, 120)
    return (230, 120, 110)


def render(d, key, out_path):
    bold, reg = find_fonts()
    cfg = d["config"]
    m = d["months"][key]
    res = pp.compute(key, m, cfg)
    comp = m["settled"]["completion"] if m["settled"] else res["completion"]
    tickets = m["settled"]["tickets"] if m["settled"] else res["tickets_if_settled_now"]

    img = Image.new("RGB", (W, H))
    px = ImageDraw.Draw(img)
    for y in range(H):  # warm vertical gradient
        t = y / H
        px.line([(0, y), (W, y)], fill=(int(255 - 12 * t), int(246 - 36 * t), int(234 - 40 * t)))
    dr = ImageDraw.Draw(img)

    # header
    y0, mo = key.split("-")
    center(dr, 90, "盼 盼", bold(120), ACCENT)
    who = (cfg["name"] + " 的 " if cfg["name"] else "") + f"{y0}年{int(mo)}月挑战"
    center(dr, 240, who, reg(42), MUTED)

    # big number card
    dr.rounded_rectangle([70, 330, W - 70, 820], 48, fill=(255, 255, 255), outline=GREY, width=3)
    center(dr, 360, "本月完成度", reg(40), MUTED)
    num = f"{comp:g}"
    nf = bold(250)
    tw = dr.textlength(num, font=nf) + dr.textlength("%", font=bold(90), )
    x = (W - tw) / 2
    dr.text((x, 410), num, font=nf, fill=ACCENT if comp >= 100 else INK)
    dr.text((x + dr.textlength(num, font=nf), 540), "%", font=bold(90), fill=ACCENT if comp >= 100 else INK)
    center(dr, 735, tier(comp) + ("  ·  抽奖券 ×%d" % tickets if tickets else ""), bold(46), GOLD if comp >= 100 else MUTED)

    # goals
    y = 870
    dr.text((90, y), "目标明细", font=bold(44), fill=INK)
    y += 80
    goals = res["goals"][:6]
    bar_x0, bar_x1 = 90, W - 90
    for g in goals:
        dr.text((bar_x0, y), fit(dr, g["title"], bold(36), 700), font=bold(36), fill=INK)
        pct = f"{g['completion']:g}%"
        dr.text((bar_x1 - dr.textlength(pct, font=bold(36)), y), pct, font=bold(36), fill=ACCENT if g["completion"] >= 100 else INK)
        by = y + 56
        dr.rounded_rectangle([bar_x0, by, bar_x1, by + 22], 11, fill=GREY)
        frac = min(g["completion"], 200) / 200
        if frac > 0:
            dr.rounded_rectangle([bar_x0, by, bar_x0 + max(22, (bar_x1 - bar_x0) * frac), by + 22], 11, fill=GOLD if g["completion"] >= 150 else (ACCENT if g["completion"] >= 100 else (240, 160, 120)))
        mx = bar_x0 + (bar_x1 - bar_x0) * 0.5  # 100% marker
        dr.line([(mx, by - 6), (mx, by + 28)], fill=INK, width=3)
        # weekly chips
        cx = bar_x0
        for wk, info in g["weeks"].items():
            dr.rounded_rectangle([cx, by + 42, cx + 46, by + 66], 7, fill=score_color(info["score"]))
            cx += 56
        y += 150
    if len(res["goals"]) > 6:
        dr.text((bar_x0, y - 20), f"… 还有 {len(res['goals']) - 6} 个目标", font=reg(30), fill=MUTED)
        y += 30

    # prizes
    y = y + 30
    if m["draws"]:
        dr.text((90, y), "本月抽中", font=bold(44), fill=INK)
        y += 74
        for r in m["draws"][:4]:
            dr.text((110, y), "★ " + fit(dr, r["prize"], bold(38), W - 260), font=bold(38), fill=GOLD)
            y += 56
        if len(m["draws"]) > 4:
            dr.text((110, y), f"… 共 {len(m['draws'])} 次", font=reg(30), fill=MUTED)

    # footer with QR
    dr.rounded_rectangle([70, 1600, W - 70, 1850], 36, fill=(255, 255, 255), outline=GREY, width=3)
    qr = make_qr(cfg["github_url"], 190)
    img.paste(qr, (110, 1630))
    dr.text((350, 1650), "一起定个小目标", font=bold(48), fill=INK)
    dr.text((350, 1720), "AI 帮你评完成度，超额还能抽奖", font=reg(30), fill=MUTED)
    dr.text((350, 1772), fit(dr, cfg["github_url"].replace("https://", ""), reg(28), W - 70 - 350 - 20), font=reg(28), fill=ACCENT)

    img.save(out_path, "PNG")
    return {"ok": True, "out": out_path, "completion": comp, "tickets": tickets,
            "github_url": cfg["github_url"], "github_url_is_placeholder": cfg["github_url"] == pp.PLACEHOLDER_URL}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data"); ap.add_argument("--month"); ap.add_argument("--out", default="panpan_poster.png")
    a = ap.parse_args()
    d = pp.load(pp.data_path(a))
    key = pp.pick_month(d, a)
    if key not in d["months"]:
        pp.die(f"没有 {key} 的数据")
    pp.out(render(d, key, a.out))


if __name__ == "__main__":
    main()
