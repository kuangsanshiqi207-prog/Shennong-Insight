# -*- coding: utf-8 -*-
"""生成目录结构图：python ops/tools/make_tree.py"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
FONT_REG = "C:/Windows/Fonts/msyh.ttc"
FONT_BOLD = "C:/Windows/Fonts/msyhbd.ttc"

_rows: list[tuple[int, str, str, bool]] = [
    (0, "app/", "运行时代码（进镜像）", True),

    (1, "main.py", "入口：中间件 / 异常 / 健康检查 / 路由", False),
    (1, "api/", "接口层", True),
    (2, "deps.py", "JWT 鉴权依赖", False),
    (2, "routes/", "路由", True),
    (3, "user/", "终端接口：识别、图谱、问答、账号", True),
    (3, "admin/", "管理端接口：药材录入、索引重建", True),
    (3, "internal/", "服务间接口（预留）", True),

    (1, "core/", "通用件：配置、常量、枚举、异常、JWT、响应", True),
    (1, "models/", "表映射（SQLAlchemy ORM 模型）", True),
    (1, "schemas/", "入参 / 出参（Pydantic）", True),
    (1, "repositories/", "数据访问（SQLAlchemy）", True),

    (1, "services/", "业务层", True),
    (2, "recognition/", "识别：预处理、推理、阈值判定", True),
    (2, "kg/", "图谱：卡片、方剂、禁忌", True),
    (2, "rag/", "问答：意图路由、融合、生成", True),
    (2, "vector/", "向量检索", True),
    (2, "users/", "账号与历史", True),
    (2, "admin/", "管理端业务", True),

    (1, "integration/", "Neo4j / LLM / Redis / OSS 客户端", True),

    (0, "ops/", "仓库周边（不进镜像）", True),
    (1, "contracts/", "契约文件", True),
    (1, "deploy/", "compose / Dockerfile / nginx", True),
    (1, "scripts/", "建表、种子、索引", True),
    (1, "tools/", "画图、docx 提取", True),

    (0, "docs/", "需求 / 接口 / 架构文档", True),
    (0, "tests/", "测试", True),
    (1, "contract/", "契约测试：mock 与真实现跑同一组断言", True),
    (1, "unit/", "单元测试", True),
    (0, "web/", "Vue 3 前端", True),
    (0, "README.md", "项目说明", False),
]

ROW_H = 40
INDENT = 36
X0 = 90
NAME_X_OFF = 34
COMMENT_X = 560


def font(bold: bool, size: int):
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)


def row_y(i: int) -> int:
    return 150 + i * ROW_H


def blocks_for_level(level: int) -> list[tuple[int, int]]:
    blocks, start = [], None
    for i, (depth, *_rest) in enumerate(_rows):
        if depth > level:
            if start is None:
                start = i
            end = i
        elif start is not None:
            blocks.append((start, end))
            start = None
    if start is not None:
        blocks.append((start, end))
    return blocks


def build(out: Path) -> None:
    width = 1460
    height = row_y(len(_rows)) + 90
    img = Image.new("RGB", (width, height), "#ffffff")
    d = ImageDraw.Draw(img)

    # 标题
    d.text((60, 42), "神农智鉴 · 目录结构", font=font(True, 34), fill="#12263f")
    d.text((60, 92), "app 是运行的代码，ops 是围着项目转的东西，docs 是文档。",
           font=font(False, 18), fill="#64748b")

    # 层级竖线（每个 level 一段连续子树画一条）
    for level in range(0, 4):
        x = X0 + level * INDENT - 18
        for start, end in blocks_for_level(level):
            y1 = row_y(start) - 16
            y2 = row_y(end) + 16
            d.line([(x, y1), (x, y2)], fill="#dbe3ec", width=2)
            d.line([(x, row_y(start)), (x + 12, row_y(start))], fill="#dbe3ec", width=2)

    # 行
    for i, (depth, name, comment, is_dir) in enumerate(_rows):
        y = row_y(i)
        x = X0 + depth * INDENT

        if is_dir:
            # 文件夹图标
            d.rounded_rectangle((x, y + 4, x + 22, y + 26), radius=4,
                                fill="#dbeafe", outline="#3b82f6", width=2)
            d.rectangle((x + 2, y + 2, x + 11, y + 7), fill="#3b82f6")
            name_color = "#12263f"
            f = font(True, 19)
        else:
            d.ellipse((x + 6, y + 12, x + 16, y + 22), fill="#94a3b8")
            name_color = "#334155"
            f = font(False, 19)

        d.text((x + NAME_X_OFF, y + 2), name, font=f, fill=name_color)
        d.text((COMMENT_X, y + 5), comment, font=font(False, 16), fill="#7c8798")

    # 图例
    legend_y = row_y(len(_rows)) + 24
    d.line([(60, legend_y - 16), (width - 60, legend_y - 16)], fill="#e2e8f0", width=2)
    d.rounded_rectangle((60, legend_y, 74, legend_y + 14), radius=3,
                        fill="#dbeafe", outline="#3b82f6", width=1)
    d.text((84, legend_y - 3), "目录", font=font(False, 15), fill="#64748b")
    d.ellipse((170, legend_y + 4, 180, legend_y + 14), fill="#94a3b8")
    d.text((190, legend_y - 3), "文件", font=font(False, 15), fill="#64748b")
    d.text((280, legend_y - 3), "右列为该目录放什么", font=font(False, 15), fill="#64748b")

    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "PNG")
    print("saved", out)


if __name__ == "__main__":
    build(ROOT / "docs/目录结构图.png")
