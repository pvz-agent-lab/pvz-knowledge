"""Traverse a DokuWiki index and its references. Run from the repository root."""
import argparse
from collections import deque
from hashlib import sha256
import json
from pathlib import Path
import re
import time
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup
import requests

AGENT = "PvZKnowledge/1.0 (+https://github.com/pvz-agent-lab/pvz-knowledge)"


def canonical(base, href, cfg):
    try:
        p = urlsplit(urljoin(base, href.strip()))
        if p.scheme not in ("http", "https") or not p.hostname or p.username or p.port:
            return None
    except ValueError:
        return None
    query = parse_qs(p.query)
    if p.hostname == cfg["wiki"]:
        if p.path not in ("", "/", "/doku.php"):
            return None
        action = query.get("do", ["show"])[0]
        if action == "index" or "idx" in query:
            args = {"do": "index"}
            if "idx" in query:
                args["idx"] = query["idx"][0]
        elif action == "show" and "id" in query:
            args = {"id": query["id"][0].strip(":").replace(" ", "_").lower()}
        elif action == "show" and not query:
            return f"https://{p.hostname}/"
        else:
            return None
        return f"https://{p.hostname}/doku.php?{urlencode(args, safe=':')}"
    site = cfg["sites"].get(p.hostname, {})
    args = {k: v for k, v in query.items() if k in site.get("query", [])} if site else query
    path = p.path or "/"
    if site.get("trailing_slash") and re.fullmatch(site["trailing_slash"], path):
        path = path.rstrip("/") + "/"
    return f"https://{p.hostname}{path}" + (
        "?" + urlencode(sorted(args.items()), doseq=True) if args else "")


def allowed(url, cfg):
    p = urlsplit(url)
    rule = cfg["sites"].get(p.hostname)
    return p.hostname == cfg["wiki"] or bool(rule and re.fullmatch(rule["path"], p.path))


def extract(url, raw, cfg):
    soup = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    if soup.title and re.search("验证码|安全验证|captcha", soup.title.get_text(), re.I):
        raise ValueError("verification_required")
    host = urlsplit(url).hostname
    selector = ("#index__tree, .dw-content, .page, article, main"
                if host == cfg["wiki"] else cfg["sites"][host]["body"])
    body = soup.select_one(selector)
    if not body or soup.select_one(".pageId .missing, .notfound") or body.find("h1", string="词条已删除"):
        raise ValueError("missing_body")
    title = body.find("h1") or soup.title
    parts = cfg["sites"].get(host, {}).get("parts")
    if parts and body.select(parts):
        clean = soup.new_tag("div")
        for part in body.select(parts):
            heading = soup.new_tag("h2")
            heading.string = part.get("id", "")
            clean.extend([heading, part])
        body = clean
    for img in body.select("img[src]"):
        img.replace_with(f"[{img.get('alt', '图片')}] {urljoin(url, img['src'])}")
    for tag in body.select("nav, form, script, style, footer, .discussion, .comment, .recommend, .secedit"):
        tag.decompose()
    section = ""
    refs = []
    for item in body.select("h1,h2,h3,h4,h5,h6,a[href]"):
        label = item.get_text(" ", strip=True)
        if item.name != "a":
            section = label
        elif not item["href"].startswith("#"):
            href = item["href"]
            if re.fullmatch(r"https?://\S+", label) and allowed(label, cfg):
                href = label
            target = canonical(url, href, cfg)
            if target and target != url:
                refs.append(dict(section=section, label=label, url=target, href=item["href"]))
    text = body.get_text("\n", strip=True)
    if not text or ("do=index" in url and not refs):
        raise ValueError("empty_body")
    return dict(title=title.get_text(" ", strip=True) if title else host, refs=refs), text


class Network:
    def __init__(self, cfg):
        self.cfg = cfg
        self.rules = {}
        self.last = {}

    def request(self, url, delay):
        host = urlsplit(url).hostname
        time.sleep(max(0, self.last.get(host, 0) + delay - time.monotonic()))
        self.last[host] = time.monotonic()
        with requests.get(url, headers={"User-Agent": AGENT}, timeout=self.cfg["timeout"],
                          allow_redirects=False, stream=True) as response:
            if response.is_redirect:
                return response.headers["Location"]
            response.raise_for_status()
            data = bytearray()
            for piece in response.iter_content(65536):
                data.extend(piece)
                if len(data) > 8_000_000:
                    raise ValueError("oversize")
            return bytes(data)

    def __call__(self, url):
        host = urlsplit(url).hostname
        if host not in self.rules:
            self.rules[host] = None
            rule = RobotFileParser()
            try:
                raw = self.request(f"https://{host}/robots.txt", self.cfg["delay"])
                if isinstance(raw, str):
                    raise ValueError("robots_redirect")
                rule.parse(raw.decode("utf8", "replace").splitlines())
            except requests.HTTPError as err:
                if err.response.status_code != 404:
                    raise
                rule.allow_all = True
            self.rules[host] = rule
        rule = self.rules[host]
        if rule is None or not rule.can_fetch(AGENT, url):
            raise ValueError("robots_unavailable" if rule is None else "robots_denied")
        return self.request(url, max(self.cfg["delay"], rule.crawl_delay(AGENT) or 0))


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    tmp.replace(path)


def crawl(cfg, root, fetch):
    queue = deque((canonical("", s, cfg), 0) for s in cfg["seeds"])
    for _, _, _, href in cfg.get("references", []):
        queue.append((canonical("", href, cfg), 1))
    records = {}
    previous = root / "index.json"
    if previous.exists():
        # Rotate failed requests behind untouched URLs on small budgets.
        old = json.loads(previous.read_text("utf8"))
        retries = {r["url"] for r in old if r["status"] not in
                   ("saved", "redirect", "pending", "index_only", "depth_limit")}
    else:
        retries = set()
    deferred = deque()
    budget = cfg["budget"]
    while queue or deferred:
        if queue:
            url, depth = queue.popleft()
            if url in retries:
                deferred.append((url, depth))
                continue
        else:
            url, depth = deferred.popleft()
        if not url or (url in records and records[url]["depth"] <= depth):
            continue
        host = urlsplit(url).hostname
        key = sha256(url.encode()).hexdigest()[:16]
        folder = root / host / key
        raw = folder / "original.html"
        record = records[url] = dict(url=url, depth=depth, key=key)
        if not allowed(url, cfg):
            record["status"] = "index_only"
            continue
        if cfg["external_depth"] is not None and depth > cfg["external_depth"]:
            record["status"] = "depth_limit"
            continue
        try:
            imported = root / "inbox" / (key + ".html")
            if imported.exists():
                data = imported.read_bytes()
            elif raw.exists():
                data = raw.read_bytes()
            elif (folder / "redirect.json").exists():
                data = json.loads((folder / "redirect.json").read_text("utf8"))
            elif budget <= 0:
                record["status"] = "pending"
                continue
            else:
                budget -= 1
                try:
                    data = fetch(url)
                except ValueError as err:
                    if str(err) == "robots_unavailable":
                        budget += 1
                    raise
            if isinstance(data, str):
                target = canonical(url, data, cfg)
                if not target or target == url:
                    raise ValueError("invalid_redirect")
                save(folder / "redirect.json", data)
                record.update(status="redirect", refs=[dict(url=target, href=data)])
            else:
                meta, text = extract(url, data, cfg)
                folder.mkdir(parents=True, exist_ok=True)
                digest = sha256(data).hexdigest()
                if not raw.exists() or raw.read_bytes() != data:
                    if raw.exists():
                        raw.rename(folder / (sha256(raw.read_bytes()).hexdigest() + ".html"))
                    tmp = folder / "original.part"
                    tmp.write_bytes(data)
                    tmp.replace(raw)
                (folder / "body.txt").write_text(text + "\n", encoding="utf8")
                record.update(meta, status="saved", sha256=digest)
                save(folder / "source.json", record)
            for ref in record["refs"]:
                target = ref["url"]
                level = 0 if urlsplit(target).hostname == cfg["wiki"] else depth + 1
                if record["status"] == "redirect" and urlsplit(target).hostname == host:
                    level = depth
                queue.append((target, level))
        except requests.HTTPError as err:
            record["status"] = f"http_{err.response.status_code}"
        except requests.RequestException as err:
            record["status"] = type(err).__name__
        except ValueError as err:
            record["status"] = str(err)
    save(root / "index.json", list(records.values()))
    return records


if __name__ == "__main__":
    from collections import Counter
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=Path("sources.json"))
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    cfg = json.loads(args.config.read_text("utf8"))
    cfg["seeds"] += [line.split("\t")[0] for line in Path("seeds.tsv").read_text("utf8").splitlines()]
    if args.offline:
        cfg["budget"] = 0
    cfg["references"] = [line.split("\t") for line in Path("references.tsv").read_text("utf8").splitlines()]
    result = crawl(cfg, Path(".archive"), Network(cfg))
    print(Counter(row["status"] for row in result.values()))
