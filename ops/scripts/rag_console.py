"""Interactive, local-only inspection of retrieval candidates."""
import argparse
import os
from time import perf_counter

from app.core.config import MAX_QUESTION_CHARS
from app.services.context.scope import Scope
from app.services.rag.search.router import BOOKS, plan

HELP = """直接输入问题，例如：甘草有哪些别名？
/entry 甘草   限定篇名，后续可用“它”追问；/entry * 清除
/book 本草纲目  限定书名；/book * 清除。问题中明确指定的书名仅对本轮生效
/top 3        每本显示 1–10 条
/show 1       展开上次结果的完整切片
/reset        清除筛选和上次结果
/help         查看命令    /quit 退出"""


class Console:
    def __init__(self, engine):
        self.engine = engine
        self.names = set(engine.names)
        self.reset()

    def reset(self):
        self.entry = self.book = None
        self.top = 3
        self.last = []

    def execute(self, line):
        line = line.strip()
        if not line:
            return
        cmd, _, arg = line.partition(" ")
        arg = arg.strip().strip("《》")
        if cmd == "/help":
            print(HELP)
        elif cmd == "/reset":
            self.reset()
        elif cmd == "/show":
            if not arg.isdecimal() or not 1 <= int(arg) <= len(self.last):
                raise ValueError("请输入上次结果中的编号")
            self.display(int(arg), self.last[int(arg)-1], full=True)
        elif cmd == "/top":
            if not arg.isdecimal() or not 1 <= int(arg) <= 10:
                raise ValueError("数量范围为 1–10")
            self.top = int(arg)
        elif cmd in ("/entry", "/book"):
            valid = self.names if cmd == "/entry" else BOOKS
            if arg != "*" and (not arg or arg not in valid):
                raise ValueError("未找到对应篇名或书名，原筛选条件未改变")
            setattr(self, cmd[1:], None if arg == "*" else arg)
            self.last = []
        elif line.startswith("/"):
            raise ValueError("未知命令，输入 /help 查看帮助")
        else:
            self.ask(line)

    def ask(self, question):
        self.last = []
        if len(question) > MAX_QUESTION_CHARS:
            raise ValueError(f"问题限 {MAX_QUESTION_CHARS} 字")
        scope = Scope(self.entry or "全文检索", entries=(self.entry,) if self.entry else ())
        decision = plan(question, scope)
        if decision.reason not in ("", "MAPPING_REQUIRED"):
            print("跳过查询：", decision.reason)
            return
        if any(w in question for w in ("药典", "现代", "图谱", "方剂", "成药", "哪些方")):
            print("当前工具仅检索古籍，不提供图谱或药典结论。")
            return
        query = question
        if self.entry and self.entry not in question:
            query = self.entry + " " + question
        start = perf_counter()
        print("古籍检索 | 仅供本地核对，分数不代表可信度")
        for book in decision.books or (self.book,):
            times = {}
            hits = self.engine.retrieve(query, top_k=self.top, entries=scope.entries or None,
                                        book=book, preview=True, timings=times)
            if not hits:
                print(book or "全部书目", "无匹配篇章")
                continue
            print("  ".join(f"{key} {value*1000:.1f} ms" for key, value in times.items()))
            for hit in hits:
                self.last.append(hit)
                self.display(len(self.last), hit)
        print(f"共 {len(self.last)} 条 | 总耗时 {perf_counter()-start:.3f} s")

    @staticmethod
    def display(i, row, full=False):
        print(f"[{i}] 《{row['title']}》{row['section']} | {row['chunk_id']} | {row['license']}")
        cosine = "" if row["cosine"] is None else f"余弦 {row['cosine']:.4f}  "
        print(f"    融合 {row['score']:.4f}  {cosine}BM25 {row['bm25']:.2f}")
        text = row["text"]
        print("   ", text if full or len(text) <= 100 else text[:100] + "…")


def main():
    parser = argparse.ArgumentParser(description="神农智鉴本地检索调试")
    parser.add_argument("question", nargs="?", help="可选，单次查询后退出")
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    from app.services.rag.search.retrieval import local_retriever

    print("加载本地古籍索引…", flush=True)
    try:
        engine = local_retriever()
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(f"{exc}。检查 SN_BGE_DIR 和索引，按 README 重建。")
    print("BGE + BM25 混合检索" if engine.vector is not None else "BM25 关键词检索（未加载 BGE）")
    console = Console(engine)
    print(f"已加载 {len(engine.rows)} 条 | 预览模式，无外部模型调用")
    if args.question:
        try:
            console.ask(args.question)
        except ValueError as exc:
            parser.error(str(exc))
        return
    print(HELP)
    while True:
        try:
            line = input(f"[{console.book or '全部古籍'} / {console.entry or '全部篇名'}] > ")
            if line.strip() in ("/quit", "/exit"):
                break
            console.execute(line)
        except (EOFError, KeyboardInterrupt):
            break
        except ValueError as exc:
            print(exc)


if __name__ == "__main__":
    main()
