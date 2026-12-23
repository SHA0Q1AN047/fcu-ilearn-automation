#!/usr/bin/env python3
"""Read FCU iLearn in an authenticated browser, compare activity snapshots, and track reading."""
import argparse
import contextlib
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.parse import parse_qs, urlsplit

BASE = "https://ilearn.fcu.edu.tw"
TAIPEI = dt.timezone(dt.timedelta(hours=8), "Asia/Taipei")
ROSTER_URL = BASE + "/my/courses.php"
NEXT = '#region-main [data-region="page-item"][data-control="next"] a'
PREVIOUS = '#region-main [data-region="page-item"][data-control="previous"] a'
CLEAN = r'const clean = s => (s || "").replace(/\s+/g," ").trim(); const main = document.querySelector("#region-main");'
ROSTER = r'''(() => {''' + CLEAN + r'''
  if (!main) return {url:location.href};
  const control = key => main.querySelector('[data-region="page-item"][data-control="'+key+'"]');
  const enabled = el => !!el && !el.classList.contains("disabled") && el.getAttribute("aria-disabled") !== "true";
  const links = [...main.querySelectorAll('a[href*="/course/view.php?id="]')].filter(a=>a.innerText.trim()&&new URL(a.href).origin===location.origin).map(a=>[clean(a.innerText).replace(/^課程名稱\s*|^Course name\s*/i,""),a.href]);
  const group = main.querySelector('[data-filter="grouping"][aria-current="true"]');
  return {url:location.href,title:document.title,links,
    empty:/沒有課程|沒有任何課程|No courses|No results/i.test(main.innerText),
    next:enabled(control("next")),previous:enabled(control("previous")),
    paginationKnown:!main.querySelector(".pagination")||!!control("next"),
    filter:group?.getAttribute("data-value")||null,
    searched:[...main.querySelectorAll('input[type="search"]')].some(x=>x.value.trim()),
    controls:[...main.querySelectorAll(".pagination [aria-label]")].map(x=>x.getAttribute("aria-label"))}
})()'''
COURSE = r'''(() => {''' + CLEAN + r'''
  if (!main) return {url:location.href};
  const items = [...main.querySelectorAll('a[href*="/mod/"][href*="/view.php?id="]')].filter(a=>new URL(a.href).origin===location.origin).map(a=>({
    title:clean(a.innerText),url:a.href,
    details:clean(a.closest("li.activity,.activity")?.querySelector(".activity-information,.availabilityinfo")?.innerText)
  })).filter(x=>x.title);
  const pick = re => [...new Map(items.filter(x=>re.test(x.url)).map(x=>[x.url,x])).values()];
  const activities = pick(/\/mod\/(forum|assign|quiz|workshop|lti|feedback|url|choice|data|lesson|scorm|h5pactivity)\//);
  const materials = pick(/\/mod\/(resource|folder|page|book)\//);
  const restrictions = [...main.querySelectorAll(".availabilityinfo")].map(e=>[clean(e.closest("li.activity,.activity")?.querySelector(".activityname")?.innerText),clean(e.innerText)]).filter(x=>x[0]);
  return {url:location.href,title:document.querySelector("h1")?.innerText,activities,materials,restrictions}
})()'''
INDEX = r'''(() => {''' + CLEAN + r'''
  if (!main) return {url:location.href};
  return {url:location.href,title:document.title,notes:clean(main.innerText).slice(0,700),
    tables:[...main.querySelectorAll("table")].map(t=>[...t.rows].map(r=>({cells:[...r.cells].map(c=>clean(c.innerText)),links:[...r.querySelectorAll("a[href*='/mod/'][href*='/view.php?id=']")].map(a=>[clean(a.innerText),a.href])})).filter(r=>r.cells.some(Boolean)))}
})()'''
FORUM = r'''(() => {''' + CLEAN + r'''
  if (!main) return {url:location.href};
  const links = [...main.querySelectorAll("a[href*='discuss.php']")].map(a=>({title:clean(a.innerText),url:a.href,row:clean(a.closest("tr")?.innerText)})).filter(x=>x.title && !x.url.includes("#") && !/^[0-9]+$/.test(x.title));
  return {url:location.href,title:document.title,heading:document.querySelector("h2")?.innerText,
    links:[...new Map(links.map(x=>[x.url,x])).values()],notes:clean(main.innerText).slice(0,700),
    pagination:[...main.querySelectorAll(".pagination a[href],a[rel='next']")].map(a=>a.href)}
})()'''
DETAIL = r'''(() => {''' + CLEAN + r'''
  if (!main) return {url:location.href};
  const safe = href => {try {const u=new URL(href);return u.protocol==="https:"&&![...u.searchParams.keys()].some(k=>/sesskey|token|password|credential|secret|signature/i.test(k));}catch{return false;}};
  return {url:location.href,title:document.title,heading:document.querySelector("h1")?.innerText,
    text:main.innerText,links:[...main.querySelectorAll("a[href]")].map(a=>[clean(a.innerText),a.href]).filter(x=>x[0]&&safe(x[1])),
    images:[...main.querySelectorAll("img")].filter(i=>i.getBoundingClientRect().width>0&&safe(i.currentSrc||i.src)).map(i=>({alt:i.alt,url:i.currentSrc||i.src}))}
})()'''


class BrowserError(RuntimeError):
    pass


class LoginRequired(BrowserError):
    pass


def require_read_url(url):
    u = urlsplit(url)
    allowed = (u.path in ("/my/courses.php", "/course/view.php", "/mod/forum/discuss.php",
                          "/mod/assign/index.php", "/mod/quiz/index.php", "/mod/quiz/review.php")
               or re.fullmatch(r"/mod/[a-z0-9_]+/view\.php", u.path))
    if (u.scheme, u.netloc) != ("https", "ilearn.fcu.edu.tw") or not allowed:
        raise ValueError("只接受 FCU iLearn 的 HTTPS 課程、活動、索引或回顧頁。")
    if any(re.search(r"sesskey|token|password|action|delete|submit|confirm", k, re.I)
           for k in parse_qs(u.query)):
        raise ValueError("網址包含可能變更狀態或敏感的參數。")
    return url


def same_page(actual, expected):
    a, b = urlsplit(actual), urlsplit(expected)
    return (a.scheme, a.netloc, a.path, parse_qs(a.query)) == (b.scheme, b.netloc, b.path, parse_qs(b.query))


class Browser:
    def __init__(self, session, headed=False, profile=None):
        self.args = ["agent-browser", "--session", session, "--json"]
        if headed:
            self.args.append("--headed")
        if profile:
            self.args.extend(["--profile", profile])
        self.previous_tab = None
        self.tab = f"ilearn-audit-{os.getpid()}"

    def command(self, *args, timeout=25):
        try:
            response = subprocess.run([*self.args, *args], capture_output=True, text=True, timeout=timeout)
            data = json.loads(response.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            raise BrowserError(f"agent-browser {args[0]} 無法完成（{type(exc).__name__}）。") from exc
        if not isinstance(data, dict) or not data.get("success"):
            raise BrowserError(f"agent-browser {args[0]} 失敗，請檢查瀏覽器或以正常介面補查。")
        return data.get("data", {})

    def __enter__(self):
        tabs = self.command("tab", "list").get("tabs", [])
        self.previous_tab = next((t["tabId"] for t in tabs if t.get("active")), None)
        self.command("tab", "new", "--label", self.tab)
        return self

    def __exit__(self, *exc):
        with contextlib.suppress(BrowserError):
            self.command("tab", "close", self.tab)
        if self.previous_tab:
            with contextlib.suppress(BrowserError):
                self.command("tab", self.previous_tab)

    def wait_page(self, url, expression, ready):
        deadline = time.monotonic() + 15
        while True:
            data = self.command("eval", expression).get("result") or {}
            actual = data.get("url", "")
            if urlsplit(actual).path.startswith("/login/"):
                raise LoginRequired("iLearn 登入失效。請在同一 agent-browser 工作階段正常登入後重試。")
            if same_page(actual, url) and data.get("title") and ready(data):
                return data
            if time.monotonic() >= deadline:
                raise BrowserError(f"目標頁面未就緒：{url}")
            time.sleep(0.35)

    def page(self, url, expression, ready):
        require_read_url(url)
        for attempt in range(2):
            try:
                self.command("open", url)
                return self.wait_page(url, expression, ready)
            except LoginRequired:
                raise
            except BrowserError:
                if attempt:
                    raise

    def roster_step(self, selector, old):
        self.command("click", selector)
        return self.wait_page(ROSTER_URL, ROSTER,
                              lambda p: bool(p.get("links")) and roster_ids(p) != roster_ids(old))


def item_id(url):
    params = parse_qs(urlsplit(url).query)
    return (params.get("id") or params.get("d") or [""])[0]


def course_url(cid):
    return f"{BASE}/course/view.php?id={cid}"


def forum_url(fid):
    return f"{BASE}/mod/forum/view.php?id={fid}"


def index_url(cid, kind):
    return f"{BASE}/mod/{kind}/index.php?id={cid}"


def roster_ids(page):
    return frozenset(item_id(url) for _, url in page.get("links", []))


def course_roster(browser):
    page = browser.page(ROSTER_URL, ROSTER, lambda p: bool(p.get("links")) or p.get("empty"))
    seen = set()
    while page.get("previous"):
        key = roster_ids(page)
        if key in seen:
            raise BrowserError("課程清單上一頁重複，請從課程清單補查。")
        seen.add(key)
        page = browser.roster_step(PREVIOUS, page)
    links = {}
    seen.clear()
    pages = 0
    while True:
        key = roster_ids(page)
        if key in seen:
            raise BrowserError("課程清單下一頁重複，請補查分頁。")
        seen.add(key)
        pages += 1
        for name, url in page.get("links", []):
            require_read_url(url)
            links[url] = name
        if not page.get("paginationKnown"):
            raise BrowserError("課程清單分頁介面無法辨識，請補查。")
        if not page.get("next"):
            break
        page = browser.roster_step(NEXT, page)
    return {"url": ROSTER_URL, "title": page["title"], "links": [[name, url] for url, name in links.items()],
            "pages": pages, "filter": page.get("filter"), "searched": bool(page.get("searched")), "complete": True}


def unique_topics(data):
    topics = {}
    for row in data.get("links", []):
        u = urlsplit(row["url"])
        params = parse_qs(u.query)
        if (u.scheme, u.netloc, u.path) != ("https", "ilearn.fcu.edu.tw", "/mod/forum/discuss.php"):
            continue
        if "d" not in params or "parent" in params or u.fragment:
            continue
        if re.fullmatch(r"\d{4}/\d+/\d+\([^)]+\)\s+\d{1,2}:\d{2}", row["title"]):
            continue
        if params["d"][0].isdigit():
            topics[params["d"][0]] = row
    return topics


def read_forum(browser, fid):
    first = forum_url(fid)
    queue, visited, topics = [first], set(), {}
    expected = None
    heading = None
    unsupported = False
    while queue:
        url = queue.pop(0)
        if url in visited:
            continue
        visited.add(url)
        page = browser.page(url, FORUM, lambda p: "links" in p and bool(p.get("notes")))
        heading = heading or page.get("heading") or page["title"]
        topics.update(unique_topics(page))
        count = re.search(r"Showing\s+(\d+)\s+of\s+(\d+)\s+discussions", page.get("notes", ""), re.I)
        if count:
            expected = max(expected or 0, int(count[2]))
        for href in page.get("pagination", []):
            u = urlsplit(href)
            if (u.scheme, u.netloc, u.path) == ("https", "ilearn.fcu.edu.tw", "/mod/forum/view.php") and item_id(href) == str(fid):
                require_read_url(href)
                if href not in visited and href not in queue:
                    queue.append(href)
            else:
                unsupported = True
    complete = not unsupported and (expected is None or len(topics) >= expected)
    return {"url": first, "title": heading, "links": list(topics.values()), "pages": len(visited), "complete": complete}


def index_rows(data):
    result = {}
    for table in data.get("tables", []):
        for row in table[1:]:
            cells = row["cells"]
            if len(cells) > 2:
                key = row["links"][0][1] if row["links"] else cells[1]
                result[key] = row
    return result


def read_json(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        temporary = Path(handle.name)
    os.replace(temporary, path)


@contextlib.contextmanager
def state_lock(root):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / ".lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            if handle.seek(0, os.SEEK_END) == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def prior_snapshot(root, state):
    name = state.get("last_snapshot")
    if not name:
        return None
    if not re.fullmatch(r"audit-\d{8}-\d{6}-\d{6}", name):
        raise ValueError("比對基準名稱無效。")
    path = root / "snapshots" / name
    if not (path / "delta.json").is_file():
        raise ValueError("找不到前一次已確認快照，請檢查本機資料目錄。")
    return path


def audit(browser, root):
    state = read_json(root / "state.json", {})
    previous = prior_snapshot(root, state)
    started = dt.datetime.now(TAIPEI)
    out = root / "snapshots" / ("audit-" + started.strftime("%Y%m%d-%H%M%S-%f"))
    result = {"snapshot": str(out), "base_snapshot": state.get("last_snapshot"),
              "initial_baseline": previous is None, "checked_at": started.isoformat(timespec="seconds"),
              "courses": [], "counts": {}, "changes": [], "errors": []}

    def capture(key, read):
        try:
            live = read()
            write_json(out / f"{key}.json", live)
            kind = key.split("-")[0]
            result["counts"][kind] = result["counts"].get(kind, 0) + 1
            old = read_json(previous / f"{key}.json", {}) if previous else {}
            return live, old
        except LoginRequired:
            raise
        except (BrowserError, ValueError) as exc:
            result["errors"].append({"page": key, "reason": str(exc)})
            return {}, {}

    try:
        roster, previous_roster = capture("roster", lambda: course_roster(browser))
        result["roster_scope"] = {"filter": roster.get("filter"), "searched": roster.get("searched"),
                                  "pages": roster.get("pages")}
        # Scope changes must be visible; an accidental filter must not overwrite
        # a previously complete baseline for a different course set.
        if previous_roster and (previous_roster.get("filter"), previous_roster.get("searched")) != (roster.get("filter"), roster.get("searched")):
            result["errors"].append({"page": "roster", "reason": "課程清單篩選條件與上次不同；請恢復原篩選，或使用另一個 --state-dir。"})
        if roster.get("searched"):
            result["errors"].append({"page": "roster", "reason": "課程清單有搜尋條件，清除搜尋後再建立完整基準。"})
        for name, url in roster.get("links", []):
            cid = item_id(url)
            result["courses"].append([name, url])
            live, old = capture(f"course-{cid}", lambda: browser.page(url, COURSE, lambda p: "activities" in p))
            if not live:
                continue
            change = {"course": cid, "title": live["title"], "items": [], "materials": [], "topics": [],
                      "indexes": [], "restrictions": [], "cleared_restrictions": []}
            for field in ("activities", "materials"):
                before = {a["url"]: a for a in old.get(field, [])}
                for row in live.get(field, []):
                    href = row["url"]
                    if field == "activities" and "/mod/forum/" in href:
                        fid = item_id(href)
                        forum, prior = capture(f"forum-{cid}-{fid}", lambda: read_forum(browser, fid))
                        if not forum:
                            continue
                        if not forum["complete"]:
                            result["errors"].append({"page": f"forum-{cid}-{fid}", "reason": "討論區可能尚有未讀分頁。"})
                        known = unique_topics(prior)
                        change["topics"].extend(t for k, t in unique_topics(forum).items() if k not in known or t["title"] != known[k]["title"])
                    elif href not in before or row.get("details") != before[href].get("details") or row.get("title") != before[href].get("title"):
                        change["items" if field == "activities" else "materials"].append(row)
            if old:
                change["restrictions"] = [x for x in live["restrictions"] if x not in old["restrictions"]]
                change["cleared_restrictions"] = [x for x in old["restrictions"] if x not in live["restrictions"]]
            for kind in ("assign", "quiz"):
                key = f"{kind}-{cid}"
                if not any(f"/mod/{kind}/" in a["url"] for a in live["activities"]) and not (previous and (previous / f"{key}.json").exists()):
                    continue
                current, prior = capture(key, lambda: browser.page(index_url(cid, kind), INDEX, lambda p: bool(p.get("notes"))))
                prior_rows = index_rows(prior)
                change["indexes"].extend(dict(row, kind=kind) for k, row in index_rows(current).items() if row != prior_rows.get(k))
            if any(change[k] for k in ("items", "materials", "topics", "indexes", "restrictions", "cleared_restrictions")):
                result["changes"].append(change)
    except LoginRequired as exc:
        result["errors"].append({"page": "login", "reason": str(exc)})
    result["elapsed_seconds"] = round((dt.datetime.now(TAIPEI) - started).total_seconds(), 1)
    write_json(out / "delta.json", result)
    return result


def commit_audit(root, snapshot):
    root = root.resolve()
    snapshot = snapshot.resolve()
    if snapshot.parent != root / "snapshots":
        raise ValueError("只接受目前資料目錄下的快照。")
    result = read_json(snapshot / "delta.json")
    if not result or result.get("errors") or not result.get("courses"):
        raise ValueError("快照不完整或無課程，保留現有基準。")
    state = read_json(root / "state.json", {})
    if state.get("last_snapshot") != result["base_snapshot"]:
        raise ValueError("比對基準已變更，請重新掃描。")
    state.update(last_snapshot=snapshot.name, checked_at=result["checked_at"])
    write_json(root / "state.json", state)
    return {"committed": str(snapshot), "checked_at": state["checked_at"]}


def reading_record(root, cid, resource, section, pages):
    if pages[0] < 1 or pages[1] < pages[0]:
        raise ValueError("頁數必須是有效的起訖範圍。")
    path = root / "reading.json"
    data = read_json(path, {})
    items = data.setdefault(str(cid), [])
    entry = {"resource": resource, "section": section, "pages": pages}
    if not any(all(item.get(k) == v for k, v in entry.items()) for item in items):
        entry["completed_date"] = dt.datetime.now(TAIPEI).date().isoformat()
        items.append(entry)
        write_json(path, data)
    return {"course_id": cid, "finished": items}


def inspect(browser, root, args):
    action = args.action
    if action == "courses":
        return course_roster(browser)
    if action == "course":
        return browser.page(course_url(args.id), COURSE, lambda p: "activities" in p)
    if action in ("assign-index", "quiz-index"):
        return browser.page(index_url(args.id, action.split("-")[0]), INDEX, lambda p: bool(p.get("notes")))
    if action == "forum":
        return read_forum(browser, args.id)
    if action == "detail":
        return browser.page(args.url, DETAIL, lambda p: bool(p.get("text")))
    if action == "reading":
        page = browser.page(course_url(args.id), COURSE, lambda p: "materials" in p)
        return {"course": page["title"], "url": page["url"], "materials": page["materials"],
                "finished": read_json(root / "reading.json", {}).get(str(args.id), [])}
    raise ValueError("無法辨識指令。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", default="fcu-ilearn", help="使用既有 agent-browser 工作階段名稱")
    parser.add_argument("--state-dir", type=Path, help="本機私人資料目錄；預設依工作階段分開")
    parser.add_argument("--headed", action="store_true", help="使用可見瀏覽器視窗")
    parser.add_argument("--profile", help="可選的既有 agent-browser Chrome profile")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("courses", help="查詢目前可見的所有課程及分頁")
    sub.add_parser("audit", help="完整掃描課程，對照上次已確認快照")
    sub.add_parser("commit-audit", help="完整核對並回報後，儲存此次快照為基準").add_argument("snapshot", type=Path)
    for name in ("course", "quiz-index", "assign-index", "forum", "reading"):
        sub.add_parser(name).add_argument("id", type=int)
    sub.add_parser("detail").add_argument("url")
    record = sub.add_parser("record-reading", help="實際閱讀後保存已確認的教材範圍")
    record.add_argument("course_id", type=int)
    record.add_argument("resource_id", type=int)
    record.add_argument("--section", required=True)
    record.add_argument("--pages", type=int, nargs=2, required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.session):
        parser.error("--session 只能包含英數字、連字號或底線")
    root = (args.state_dir or Path.home() / ".local" / "state" / "fcu-ilearn-automation" / args.session).resolve()
    try:
        with state_lock(root):
            if args.action == "commit-audit":
                result = commit_audit(root, args.snapshot)
            elif args.action == "record-reading":
                result = reading_record(root, args.course_id, args.resource_id, args.section, args.pages)
            else:
                session_lock = Path.home() / ".local" / "state" / "fcu-ilearn-automation" / ".browser-locks" / args.session
                with state_lock(session_lock):
                    with Browser(args.session, args.headed, args.profile) as browser:
                        result = audit(browser, root) if args.action == "audit" else inspect(browser, root, args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result.get("errors") or result.get("complete") is False else 0
    except (BrowserError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
