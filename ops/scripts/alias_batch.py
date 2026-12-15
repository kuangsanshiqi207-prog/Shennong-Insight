"""Review candidates in resumable groups of ten. No automatic publication."""

import argparse
import hashlib
import json
import re
import sqlite3
import time
from collections import Counter, defaultdict
from contextlib import closing

import httpx

from app.core.deepseek_key import require_key
from app.services.rag.understanding.aliases import AliasIndex, candidates
from app.services.vector.index import DATA, load_rows
from ops.scripts.alias_pilot import batch_body, parse_response, request_batch, verify

ROOT = DATA / "cleaned" / "alias_batch"
LIMIT = 5_000_000  # micro-yuan, Flash peak price, no cache discount
NEGATIVE = {
    ("C006-0467-0002", "太乙紫金丹"),
    ("C006-0467-0002", "玉枢丹"),
    ("C006-1837-0004", "茸珠丹"),
}
SPECIAL = NEGATIVE | {("C004-0125-0001", "大苦"), ("C006-0772-0001", "大苦")}


def dataset():
    rows = load_rows()
    checked = AliasIndex(rows)
    seen = defaultdict(set)
    items = []
    for r in rows:
        entry = r["entry_name"]
        for alias, marker in dict(candidates(r)).items():
            if alias == entry:
                continue
            seen[alias].add(entry)
            chunk = r["chunk_id"]
            known = any(
                x["chunk_id"] == chunk and alias in names
                for x, names, _ in checked.forward.get(entry, ())
            )
            text = r["text"]
            pos = text.index(marker) + marker.index(alias)
            items.append(
                {
                    "entry": entry,
                    "alias": alias,
                    "book": r["title"],
                    "chunk": chunk,
                    "text": text[max(0, pos - 85) : pos + len(alias) + 85],
                    "license": r["license"],
                    "expected": "yes"
                    if known
                    else "no"
                    if (chunk, alias) in NEGATIVE
                    else None,
                }
            )

    def rank(x):
        special = (x["chunk"], x["alias"]) in SPECIAL
        category = (
            0
            if special
            else 1
            if x["expected"]
            else 2
            if len(seen[x["alias"]]) > 1
            else 3
        )
        return category, hashlib.sha256((x["chunk"] + x["alias"]).encode()).digest()

    items.sort(key=rank)
    # Sample both ambiguous and single-entry names before the rest.
    first = items[:5]
    for group, count in [(1, 15), (2, 40), (3, 40)]:
        pool = [x for x in items[5:] if rank(x)[0] == group]
        representatives = {x["book"]: x for x in reversed(pool)}
        first.extend(
            (
                list(representatives.values())
                + [x for x in pool if x not in representatives.values()]
            )[:count]
        )
    ordered = first + [x for x in items if x not in first]
    for i, x in enumerate(ordered, 1):
        x.update(id=i, ambiguous=len(seen[x["alias"]]) > 1)
    return ordered


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)


def validate_items(group, raw):
    payload = json.loads(raw)
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise TypeError("响应缺少 items 数组")
    indexed = defaultdict(list)
    for item in payload["items"]:
        if isinstance(item, dict) and type(item.get("id")) is int:
            indexed[item["id"]].append(item)
    output = []
    for row in group:
        rid = row["id"]
        try:
            if len(indexed[rid]) != 1:
                raise ValueError("编号缺失或重复")
            record = verify([row], json.dumps({"items": indexed[rid]}))[0]
        except ValueError as exc:
            detail = exc.errors()[0]["type"] if hasattr(exc, "errors") else str(exc)
            record = {
                **row,
                "label": "uncertain",
                "quote": None,
                "reason": "待人工复核",
                "validation_error": detail,
            }
        record["model_label"] = (
            record["label"] if "validation_error" not in record else None
        )
        if record["label"] == "yes":
            for match in re.finditer(
                r"([㐀-鿿]{2,10}丸)[∶：，]一名[^。；！？]*", row["text"]
            ):
                if row["alias"] in match[0] and row["entry"] not in match[1]:
                    record["label"] = "uncertain"
                    record["validation_error"] = "引文可能指向方剂而非当前药材"
                    break
        record["ambiguous"] = row["ambiguous"]
        output.append(record)
    if all(i["model_label"] is None for i in output):
        raise ValueError("整批均未通过校验：" + output[0]["validation_error"])
    return output


def review(db, rows, key, folder, retry=False):
    folder.mkdir(parents=True, exist_ok=True)
    db.execute(
        "CREATE TABLE IF NOT EXISTS calls (batch TEXT, cost INTEGER, tokens INTEGER, result TEXT)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS responses (call_id INTEGER PRIMARY KEY, content TEXT, finish TEXT)"
    )
    results = []
    for start in range(0, len(rows), 10):
        group = rows[start : start + 10]
        body = batch_body(group)
        encoded = json.dumps(body, ensure_ascii=False).encode()
        digest = hashlib.sha256(encoded).hexdigest()
        # Reserve one token per UTF-8 byte plus wrapper overhead and full output.
        reserve = 2 * (len(encoded) + 512) + 8 * body["max_tokens"]
        for attempt in range(2 if retry else 1):
            with db:
                db.execute("BEGIN IMMEDIATE")
                cached = db.execute(
                    "SELECT result FROM calls WHERE batch=? AND result IS NOT NULL",
                    (digest,),
                ).fetchone()
                if cached:
                    raw = cached[0]
                    break
                spent = db.execute(
                    "SELECT coalesce(sum(cost),0) FROM calls"
                ).fetchone()[0]
                if spent + reserve > LIMIT:
                    raise SystemExit("达到 5 元保守预算，已暂停。")
                call = db.execute(
                    "INSERT INTO calls VALUES(?,?,0,NULL)",
                    (digest, reserve if key else 0),
                ).lastrowid
            try:
                if key:
                    data = request_batch(key, body)
                    if not isinstance(data, dict):
                        raise ValueError("响应不是 JSON 对象")
                    choices = data.get("choices")
                    if (
                        isinstance(choices, list)
                        and choices
                        and isinstance(choices[0], dict)
                    ):
                        choice = choices[0]
                        message = choice.get("message")
                        content = (
                            message.get("content")
                            if isinstance(message, dict)
                            else None
                        )
                        with db:
                            db.execute(
                                "INSERT INTO responses VALUES(?,?,?)",
                                (
                                    call,
                                    content if isinstance(content, str) else None,
                                    str(choice.get("finish_reason")),
                                ),
                            )
                    usage = data.get("usage") or {}
                    p, c = usage.get("prompt_tokens"), usage.get("completion_tokens")
                    if type(p) is int and p > 0 and type(c) is int and c >= 0:
                        with db:
                            db.execute(
                                "UPDATE calls SET cost=?,tokens=? WHERE rowid=?",
                                (2 * p + 8 * c, p + c, call),
                            )
                    raw, _ = parse_response(data)
                else:
                    raw = json.dumps(
                        {
                            "items": [
                                {
                                    "id": r["id"],
                                    "quote": r["alias"],
                                    "label": "uncertain",
                                    "reason": "离线流程测试",
                                }
                                for r in group
                            ]
                        }
                    )
                validate_items(group, raw)
            except (httpx.HTTPError, ValueError, TypeError, SystemExit) as exc:
                if (
                    not retry
                    or attempt
                    or (
                        isinstance(exc, httpx.HTTPStatusError)
                        and exc.response.status_code not in (429, 500, 502, 503, 504)
                    )
                ):
                    detail = (
                        str(exc)
                        if isinstance(exc, (SystemExit, ValueError, TypeError))
                        else type(exc).__name__
                    )
                    raise SystemExit(
                        f"第 {start // 10 + 1} 批失败，调用编号 {call}，{detail}。重跑可续传。"
                    ) from None
                time.sleep(2)
                continue
            with db:
                db.execute("UPDATE calls SET result=? WHERE rowid=?", (raw, call))
            break
        items = validate_items(group, raw)
        for item in items:
            if "validation_error" in item:
                print(
                    f"记录 {item['id']} {item['entry']} / {item['alias']} 待复核：{item['validation_error']}"
                )
        results.extend(items)
        cost, tokens = db.execute("SELECT sum(cost),sum(tokens) FROM calls").fetchone()
        print(
            f"{len(results)}/{len(rows)} | {tokens} tokens | 累计预算占用 ¥{cost / 1e6:.5f}",
            flush=True,
        )
    report = {
        "mode": "live" if key else "offline",
        "labels": dict(Counter(x["label"] for x in results)),
        "budget_used": cost / 1e6,
        "tokens": tokens,
        "items": results,
        "invalid_ids": [x["id"] for x in results if "validation_error" in x],
    }
    if key:
        report["model_controls"] = dict(
            Counter(
                x["expected"] + "->" + (x["model_label"] or "invalid")
                for x in results
                if x["expected"]
            )
        )
        report["controls"] = dict(
            Counter(x["expected"] + "->" + x["label"] for x in results if x["expected"])
        )
    save(folder / f"report_{len(rows)}.json", report)
    print(report.get("controls", report["labels"]))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="发送真实请求，默认100条")
    parser.add_argument("--allow-pending", action="store_true", help="允许发送待核片段")
    parser.add_argument("--all", action="store_true", help="扩展至全量")
    parser.add_argument(
        "--retry", action="store_true", help="每批最多额外重试一次，可能再次计费"
    )
    args = parser.parse_args()
    folder = ROOT / ("live" if args.live else "offline")
    folder.mkdir(parents=True, exist_ok=True)
    items = dataset()
    rows = items if args.all else items[:100]
    key = None
    if args.live:
        if args.all and not (folder / "report_100.json").exists():
            raise SystemExit("请先完成 100 条真实验证并检查报告。")
        allowed = {"公版", "授权"} | ({"pending"} if args.allow_pending else set())
        if any(x["license"] not in allowed for x in rows):
            raise SystemExit("未发送。允许外发待核片段时才加 --allow-pending。")
        key = require_key()
        if not key:
            raise SystemExit("未提供密钥")
    with closing(sqlite3.connect(folder / "progress.sqlite3")) as db:
        review(db, rows, key, folder, args.retry)


if __name__ == "__main__":
    main()
