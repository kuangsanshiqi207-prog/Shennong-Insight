"""Offline by default. --live makes one billable request without retries."""
import argparse
import time
from urllib.parse import urlsplit

import httpx

from app.core.config import settings
from app.core.deepseek_key import BASE

QUESTION = (
    "模拟本地资料：药食同源也常称食药同源。请结合这条资料并联网搜索国家卫生健康委官网"
    "（nhc.gov.cn），核实药食同源在官方文件中的规范表述，并用中文简要解释。"
    "请引用官方网页，仅作概念科普，不给用药或食用建议，限120字。"
)


def parse(msg):
    content = msg["content"]
    calls = [call for step in msg.get("server_tool_calls") or [] for call in step["calls"]
             if call.get("type") == "deepseek_web_search" and call.get("status") == "completed"]
    sources = {item["url"]: item for call in calls for item in call.get("sources") or [] if item.get("url")}
    if not sources:
        raise ValueError("No completed search with sources")
    refs = []
    for item in msg.get("annotations") or []:
        if item.get("type") != "url_citation":
            continue
        ref = item["url_citation"]
        url = ref["url"]
        host = urlsplit(url)
        start, end = ref["start_index"], ref["end_index"]
        if (url in sources and host.scheme == "https" and host.hostname
                and host.hostname.endswith(".gov.cn") and not host.username and not host.password
                and "\\" not in url and not any(ch.isspace() for ch in url)
                and 0 <= start < end <= len(content)):
            refs.append((url, sources[url].get("title") or host.hostname, content[start:end]))
    if not refs:
        raise ValueError("No government citation linked to the search results")
    return refs, len(calls), len(sources)


def check():
    url = "https://www.nhc.gov.cn/example"
    body = "模拟测试内容"
    call = dict(type="deepseek_web_search", status="completed", sources=[dict(url=url)])
    ref = dict(url=url, start_index=0, end_index=len(body))
    msg = dict(content=body, server_tool_calls=[dict(calls=[call])],
               annotations=[dict(type="url_citation", url_citation=ref)])
    assert parse(msg)[0][0][2] == body
    for obj, key, bad in [(call, "status", "failed"), (ref, "url", url+"fake"),
                          (ref, "end_index", 100), (msg, "annotations", []),
                          (msg, "server_tool_calls", [])]:
        original, obj[key] = obj[key], bad
        try:
            parse(msg)
        except ValueError:
            pass
        else:
            raise AssertionError(key)
        finally:
            obj[key] = original
    print("PASS offline")


def usage(u):
    prompt, output = u.get("prompt_tokens"), u.get("completion_tokens")
    if not isinstance(prompt, int) or not isinstance(output, int):
        print("Usage unavailable")
        return
    hit = u.get("prompt_cache_hit_tokens", (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0))
    # Flash CNY rates as of 2026-12-14. Missing cache data is treated as cache miss.
    low = ((prompt - hit) + hit * .02 + output * 4) / 1_000_000
    print(f"Input {prompt}, cached {hit}, output {output}. Estimated CNY {low:.6f}–{2*low:.6f}")


def live():
    if settings.llm_api_base.rstrip("/") not in (BASE, BASE + "/v1") or not settings.llm_api_key:
        raise SystemExit("Official DeepSeek endpoint and configured key required")
    payload = dict(model="deepseek-flash", thinking={"type": "disabled"},
                   tools=[{"type": "deepseek_web_search"}], max_tokens=480, stream=False,
                   messages=[{"role": "user", "content": QUESTION}])
    start = time.monotonic()
    try:
        with httpx.Client(timeout=60, follow_redirects=False) as client:
            response = client.post(BASE + "/chat/completions", json=payload,
                                   headers={"Authorization": "Bearer " + settings.llm_api_key})
        print(f"HTTP {response.status_code} {time.monotonic()-start:.2f}s")
        if response.status_code != 200:
            raise SystemExit("Request failed. No retry.")
        packet = response.json()
        usage(packet.get("usage") or {})
        choice = packet["choices"][0]
        if choice.get("finish_reason") != "stop":
            raise SystemExit("Incomplete response. No retry.")
        msg = choice["message"]
        refs, calls, count = parse(msg)
        urls = list(dict.fromkeys(url.split("#", 1)[0] for url, _, _ in refs))
        print(f"Completed searches {calls}, results {count}, matched citations {len(refs)}, distinct pages {len(urls)}")
        print(msg["content"])
        for url, title, span in refs:
            index = urls.index(url.split("#", 1)[0])
            print(f"[{index + 1}] {title} {url} | 回答引用位置：{span}")
    except httpx.HTTPError as exc:
        raise SystemExit(type(exc).__name__ + ". No retry.") from None
    except (TypeError, KeyError, IndexError, ValueError, AttributeError) as exc:
        print(str(exc) if type(exc) is ValueError else type(exc).__name__)
        raise SystemExit("Search not verified. No retry.") from None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    if parser.parse_args().live:
        live()
    else:
        check()
