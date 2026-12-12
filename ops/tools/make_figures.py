# -*- coding: utf-8 -*-
"""生成架构文档配图（纯 Pillow，无第三方绘图库）。

用法: python tools/make_figures.py
输出:
  docs/05-架构设计/figures/arch-overview.png
  docs/03-需求分析/figures/fig16-ER图.png
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
FONT_DIR = Path("C:/Windows/Fonts")
F_REG = str(FONT_DIR / "msyh.ttc")
F_BOLD = str(FONT_DIR / "msyhbd.ttc")

_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    key = (F_BOLD if bold else F_REG, size)
    if key not in _cache:
        _cache[key] = ImageFont.truetype(key[0], size)
    return _cache[key]


class Canvas:
    def __init__(self, w: int, h: int, bg: str = "#ffffff") -> None:
        self.w, self.h = w, h
        self.img = Image.new("RGB", (w, h), bg)
        self.d = ImageDraw.Draw(self.img)

    # ---------- 基础图元 ----------
    def text(self, xy, s, size=18, bold=False, fill="#1f2937", anchor="la"):
        self.d.multiline_text(xy, s, font=font(bold, size), fill=fill,
                              anchor=anchor, spacing=6)

    def text_w(self, s, size=18, bold=False) -> float:
        return self.d.textlength(s, font=font(bold, size))

    def band(self, x, y, w, h, label, fill="#f8fafc", stroke="#cbd5e1",
             label_right=False):
        self.d.rounded_rectangle((x, y, x + w, y + h), radius=10,
                                 fill=fill, outline=stroke, width=2)
        if label_right:
            self.text((x + w - 16, y + 10), label, 20, True, "#475569", anchor="ra")
        else:
            self.text((x + 14, y + 10), label, 20, True, "#475569")

    def box(self, x, y, w, h, title, lines=(), fill="#eef4fb",
            stroke="#2f5d8a", title_size=22, line_size=16, dash_note=None):
        self.d.rounded_rectangle((x, y, x + w, y + h), radius=12,
                                 fill=fill, outline=stroke, width=2)
        self.text((x + w / 2, y + 12), title, title_size, True, "#12263f", anchor="ma")
        ty = y + 12 + title_size + 12
        for ln in lines:
            self.text((x + 18, ty), ln, line_size, False, "#334155")
            ty += line_size + 7
        if dash_note:
            self.text((x + w / 2, y + h - 22), dash_note, 14, False, "#64748b", anchor="ma")

    def _head(self, x, y, angle, size=11, color="#334155"):
        pts = [(x, y)]
        for a in (angle + 2.6, angle - 2.6):
            pts.append((x - size * math.cos(a), y - size * math.sin(a)))
        self.d.polygon(pts, fill=color)

    def arrow(self, p1, p2, label=None, dashed=False, color="#334155",
              lw=2, label_pos=0.5, both=False, label_dy=-16):
        x1, y1 = p1
        x2, y2 = p2
        if dashed:
            self._dashed_line(p1, p2, color, lw)
        else:
            self.d.line([p1, p2], fill=color, width=lw)
        ang = math.atan2(y2 - y1, x2 - x1)
        self._head(x2, y2, ang, 11, color)
        if both:
            self._head(x1, y1, ang + math.pi, 11, color)
        if label:
            mx = x1 + (x2 - x1) * label_pos
            my = y1 + (y2 - y1) * label_pos + label_dy
            tw = self.text_w(label, 15)
            self.d.rounded_rectangle((mx - tw / 2 - 5, my - 3, mx + tw / 2 + 5, my + 20),
                                     radius=5, fill="#ffffff", outline="#e2e8f0")
            self.text((mx, my), label, 15, False, "#475569", anchor="ma")

    def _dashed_line(self, p1, p2, color, lw, dash=12, gap=8):
        x1, y1 = p1
        x2, y2 = p2
        dist = math.hypot(x2 - x1, y2 - y1)
        if dist == 0:
            return
        ux, uy = (x2 - x1) / dist, (y2 - y1) / dist
        steps = int(dist // (dash + gap)) + 1
        for i in range(steps):
            s = i * (dash + gap)
            e = min(s + dash, dist)
            self.d.line([(x1 + ux * s, y1 + uy * s), (x1 + ux * e, y1 + uy * e)],
                        fill=color, width=lw)

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.img.save(path, "PNG")
        print("saved", path)


# --------------------------------------------------------------------------
# 图 16：数据 E-R 图
# --------------------------------------------------------------------------
def draw_er(out: Path):
    c = Canvas(1600, 1010)

    c.band(30, 60, 1540, 210, "① 主数据（PostgreSQL）", label_right=True)
    c.box(60, 110, 250, 130, "plant 植物",
          ["plant_id  PK", "name_zh / name_latin", "tier 识别层级"])
    c.box(520, 105, 300, 145, "herb 药材",
          ["herb_id  PK", "nature / meridians", "toxic 毒性标记"])
    c.box(980, 110, 290, 135, "formula 方剂",
          ["formula_id  PK", "name / source", "caution_note（仅参考）"])

    c.band(30, 300, 1540, 170, "② 图谱关系（Neo4j，非 PG 表）", label_right=True)
    c.box(560, 335, 420, 115, "graph_edge 关系边",
          ["from_id / to_id / relation", "props.rule_text（禁忌逐字条文）"],
          fill="#f3f4f6", stroke="#6b7280")
    c.text((1010, 352), "边由 services/kg 统一写入；", 16, False, "#6b7280")
    c.text((1010, 380), "不建 PG 外键，只做 ID 软引用。", 16, False, "#6b7280")

    c.band(30, 510, 1540, 200, "③ 识别记录与会话上下文（PostgreSQL + Redis）",
           label_right=True)
    c.box(60, 550, 290, 140, "recognize_record",
          ["record_id  PK", "user_id（可空）", "confidence / model_version"])
    c.box(420, 545, 320, 150, "session_context",
          ["context_id  PK", "record_id（1—1）", "expires_at = +30min"])
    c.box(800, 550, 300, 140, "qa_record",
          ["qa_id  PK", "user_id / context_id", "citations 引用列表"])
    c.box(1150, 550, 300, 140, "corpus_chunk",
          ["chunk_id  PK", "text / source", "vector（pgvector）"])

    c.band(30, 750, 1540, 190, "④ 账号（PostgreSQL）", label_right=True)
    c.box(80, 795, 330, 115, "user",
          ["user_id  PK", "account 唯一", "role: user / admin"])
    c.text((1010, 800), "游客不建用户行，其记录 user_id 为空；", 16, False, "#6b7280")
    c.text((1010, 836), "登录用户按 user_id 归属，历史只查本人。", 16, False, "#6b7280")
    c.text((1010, 872), "本期不做收藏，故无收藏表。", 16, False, "#6b7280")

    # 主数据内部关系
    c.arrow((310, 190), (520, 190), "FROM_PLANT 1—N", label_dy=-26)
    c.arrow((820, 190), (980, 190), "CONTAINS N—N", label_dy=-26)
    c.d.arc((600, 84, 760, 126), 200, 340, fill="#334155", width=2)
    c.text((680, 66), "INCOMPATIBLE_WITH（自反）", 13, False, "#475569", anchor="ma")

    # 主数据 → 图谱
    c.arrow((170, 240), (560, 392), "节点 ID（软引用）", dashed=True, label_pos=0.55)
    c.arrow((640, 250), (660, 335), "边", dashed=True, label_dy=-14)
    c.arrow((1050, 245), (940, 320), "边", dashed=True, label_dy=-14)

    # 图谱 → 记录：识别结果挂接卡片
    c.arrow((920, 450), (900, 550), "知识卡片", dashed=True, label_dy=-14)

    # 主数据 → 记录
    c.arrow((210, 240), (210, 550), "1—N", label_pos=0.72, label_dy=-2)

    # 记录链
    c.arrow((350, 620), (420, 620), "1—1", label_dy=-18)
    c.arrow((740, 620), (800, 620), "1—N", label_dy=-18)
    c.arrow((1100, 620), (1150, 620), "N—N", label_dy=-18)

    # 账号 → 记录
    c.arrow((200, 795), (200, 690), "1—N（可空）", label_dy=-16)
    c.d.line([(410, 850), (940, 850)], fill="#334155", width=2)
    c.d.line([(940, 850), (940, 690)], fill="#334155", width=2)
    c._head(940, 690, -math.pi / 2, 11)
    c.text((675, 818), "1—N（可空）", 15, False, "#475569", anchor="ma")

    # 图例
    c.d.rounded_rectangle((40, 960, 260, 995), radius=6, fill="#eef4fb", outline="#2f5d8a")
    c.text((150, 977), "PG 实体", 15, False, "#12263f", anchor="mm")
    c.d.rounded_rectangle((280, 960, 500, 995), radius=6, fill="#f3f4f6", outline="#6b7280")
    c.text((390, 977), "Neo4j 边", 15, False, "#12263f", anchor="mm")
    c.text((520, 977), "虚线 = 可空/软引用关系", 15, False, "#64748b", anchor="lm")

    c.save(out)


# --------------------------------------------------------------------------
# 图 1：系统总体架构（部署视图）
# --------------------------------------------------------------------------
def draw_arch(out: Path):
    c = Canvas(1520, 920)

    c.band(30, 20, 1460, 130, "展现层 Presentation", label_right=True)
    c.box(110, 62, 330, 72, "Vue 3 单页应用", ["Element Plus · Pinia · axios"], title_size=20, line_size=15)
    c.box(640, 66, 290, 64, "移动端 H5 / 小程序（可选）", ["复用同一套 REST 接口"], title_size=18, line_size=14)
    c.box(1040, 66, 300, 64, "管理后台", ["Vue 3 + 权限路由"], title_size=20, line_size=15)

    c.band(30, 170, 1460, 110, "接入层 Gateway", label_right=True)
    c.box(110, 205, 560, 70, "Nginx", ["静态资源 · 反向代理 · HTTPS · gzip"], title_size=20, line_size=15)
    c.box(760, 205, 580, 70, "日志与追踪", ["access log · request_id 透传 · 慢请求告警"], title_size=20, line_size=15)

    c.band(30, 300, 1460, 390, "应用层 Application · FastAPI 单体（app/）", label_right=True)
    c.box(70, 345, 300, 96, "api/", ["deps.py · JWT 鉴权", "routes/：user · admin · internal"], title_size=20, line_size=15)
    c.box(440, 345, 290, 96, "core/", ["config · security · enums", "exceptions · result · json"], title_size=20, line_size=15)
    c.box(800, 345, 300, 96, "models/ + schemas/", ["ORM 表映射 · Pydantic", "入参 / 出参"], title_size=20, line_size=15)

    c.band(60, 470, 760, 200, "services/ 业务模块（protocol + service + mock）",
           fill="#f6fbf7", stroke="#c9e3cf", label_right=True)
    names = ["recognition/", "kg/", "rag/", "vector/", "users/", "admin/"]
    subs = ["图像识别", "图谱检索", "路由/融合", "向量检索", "账号与历史", "管理端业务"]
    for i, (n, s) in enumerate(zip(names, subs)):
        c.box(80 + i * 120, 510, 112, 150, n, [s], fill="#eaf6ee",
              stroke="#4f8a5f", title_size=17, line_size=15)

    c.box(880, 470, 430, 200, "repositories/ + models/", ["SQLAlchemy async", "", "8 张 PG 表：",
                                     "plant · herb · formula",
                                     "corpus_chunk · qa_record",
                                     "recognize_record · session_context · user"], title_size=20, line_size=15)

    c.band(30, 710, 1460, 150, "数据层 Data", label_right=True)
    c.box(90, 760, 390, 80, "PostgreSQL 16", ["业务数据 + pgvector 向量列"], title_size=20, line_size=15)
    c.box(560, 760, 340, 80, "Neo4j 5", ["plant—herb—formula—禁忌 关系边"], title_size=20, line_size=15)
    c.box(980, 760, 400, 80, "Redis 7", ["上下文 · 缓存 · 限流 · token 黑名单"], title_size=20, line_size=14)

    # 展现层 → 接入层
    c.arrow((275, 134), (275, 205))
    c.d.line([(785, 130), (785, 192), (670, 192)], fill="#334155", width=2)
    c.d.line([(1190, 130), (1190, 186), (670, 186)], fill="#334155", width=2)
    c._head(670, 190, math.pi, 11)
    c.arrow((670, 240), (760, 240), "log", dashed=True, label_dy=-16)

    # 接入层 → 应用层
    c.arrow((300, 275), (220, 345), "REST /v1", label_dy=-4)
    c.arrow((220, 441), (220, 510), "依赖注入", label_dy=-16)
    c.d.line([(1100, 393), (1330, 393)], fill="#334155", width=2)
    c.arrow((1330, 393), (1330, 760), "会话上下文 · 限流", dashed=True, label_dy=-14)

    # 模块 → 存储
    c.arrow((300, 660), (300, 760), "SQLAlchemy", label_dy=-16)
    c.arrow((700, 660), (700, 760), "kg.client", label_dy=-16)

    c.text((40, 880), "说明：单栈部署——Vue 只调 /v1；FastAPI 内部按 services 分模块，模块间只经 protocol 接口；"
                      "三种存储各司其职，不跨库直连。", 16, False, "#475569")

    c.save(out)


if __name__ == "__main__":
    draw_arch(ROOT / "docs/05-架构设计/figures/arch-overview.png")
    draw_er(ROOT / "docs/03-需求分析/figures/fig16-ER图.png")
