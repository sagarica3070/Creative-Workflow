"""Step 1 collector: fetch approved sources, save raw files, build a candidates CSV. No model typing.

Runs the "collect" jobs of each APPROVED source in state/<project>/source_plan.json through the
Firecrawl API (key from env FIRECRAWL_API_KEY or a .env file in the repo root, never committed).
For every job it saves:
  raw/<project>/sources/<S##>_<nn>.json   the API response exactly as received
  raw/<project>/sources/<S##>_<nn>.txt    the review/comment texts, used by verify_quotes.py
  raw/<project>/sources/index.csv         url,file rows (one per review/comment URL and page URL)
  raw/<project>/sources/collect_log.csv   time, source, job, status, records, credits
and appends one row per review/comment to raw/<project>/candidates_<date>.csv with the exact text,
rating, date, city/state, thread and an anonymous author. The research agent only tags these rows.

Job methods (in source_plan.json, "collect": [ ... ] on each source):
  {"method": "flipkart_reviews", "product_id": "<16 chars>", "sort": "NEGATIVE_FIRST", "pages": 3}
  {"method": "reddit_comments", "url": "https://www.reddit.com/r/.../comments/<id>/..."}
  {"method": "page", "url": "https://...", "parser": "nykaa" | "paragraphs"}
Competitor sources keep only reviews inside settings.collection.competitor_stars; own-product
sources (source_type starting "brand") keep every rating.

Commands:
  check                     is an API key set and does it work (1 credit)
  plan                      list the jobs for approved sources and the credit estimate (free)
  run [--test]              fetch everything (--test: first page of each job only)
  search "<query>"          web search saved to raw/<project>/source_checks/ (for Part A)
  probe <url>               one-page scrape saved to raw/<project>/source_checks/ (for Part A)
  landing [url]             product page (default project.json product_url) saved unchanged to
                            raw/<project>/brand/landing_page_<date>.txt (for Step 0)
  flipkart "<query>"        Flipkart product search (product_id, price, rating, review count)
  credits                   credits spent per step from raw/<project>/credit_log.csv
  Every command logs its credits; a command refuses to start once the step's cap in
  settings.collection.max_credits (part_a / part_b) is reached.
  ads [--test]              competitor Meta ads (Ad Library via Adyntel) for the brands in
                            project.json "competitor_ads"; --test = first page per brand.
                            Saved pages are reused, never paid twice. Writes
                            raw/<project>/ads_candidates.csv (one row per distinct ad text).
  try <S##>                 Part A test: first page of every job of a PLANNED source, saved to
                            raw/<project>/source_checks/, prints counts and 3 sample rows

Usage: python scripts/collect.py --project P plan
"""
import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from lib import ROOT, WorkflowError, category, load_config, load_json

API = "https://api.firecrawl.dev/v2"
CAND_COLS = ["row_id", "source_id", "quote_verbatim", "title", "rating", "platform", "source_type", "source_url",
             "date", "city", "state", "region_confidence", "thread_id", "author", "language",
             "ingredients", "intensity"]


# ---------- transport ----------
def api_key():
    key = os.environ.get("FIRECRAWL_API_KEY")
    env = ROOT / ".env"
    if not key and env.exists():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            if line.strip().startswith("FIRECRAWL_API_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        raise WorkflowError("no FIRECRAWL_API_KEY. Add it to .env in the repo root (see README 'Setup') "
                            "or run collection through the Firecrawl connector (SKILL.md, Collect step).")
    return key


CREDIT_LOG = None  # set in main: (path, step)


def spend(credits, what):
    if CREDIT_LOG and credits:
        path, step = CREDIT_LOG
        new = not path.exists()
        with path.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["time", "step", "what", "credits"])
            w.writerow([datetime.now().isoformat(timespec="seconds"), step, what, credits])


def credits_spent(path, step):
    if not path.exists():
        return 0
    return sum(float(r["credits"] or 0) for r in read_rows(path) if r["step"] == step)


def post(path, body, timeout=120):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {api_key()}", "Content-Type": "application/json",
        "x-request-id": str(uuid.uuid4())})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "replace")[:300]
            if e.code in (429, 500, 502, 503) and attempt < 5:
                # rate limit: wait as long as the API asks (free plans allow few requests a minute)
                m = re.search(r"after (\d+)s", msg)
                time.sleep(min(int(m.group(1)) + 2, 65) if m else 15 * (attempt + 1))
                continue
            raise WorkflowError(f"Firecrawl {e.code}: {msg}")
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < 2:
                time.sleep(5)
                continue
            raise WorkflowError(f"network error: {e.reason}")


def alexandria(provider, capability, options):
    res = post("/scrape", {"alexandria": {"provider": provider, "capability": capability, "options": options}})
    data = res.get("data", res)
    call = (data.get("alexandria") or [{}])[0]
    spend(data.get("creditsCost", 0), f"{provider} {capability}")
    if call.get("error"):
        raise WorkflowError(f"{provider} {capability}: {call['error']}")
    return call, data.get("creditsCost", 0)


def scrape_page(url):
    res = post("/scrape", {"url": url, "formats": ["markdown"], "onlyMainContent": True})
    data = res.get("data", res)
    cr = (data.get("metadata") or {}).get("creditsUsed", 1)
    spend(cr, f"page {url}")
    return data, cr


# ---------- parsing (pure functions, tested offline) ----------
def anon(platform, name):
    name = (name or "").strip()
    if not name or name.lower() in {"flipkart customer", "[deleted]", "anonymous"}:
        return ""
    return hashlib.sha256(f"{platform}:{name.lower()}".encode()).hexdigest()[:12]


def relative_date(text, observed):
    """'2 days ago', 'a month ago', 'Oct, 2023', '10/12/2025' -> date."""
    t = (text or "").strip().lower()
    m = re.match(r"(\d+|a|an)\s+(day|week|month|year)s?\s+ago", t)
    if m:
        n = 1 if m.group(1) in ("a", "an") else int(m.group(1))
        days = {"day": 1, "week": 7, "month": 30, "year": 365}[m.group(2)] * n
        return observed - timedelta(days=days)
    if t in ("today", "just now") or "hour" in t or "minute" in t:
        return observed
    m = re.match(r"([a-z]{3})[a-z]*,?\s+(\d{4})", t)
    if m:
        return datetime.strptime(f"1 {m.group(1)} {m.group(2)}", "%d %b %Y").date()
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", t)
    if m:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return None


def parse_flipkart(data):
    observed = datetime.fromtimestamp(data.get("observed_at_ms", time.time() * 1000) / 1000, timezone.utc).date()
    rows = []
    for r in data.get("reviews", []):
        loc = r.get("location") or {}
        d = relative_date(r.get("created"), observed)
        rows.append({"quote_verbatim": (r.get("text") or "").strip(), "title": r.get("title") or "",
                     "rating": r.get("rating"), "platform": "flipkart", "source_url": r.get("url"),
                     "date": d.isoformat() if d else "", "city": loc.get("city") or "",
                     "state": loc.get("state") or "", "thread_id": r.get("id"),
                     "author": anon("flipkart", r.get("author"))})
    return rows


def _walk_comments(items, post_id, out):
    for c in items or []:
        body = (c.get("body") or "").strip()
        if body and body not in ("[deleted]", "[removed]"):
            ts = c.get("created_utc")
            out.append({"quote_verbatim": body, "title": "", "rating": "", "platform": "reddit",
                        "source_url": c.get("url"), "thread_id": post_id,
                        "date": datetime.fromtimestamp(ts, timezone.utc).date().isoformat() if ts else "",
                        "city": "", "state": "", "author": anon("reddit", c.get("author"))})
        _walk_comments(((c.get("replies") or {}).get("items")), post_id, out)


def reddit_link(post_):
    """The post's own page; post_["url"] is the linked image or site for link posts."""
    if post_.get("permalink"):
        return "https://www.reddit.com" + post_["permalink"]
    return f"https://www.reddit.com/comments/{post_.get('id')}"


def parse_reddit(data):
    post_ = data.get("post") or {}
    rows = []
    text = (post_.get("selftext") or "").strip()
    if text:
        ts = post_.get("created_utc")
        rows.append({"quote_verbatim": text, "title": post_.get("title") or "", "rating": "", "platform": "reddit",
                     "source_url": reddit_link(post_), "thread_id": post_.get("id"),
                     "date": datetime.fromtimestamp(ts, timezone.utc).date().isoformat() if ts else "",
                     "city": "", "state": "", "author": anon("reddit", post_.get("author"))})
    _walk_comments(data.get("comments"), post_.get("id"), rows)
    return rows


NYKAA_BLOCK = re.compile(r"(?m)^(?P<name>.+?)_right icon_.*?\n\s*\n(?P<stars>\d) _star_\s*\n\s*\n"
                         r"(?P<date>\d{1,2}/\d{1,2}/\d{4})\s*\n\s*\n\"(?P<title>.*?)\"\s*\n\s*\n(?P<body>.+?)\n\s*\n")


def parse_nykaa(markdown, url):
    rows = []
    for n, m in enumerate(NYKAA_BLOCK.finditer(markdown), 1):
        d = relative_date(m.group("date"), date.today())
        body = m.group("body").strip()
        if body.startswith("!["):
            body = ""
        rows.append({"quote_verbatim": body or m.group("title").strip(), "title": m.group("title").strip(),
                     "rating": int(m.group("stars")), "platform": "nykaa", "source_url": f"{url}#review-{n}",
                     "date": d.isoformat() if d else "", "city": "", "state": "",
                     "thread_id": f"{url}#review-{n}", "author": anon("nykaa", m.group("name"))})
    return rows


def parse_paragraphs(markdown, url, platform):
    rows = []
    for n, p in enumerate((p.strip() for p in re.split(r"\n\s*\n", markdown)), 1):
        if len(p) >= 25 and not p.startswith(("![", "#", "[", "|", "*", "-")):
            rows.append({"quote_verbatim": p, "title": "", "rating": "", "platform": platform,
                         "source_url": f"{url}#p{n}", "date": "", "city": "", "state": "",
                         "thread_id": f"{url}#p{n}", "author": ""})
    return rows


def keep(row, own, stars):
    if not row["quote_verbatim"]:
        return False
    if own or row["rating"] in ("", None):
        return True
    return stars[0] <= int(row["rating"]) <= stars[1]


# ---------- jobs ----------
def useful(rows, cfg):
    """Rows worth tagging: long enough to say something, and under the insight age limit."""
    c = cfg["collection"]
    limit = date.today().toordinal() - int(cfg["data_age_months"]["insights"] * 30.44)
    def recent(r):
        try:
            return date.fromisoformat(r["date"]).toordinal() >= limit
        except (TypeError, ValueError):
            return False
    return [r for r in rows if len((r.get("quote_verbatim") or "").strip()) >= c.get("min_useful_chars", 40) and recent(r)]


ADS_COLS = ["row_id", "brand", "ad_archive_id", "ad_url", "platforms", "display_format", "first_seen",
            "last_seen", "days_live", "is_active", "copies", "category_related", "ad_text", "title", "cta", "link_url"]


def ad_text(ad):
    sn = ad.get("snapshot") or {}
    body = (sn.get("body") or {}).get("text") or ""
    if not body or "{{" in body:
        body = "\n".join(c.get("body") or "" for c in sn.get("cards") or [] if c.get("body") and "{{" not in c["body"])
    return body.strip()


def _day(epoch):
    return datetime.fromtimestamp(int(epoch), timezone.utc).date() if epoch else None


def parse_meta_ads(data, brand, pattern, today=None):
    """One row per ad. last_seen = today for active ads, else the Ad Library end date."""
    today = today or date.today()
    ads = [a for x in data.get("results") or [] for a in (x if isinstance(x, list) else [x])]
    rows = []
    for a in ads:
        sn = a.get("snapshot") or {}
        first = _day(a.get("start_date"))
        if not first:
            continue
        last = today if a.get("is_active") else (_day(a.get("end_date")) or first)
        text = ad_text(a)
        title = sn.get("title") or ""
        rows.append({"brand": brand, "page_name": a.get("page_name") or "", "ad_archive_id": str(a.get("ad_archive_id")),
                     "ad_url": a.get("url") or f"https://www.facebook.com/ads/library/?id={a.get('ad_archive_id')}",
                     "platforms": "|".join(a.get("publisher_platform") or []), "display_format": sn.get("display_format") or "",
                     "first_seen": first.isoformat(), "last_seen": last.isoformat(), "days_live": (last - first).days,
                     "is_active": bool(a.get("is_active")), "category_related": bool(re.search(pattern, f"{text} {title}", re.I)),
                     "ad_text": text, "title": title, "cta": sn.get("cta_text") or "", "link_url": sn.get("link_url") or ""})
    return rows


def dedupe_ads(rows):
    """Same brand + same text = one ad; keep the longest-running copy and count copies."""
    best = {}
    for r in rows:
        k = (r["brand"], re.sub(r"\s+", " ", r["ad_text"]).strip().lower() or r["ad_archive_id"])
        if k not in best:
            best[k] = {**r, "copies": 1}
        else:
            keep_r = r if r["days_live"] > best[k]["days_live"] else best[k]
            best[k] = {**keep_r, "copies": best[k]["copies"] + 1}
    return sorted(best.values(), key=lambda r: (r["brand"], -r["days_live"]))


def collect_ads(cfg, test):
    brands = cfg.get("competitor_ads") or []
    if not brands:
        raise WorkflowError('projects/<project>/project.json has no "competitor_ads" list '
                            '([{"brand": "...", "domain": "brand.com"} or "facebook_url"])')
    c = cfg["collection"]
    out = cfg["_raw_dir"] / "ads"
    out.mkdir(parents=True, exist_ok=True)
    pattern = category(cfg)["ads_keep_pattern"]
    all_rows, failed, yields = [], [], []
    for b in brands:
        fetched = kept_n = 0
        slug = re.sub(r"[^a-z0-9]+", "_", b["brand"].lower()).strip("_")
        opts = {"country_code": cfg.get("ads_country", "IN")}
        if b.get("keyword"):  # category search: every brand's ads matching the keyword
            cap = "meta-ads/library/search"
            opts["keyword"] = b["keyword"]
        else:
            cap = "meta-ads/library/advertiser"
            opts.update({"company_domain": b["domain"]} if b.get("domain") else {"facebook_url": b["facebook_url"]})
        token = None
        for p in range(1, (1 if test else b.get("pages", c.get("ads_pages_per_brand", 2))) + 1):
            f = out / f"{slug}_p{p}.json"
            if f.exists():
                data = (load_json(f).get("data") or {})
            else:
                if p > 1 and not token:
                    break
                try:
                    call, cr = alexandria("adyntel", cap, {**opts, **({"continuation_token": token} if token else {})})
                except WorkflowError as e:
                    failed.append(f"{b['brand']} page {p}: {e}")
                    break
                data = call.get("data") or {}
                if not cr and data.get("results"):
                    spend(c["credits"].get("meta_ads_page", 9), "adyntel meta-ads page (estimated: provider reports 0)")
                f.write_text(json.dumps(call, ensure_ascii=False, indent=1), encoding="utf-8")
            rows = parse_meta_ads(data, b["brand"], pattern)
            fetched += len(rows)
            kept_n += sum(r["category_related"] for r in rows)
            if b.get("keyword"):  # keep only ads about the category, named by their own page
                rows = [{**r, "brand": r["page_name"] or b["brand"]} for r in rows if r["category_related"]]
            all_rows += rows
            token = data.get("continuation_token")
            if not token or data.get("is_result_complete"):
                break
        yields.append((b["brand"], fetched, kept_n))
    rows = dedupe_ads(all_rows)
    path = cfg["_raw_dir"] / "ads_candidates.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, ADS_COLS, extrasaction="ignore")
        w.writeheader()
        for i, r in enumerate(rows, 1):
            w.writerow({**r, "row_id": f"A{i:04d}"})
    return rows, path, failed, yields


def estimate(job, cfg):
    c = cfg["collection"]["credits"]
    pages = job.get("pages", 1)
    return {"flipkart_reviews": c["flipkart_page"] * pages, "reddit_comments": c["reddit_thread"],
            "page": c["page_scrape"] * pages}[job["method"]]


def run_job(job, test):
    """Returns list of (raw_response, url, rows, credits) per page."""
    out = []
    if job["method"] == "flipkart_reviews":
        for page in range(1, (1 if test else job.get("pages", 1)) + 1):
            call, cr = alexandria("flipkart-com", "products/reviews",
                                  {"product_id": job["product_id"], "sort": job.get("sort", "NEGATIVE_FIRST"), "page": page})
            data = call.get("data") or {}
            out.append((call, data.get("url") or job["product_id"], parse_flipkart(data), cr))
            if not data.get("has_more"):
                break
    elif job["method"] == "reddit_comments":
        call, cr = alexandria("scrapecreators", "reddit/post-comments", {"url": job["url"]})
        out.append((call, job["url"], parse_reddit(call.get("data") or {}), cr))
    elif job["method"] == "page":
        urls = [job["url"].replace("{page}", str(p)) for p in range(1, (1 if test else job.get("pages", 1)) + 1)]
        for u in urls:
            data, cr = scrape_page(u)
            md = data.get("markdown", "")
            rows = parse_nykaa(md, u) if job.get("parser") == "nykaa" else parse_paragraphs(md, u, job.get("platform", "web"))
            out.append((data, u, rows, cr))
    else:
        raise WorkflowError(f"unknown method {job['method']!r}")
    return out


def approved_sources(cfg):
    approvals_path = cfg["_state_dir"] / "approvals.json"
    recs = [r for r in (load_json(approvals_path) if approvals_path.exists() else []) if r.get("checkpoint") == "sources"]
    ids = recs[-1].get("approved_ids", []) if recs and recs[-1].get("result", "approved") == "approved" else []
    if not ids:
        raise WorkflowError("no approved sources yet: approve the 'sources' checkpoint first")
    plan = load_json(cfg["_state_dir"] / "source_plan.json")
    chosen = [s for s in plan if s["source_id"] in ids]
    missing = [s["source_id"] for s in chosen if not s.get("collect")]
    if missing:
        raise WorkflowError(f"approved sources without collect jobs: {missing} (rerun Part A)")
    return chosen


def save(cfg, source, n, raw, url, rows, credits, own, status="ok"):
    src_dir = cfg["_raw_dir"] / "sources"
    src_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{source['source_id']}_{n:02d}"
    (src_dir / f"{stem}.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    (src_dir / f"{stem}.txt").write_text("\n\n".join(f"{r['title']}\n{r['quote_verbatim']}".strip() for r in rows),
                                         encoding="utf-8")
    index = src_dir / "index.csv"
    new = not index.exists()
    with index.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["url", "file"])
        for u in {url, *(r["source_url"] for r in rows)}:
            w.writerow([u, f"{stem}.txt"])
    stars = cfg["collection"]["competitor_stars"]
    kept = [r for r in rows if keep(r, own, stars)]
    log = src_dir / "collect_log.csv"
    new = not log.exists()
    with log.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time", "source_id", "file", "url", "status", "records", "kept", "credits"])
        w.writerow([datetime.now().isoformat(timespec="seconds"), source["source_id"], stem, url, status,
                    len(rows), len(kept), credits])
    return kept


def read_rows(path):
    with Path(path).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_candidates(cfg, rows):
    path = cfg["_raw_dir"] / f"candidates_{date.today().isoformat()}.csv"
    new = not path.exists()
    start = 0 if new else len(read_rows(path))
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, CAND_COLS, extrasaction="ignore")
        if new:
            w.writeheader()
        for i, r in enumerate(rows, start + 1):
            w.writerow({**r, "row_id": f"R{i:04d}", "language": "en", "ingredients": "", "intensity": "",
                        "region_confidence": "confirmed" if (r.get("city") or r.get("state")) else "unknown"})
    return path


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["check", "plan", "run", "search", "probe", "landing", "try", "flipkart", "credits", "ads"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--only", help="run only these sources or jobs, e.g. S09,S10 (a top-up) or S05:2 (redo a failed job)")
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        global CREDIT_LOG
        log = cfg["_raw_dir"] / "credit_log.csv"
        step = {"run": "part_b", "ads": "ads"}.get(a.command, "part_a")
        CREDIT_LOG = (log, step)
        caps = cfg["collection"].get("max_credits", {})
        if a.command == "credits":
            for st in ("part_a", "part_b", "ads"):
                print(f"{st}: {credits_spent(log, st):g} spent of cap {caps.get(st, 'none')}")
            return 0
        if a.command not in ("plan",) and caps.get(step) is not None and credits_spent(log, step) >= caps[step]:
            raise WorkflowError(f"{step} credit cap reached ({credits_spent(log, step):g} of {caps[step]}). "
                                "Stop and report; the reviewer decides whether to raise settings.collection.max_credits.")
        if a.command == "ads":
            min_days = cfg["competitor_winner_min_days"]
            rows, path, failed, yields = collect_ads(cfg, a.test)
            by = {}
            for r in rows:
                by.setdefault(r["brand"], []).append(r)
            cat = category(cfg)["name"]
            print(f"| Brand | Distinct ads | Ads about {cat} | Of those, live 60+ days | Oldest |\n|---|---|---|---|---|")
            for b in sorted(by, key=lambda k: -len(by[k])):
                rs = by.get(b, [])
                bl = [r for r in rs if r["category_related"]]
                print(f"| {b} | {len(rs)} | {len(bl)} | {sum(r['days_live'] >= min_days for r in bl)} | "
                      f"{min((r['first_seen'] for r in bl), default='-')} |")
            for name, fetched, kept_n in yields:
                share = kept_n / fetched if fetched else 0
                low = share < cfg["collection"].get("ads_min_relevant_share", 0.3)
                print(f"{name}: {fetched} ads fetched, {kept_n} about the category ({share:.0%})"
                      f"{(' LOW YIELD: make the phrase more specific or drop it' if name.startswith('search:') else ' LOW YIELD: skip more pages for this brand') if low else ''}")
            print(f"candidates: {path.relative_to(ROOT)} ({len(rows)} rows)")
            for f in failed:
                print(f"FAILED: {f}")
            return 1 if failed and not rows else 0
        if a.command == "check":
            api_key()
            res = post("/search", {"query": (cfg.get("category") or {}).get("name") or "product reviews", "limit": 1})
            print("OK: Firecrawl API key works" if res.get("success", True) else f"FAIL: {res}")
            return 0
        if a.command in ("search", "probe"):
            if not a.arg:
                raise WorkflowError(f"{a.command} needs a query or URL")
            out = cfg["_raw_dir"] / "source_checks"
            out.mkdir(parents=True, exist_ok=True)
            if a.command == "search":
                res = post("/search", {"query": a.arg, "limit": 8})
                spend(res.get("creditsUsed", 2), f"search {a.arg}")
            else:
                res = scrape_page(a.arg)[0]
            name = f"{a.command}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            (out / name).write_text(json.dumps({"input": a.arg, "result": res}, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"saved source_checks/{name}")
            return 0
        if a.command == "landing":
            url = a.arg or cfg.get("product_url")
            if not url:
                raise WorkflowError("landing needs a URL or product_url in project.json")
            data, cr = scrape_page(url)
            text = data.get("markdown") or ""
            if not text.strip():
                raise WorkflowError(f"landing: the page returned no text ({url})")
            out = cfg["_raw_dir"] / "brand"
            out.mkdir(parents=True, exist_ok=True)
            name = f"landing_page_{datetime.now().strftime('%Y-%m-%d')}.txt"
            (out / name).write_text(text, encoding="utf-8")
            print(f"saved brand/{name} ({len(text)} characters, {cr} credits)")
            return 0
        if a.command == "flipkart":
            call, cr = alexandria("flipkart-com", "products/search", {"query": a.arg or ""})
            out = cfg["_raw_dir"] / "source_checks"
            out.mkdir(parents=True, exist_ok=True)
            name = f"flipkart_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            (out / name).write_text(json.dumps({"input": a.arg, "result": call}, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"saved source_checks/{name} ({cr} credits)")
            for prod in (call.get("data") or {}).get("products", [])[:15]:
                rt = prod.get("rating") or {}
                print(f"  {prod.get('product_id')} | {prod.get('brand')} | {prod.get('title', '')[:60]} | "
                      f"{prod.get('subtitle', '')} | Rs {(prod.get('price') or {}).get('amount')} | "
                      f"{rt.get('average')} stars, {rt.get('count')} ratings, {rt.get('review_count')} reviews")
            return 0
        if a.command == "try":
            plan = {s["source_id"]: s for s in load_json(cfg["_state_dir"] / "source_plan.json")}
            s = plan.get(a.arg or "")
            if not s or not s.get("collect"):
                raise WorkflowError(f"{a.arg}: not in source_plan.json or has no collect jobs")
            own = s["source_type"].lower().startswith("brand")
            out = cfg["_raw_dir"] / "source_checks"
            out.mkdir(parents=True, exist_ok=True)
            for n, job in enumerate(s["collect"], 1):
                try:
                    for raw, url, rows, cr in run_job(job, test=True):
                        kept = [r for r in rows if keep(r, own, cfg["collection"]["competitor_stars"])]
                        (out / f"try_{s['source_id']}_{n:02d}.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
                        dated = sum(1 for r in kept if r["date"])
                        placed = sum(1 for r in kept if r["city"] or r["state"])
                        u = len(useful(kept, cfg))
                        low = u < cfg["collection"].get("min_useful_rows_per_test", 3)
                        print(f"{s['source_id']} job {n} OK: {len(rows)} rows, {len(kept)} kept, {dated} dated, "
                              f"{placed} with city/state, USEFUL {u} (recent, {cfg['collection'].get('min_useful_chars', 40)}+ chars)"
                              f"{' LOW YIELD: drop this job or keep it to 1 page' if low else ''}, {cr} credits")
                        for r in kept[:3]:
                            print(f"   {r['rating'] or '-'}* {r['date'] or 'no date'} {r['city'] or ''} | {r['quote_verbatim'][:80]}")
                except WorkflowError as e:
                    print(f"{s['source_id']} job {n} FAILED: {e}")
            return 0
        sources = approved_sources(cfg)
        if a.command == "plan":
            total = 0
            for s in sources:
                for j in s["collect"]:
                    c = estimate(j, cfg)
                    total += c
                    print(f"{s['source_id']} {j['method']:<17} {j.get('product_id') or j.get('url')}  ~{c} credits")
            print(f"estimated total: ~{total} credits (test run: first page of each job)")
            return 0
        all_rows, spent, failed = [], 0, []
        for s in sources:
            own = s["source_type"].lower().startswith("brand")
            for n, job in enumerate(s["collect"], 1):
                if a.only and not {s["source_id"], f"{s['source_id']}:{n}"} & set(a.only.split(",")):
                    continue
                try:
                    for p, (raw, url, rows, cr) in enumerate(run_job(job, a.test), 1):
                        kept = save(cfg, s, n * 100 + p, raw, url, rows, cr, own)
                        all_rows += [{**r, "source_id": s["source_id"], "source_type": s["source_type"]} for r in kept]
                        spent += cr or 0
                except WorkflowError as e:
                    failed.append(f"{s['source_id']} job {n}: {e}")
        path = write_candidates(cfg, all_rows) if all_rows else None
        print(f"{'test ' if a.test else ''}collected {len(all_rows)} candidate rows, ~{spent} credits")
        if path:
            print(f"candidates: {path.relative_to(ROOT)}")
        for f in failed:
            print(f"FAILED: {f}")
        return 1 if failed and not all_rows else 0
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
