"""해외축구 이적시장 페이지 (추가 설치 없음, Python 3.9 이상)

  python transfer_site.py --build site   인터넷에 올릴 페이지를 site 폴더에 만들기 (GitHub가 자동 실행)
  python transfer_site.py                이 기기에서만 보기
  python transfer_site.py --phone        같은 와이파이의 다른 기기에서도 보기

기사 제목과 링크만 모읍니다.
뉴스 소스는 FEEDS, 구단은 CLUBS, 분류 단어는 STAGES에서 고칠 수 있습니다.
"""
import html
import ipaddress
import json
import re
import sys
import threading
import time
import webbrowser
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

PORT = 8770
REFRESH_MINUTES = 15
KEEP_DAYS = 40
DATA_FILE = Path(__file__).resolve().parent / "transfer_news.json"
BACKGROUND = Path(__file__).resolve().parent / "bg.jpg"  # 배경 사진. 없으면 단색 배경


def google_ko(q):
    return f"https://news.google.com/rss/search?q={quote(q)}&hl=ko&gl=KR&ceid=KR:ko"


def google_en(q):
    return f"https://news.google.com/rss/search?q={quote(q)}&hl=en-GB&gl=GB&ceid=GB:en"


FEEDS = [
    ("구글뉴스 이적설", google_ko("해외축구 이적설 when:3d")),
    ("구글뉴스 오피셜", google_ko("해외축구 오피셜 영입 when:3d")),
    ("구글뉴스 프리미어리그", google_ko("프리미어리그 이적 when:3d")),
    ("구글뉴스 라리가", google_ko("라리가 이적 when:3d")),
    ("구글뉴스 세리에A", google_ko("세리에A 이적 when:3d")),
    ("구글뉴스 분데스리가", google_ko("분데스리가 이적 when:3d")),
    ("Google News 프리미어리그", google_en("Premier League transfer news when:2d")),
    ("Google News 라리가", google_en("La Liga transfer news when:2d")),
    ("Google News 세리에A", google_en("Serie A transfer news when:2d")),
    ("Google News 분데스리가", google_en("Bundesliga transfer news when:2d")),
    ("구글뉴스 로마노", google_ko("로마노 이적 축구 when:3d")),
    ("Google News Romano", google_en("intitle:Romano football transfer when:2d")),
    ("Google News Ornstein", google_en("intitle:Ornstein football transfer when:3d")),
    ("Google News 독일·이탈리아 기자", google_en('(intitle:Plettenberg OR intitle:"Di Marzio" OR intitle:Moretto) transfer when:3d')),
    ("The Athletic", "https://www.nytimes.com/athletic/rss/football/"),
    ("Sky Sports", "https://www.skysports.com/rss/11095"),
    ("David Ornstein (Bluesky)", "bsky:david-ornstein.bsky.social"),
    ("The Guardian", "https://www.theguardian.com/football/transfer-window/rss"),
    ("BBC Sport", "https://feeds.bbci.co.uk/sport/football/rss.xml"),
]

# 공신력 있는 매체. 이름이 비슷한 다른 매체(The Times of India 등)는 제외
TRUSTED_RE = re.compile(
    r"The Athletic.*|The New York Times|BBC.*|Sky Sports?|Sky Sport Deutschland|The Guardian|The Telegraph|The Times|thetimes\.com"
    r"|Reuters|AP News|Associated Press|ESPN.*|kicker.*|Gianluca ?Di ?Marzio.*|L'[EÉ]quipe|David Ornstein \(Bluesky\)", re.I)
# 기자: 제목에 이름이 나오면 '인용', 본인 계정의 글이면 '직접'
REPORTERS = {
    "로마노": "로마노|Romano", "온스테인": "온스[테타]인|온스틴|Ornstein",
    "디 마르지오": "디 ?마르[지치]오|Di ?Marzio", "플레텐베르크": "플레텐[베버]르[크그]|Plettenberg",
    "모레토": "모레토|Moretto",
}
REPORTER_RE = {name: re.compile(p, re.I) for name, p in REPORTERS.items()}

# 마감 시각은 UTC. 2027년 겨울 이적시장 보도 기준이며 변경될 수 있음
DEADLINES = [
    ("프리미어리그", "2027-02-01T23:00:00Z"),
    ("라리가", "2027-02-02T22:59:00Z"),
    ("세리에A", "2027-02-01T19:00:00Z"),
    ("분데스리가", "2027-02-01T19:00:00Z"),
]

# 2026-27시즌 참가 구단. 표시 이름: (한글 표현, 영어 표현) - 정규식
CLUBS = {
    "프리미어리그": {
        "맨유": ("맨유|맨체스터 ?유나이티드", "Man(chester)? (Utd|United)"),
        "맨시티": ("맨시티|맨체스터 ?시티", "Man(chester)? City"),
        "리버풀": ("리버풀", "Liverpool"), "아스널": ("아스[널날]", "Arsenal"),
        "첼시": ("첼시", "Chelsea"), "토트넘": ("토트넘", "Tottenham|Spurs"),
        "뉴캐슬": ("뉴캐슬", "Newcastle"), "애스턴 빌라": ("(애스턴|아스톤) ?빌라|빌라", "(Aston )?Villa"),
        "브라이턴": ("브라이[턴튼]", "Brighton"), "에버턴": ("에버[턴튼]", "Everton"),
        "풀럼": ("풀[럼햄]", "Fulham"), "본머스": ("본머스", "Bournemouth"),
        "브렌트퍼드": ("브렌트[퍼포]드", "Brentford"),
        "크리스탈 팰리스": ("(크리스[탈털] ?)?팰리스", "Crystal Palace|Palace"),
        "노팅엄": ("노팅[엄험]", "Nottingham Forest|Nott'm Forest"),
        "리즈": ("리즈(?! ?시절)", "Leeds"), "선덜랜드": ("선덜랜드", "Sunderland"),
        "코번트리": ("코[번벤]트리", "Coventry"), "입스위치": ("입스위치", "Ipswich"),
        "헐 시티": ("헐 ?시티", "Hull( City)?"),
    },
    "라리가": {
        "레알 마드리드": ("레알(?! ?(소시|베티|오비|바야))", "Real Madrid"),
        "바르셀로나": ("바르셀로나|바르사", "Barcelona|Barca|Barça"),
        "아틀레티코": ("아틀레티코|AT ?마드리드", "Atl[eé]tico( Madrid)?"),
        "아틀레틱 빌바오": ("(아틀레틱 ?)?빌바오", "Athletic (Club|Bilbao)"), "비야레알": ("비야레알", "Villarreal"),
        "레알 소시에다드": ("(레알 ?)?소시에다드", "Real Sociedad"), "레알 베티스": ("(레알 ?)?베티스", "(Real )?Betis"),
        "세비야": ("세비야", "Sevilla"), "발렌시아": ("발렌시아", "Valencia"),
        "셀타 비고": ("셀타", "Celta( Vigo)?"), "에스파뇰": ("에스파뇰", "Espanyol"),
        "헤타페": ("헤타페", "Getafe"), "오사수나": ("오사수나", "Osasuna"),
        "라요 바예카노": ("라요", "Rayo( Vallecano)?"), "알라베스": ("알라베스", "Alav[eé]s"),
        "레반테": ("레반테", "Levante"), "엘체": ("엘체", "Elche"),
        "라싱 산탄데르": ("라싱", "Racing (de )?Santander"),
        "데포르티보": ("데포르티보|라 ?코루냐", "Deportivo (de )?La Coru[nñ]a|RC Deportivo"),
        "말라가": ("말라가", "M[aá]laga"),
    },
    "세리에A": {
        "유벤투스": ("유벤투스|유베", "Juventus|Juve"),
        "인터 밀란": ("인터 ?밀란|인테르", "Inter Milan|Inter(?! (Miami|Milan))|Internazionale"),
        "AC 밀란": ("AC ?밀란", "AC Milan|(?<!Inter )(?<!AC )Milan"), "나폴리": ("나폴리", "Napoli"),
        "로마": ("(AS ?)?로마(?!노)", "Roma"), "라치오": ("라치오", "Lazio"),
        "아탈란타": ("아탈란타", "Atalanta"), "피오렌티나": ("피오렌티나", "Fiorentina"),
        "코모": ("코모", "Como"), "볼로냐": ("볼로냐", "Bologna"), "토리노": ("토리노", "Torino"),
        "제노아": ("제노아", "Genoa"), "우디네세": ("우디네세", "Udinese"), "칼리아리": ("칼리아리", "Cagliari"),
        "사수올로": ("사수올로", "Sassuolo"), "파르마": ("파르마", "Parma"), "레체": ("레체", "Lecce"),
        "베네치아": ("베네치아", "Venezia"), "프로시노네": ("프로시노네", "Frosinone"), "몬차": ("몬차", "Monza"),
    },
    "분데스리가": {
        "바이에른 뮌헨": ("뮌헨|바이에른", "Bayern"), "도르트문트": ("도르트문트", "Dortmund"),
        "레버쿠젠": ("레버쿠젠", "Leverkusen"), "라이프치히": ("라이프치히", "Leipzig"),
        "프랑크푸르트": ("프랑크푸르트", "Frankfurt"), "슈투트가르트": ("슈투트가르트", "Stuttgart"),
        "묀헨글라트바흐": ("묀헨글라[트드]바흐", "(M[oö]nchen)?gladbach|Gladbach"),
        "마인츠": ("마인츠", "Mainz"), "프라이부르크": ("프라이부르크", "Freiburg"),
        "호펜하임": ("호펜하임", "Hoffenheim"), "브레멘": ("(베르더 ?)?브레멘", "(Werder )?Bremen"),
        "우니온 베를린": ("우니온 ?베를린", "Union Berlin"), "아우크스부르크": ("아우크스부르크", "Augsburg"),
        "쾰른": ("쾰른", "Cologne|K[oö]ln"), "함부르크": ("함부르크", "Hamburg(er SV)?|HSV"),
        "샬케": ("샬케", "Schalke"), "엘버스베르크": ("엘(버|페어)스베르크", "Elversberg"),
        "파더보른": ("파더보른", "Paderborn"),
    },
}
# 구단 이름은 표시하지만, 이 구단들만 나오는 기사는 목록에서 숨긴다
OTHER_CLUBS = {
    "PSG": ("PSG|파리 ?생제르[맹망]", "PSG|Paris Saint-Germain"), "마르세유": ("마르세유", "Marseille"),
    "모나코": ("모나코", "Monaco"), "리옹": ("리옹", "Lyon"), "릴": (r"릴(?=[\s,·…]|로 |의 |$)", "Lille"),
    "니스": ("니스", "OGC Nice"), "웨스트햄": ("웨스트햄", "West Ham"), "번리": ("번리", "Burnley"),
    "울버햄튼": ("울버햄[튼프]|울브스", "Wolves|Wolverhampton"), "볼프스부르크": ("볼프스부르크", "Wolfsburg"),
    "지로나": ("지로나", "Girona"), "마요르카": ("마요르카", "Mallorca"),
    "셀틱": ("셀틱", "Celtic"), "레인저스": ("레인저스", "Rangers"), "아약스": ("아약스", "Ajax"),
    "벤피카": ("벤피카", "Benfica"), "인터 마이애미": ("인터 ?마이애미", "Inter Miami"),
}
# 한글은 다른 단어 속에 섞인 경우(시'리즈', 테'니스')를 제외
CLUB_RE = [(league, name, re.compile(rf"(?<![가-힣])(?:{ko})|(?<!\w)(?:{en})(?!\w)"))
           for league, clubs in [*CLUBS.items(), ("", OTHER_CLUBS)] for name, (ko, en) in clubs.items()]

# 제목에 든 단어로 판정. 위에서부터 먼저 맞는 단계로 분류
STAGES = [(key, re.compile(words, re.I)) for key, words in [
    ("off", r"무산|결렬|사실 ?무근|거절|거부|이적 ?불가|잔류|재계약|collapse|reject|turn(s|ed) down|not for sale|rules? out|new (contract|deal) at"),
    ("close", r"임박|합의|메디컬|메디칼|히어 ?위 ?고|HERE WE GO|초읽기|눈앞|근접|막바지|close to|closing in|set to (sign|join)"
              r"|agree(s|d|ment)?\b|medical|on the verge|imminent|finali[sz]ing"),
    ("official", r"오피셜|공식 ?발표|공식 ?영입|영입 ?(완료|확정|발표)|이적 ?(완료|확정)|입단|\bofficial\b|complet\w+ (the )?(signing|move|transfer|deal)"
                 r"|\bsigns? (for|from)\b|confirm\w* (the )?(signing|transfer|arrival)|\bunveil"),
]]
TRANSFER_RE = re.compile(
    r"이적|영입|임대|입단|오피셜|방출|결별|러브콜|바이아웃|재계약|히어 ?위 ?고"
    r"|transfer|\bsign(s|ed|ing|ings)?\b|\bloan|\bbid\b|\bmove (for|to)\b|\bjoins?\b|here we go|\bdeal (for|to)\b|\btalks\b|release clause|\btarget(s|ing)?\b", re.I)
EXCLUDE_RE = re.compile(
    r"K리그|야구|배구|농구|KBO|MLB|메이저리그(?! ?사커)|NBA|NFL|NHL|\bcollege\b|transfer portal|\brugby\b|\bcricket\b", re.I)


def classify(title):
    for key, pattern in STAGES:
        if pattern.search(title):
            if key == "official" and title.rstrip().endswith("?"):
                return "rumour"
            return key
    return "rumour"


def find_clubs(title):
    return [[league, name] for league, name, pattern in CLUB_RE if pattern.search(title)]


def parse_feed(data, feed_name):
    if b"<!ENTITY" in data:
        raise ValueError("허용되지 않는 형식")
    items = []
    for node in ET.fromstring(data).iter("item"):
        title = html.unescape((node.findtext("title") or "").strip())
        link = (node.findtext("link") or "").strip()
        source = (node.findtext("source") or "").strip() or feed_name
        if title.endswith(" - " + source):
            title = title[: -len(source) - 3].strip()
        if not title or not link.startswith(("https://", "http://")):
            continue
        if not TRANSFER_RE.search(title) or EXCLUDE_RE.search(title):
            continue
        try:
            when = min(parsedate_to_datetime(node.findtext("pubDate")).timestamp(), time.time())
        except (TypeError, ValueError):
            when = time.time()
        items.append({"title": title, "link": link, "source": source, "time": int(when)})
    return items


COMMON = set("""이적 이적설 이적료 이적시장 영입 임대 오피셜 공식 발표 공식발표 합의 임박 메디컬 계약 재계약 방출 결별 입단 완료 확정 무산
관심 추진 제안 협상 가능성 전망 단독 속보 축구 해외축구 리그 프리미어리그 라리가 분데스리가 세리에a epl 겨울 여름 시즌 공격수 수비수 미드필더 골키퍼 윙어
감독 선수 에이스 스타 국가대표 한국 유럽 잉글랜드 스페인 독일 이탈리아 로마노 here we go 유로 파운드 만에 떠나 떠난다 위해 대신
the and for from with has have are was will after over his their new to of in on at as is it be by an but not who what
transfer transfers news january summer window sign signs signing signed deal move club clubs player football premier league liga serie bundesliga
loan bid target talks interest report reports latest live rumours gossip star striker winger defender midfielder forward goalkeeper
united city real manager boss close set agree agreed agreement medical official confirm confirmed man""".split())
PARTICLE_RE = re.compile(r"(?<=[가-힣]{2})(으로|에서|에게|까지|부터|은|는|이|가|을|를|의|와|과|로|도|에)$")


def parse_bluesky(data, feed_name, handle):
    items = []
    for entry in json.loads(data).get("feed", []):
        post = entry.get("post", {})
        if "reason" in entry or post.get("author", {}).get("handle") != handle:
            continue  # 다른 사람 글의 재게시는 제외
        text = " ".join(post.get("record", {}).get("text", "").split())
        if not TRANSFER_RE.search(text) or EXCLUDE_RE.search(text):
            continue
        try:
            when = datetime.fromisoformat(post["record"]["createdAt"].replace("Z", "+00:00")).timestamp()
        except (KeyError, ValueError):
            continue
        items.append({
            "title": text if len(text) <= 140 else text[:139].rstrip() + "…",
            "link": f"https://bsky.app/profile/{handle}/post/{post['uri'].rsplit('/', 1)[-1]}",
            "source": feed_name, "time": int(min(when, time.time()))})
    return items


def words(title):
    return {PARTICLE_RE.sub("", w) for w in re.findall(r"[^\W_]{2,}", title.lower())}


def group(items):
    """같은 소식으로 보이는 3일 안의 기사를 한 건으로 묶는다. 최신 기사가 대표."""
    groups = []
    for item in sorted(items, key=lambda i: -i["time"]):
        clubs = find_clubs(item["title"])
        if clubs and not any(league for league, _ in clubs):
            continue  # 4개 리그와 무관한 기사
        w, stage = words(item["title"]), classify(item["title"])
        # 선수 이름처럼 소식을 구별해 주는 단어만 남김
        no_club = item["title"]
        for _, _, pattern in CLUB_RE:
            no_club = pattern.sub(" ", no_club)
        keys = {k for k in words(no_club) - COMMON if not k.isdigit()}
        for g in groups:
            if g["stage"] != stage or g["time"] - item["time"] > 3 * 86400:
                continue
            same_club = any(c in g["clubs"] for c in clubs)
            shared = len(keys & g["_k"])
            if shared and (len(w & g["_w"]) / len(w | g["_w"]) >= 0.45 or same_club and shared >= 2):
                g["more"].append(item)
                break
        else:
            groups.append({**item, "stage": stage, "clubs": clubs, "more": [], "_w": w, "_k": keys})
    for g in groups:
        del g["_w"], g["_k"]
        every = [g, *g["more"]]
        g["trusted"] = list(dict.fromkeys(i["source"] for i in every if TRUSTED_RE.fullmatch(i["source"])))
        g["reporters"] = {}
        for i in every:
            for name, pattern in REPORTER_RE.items():
                if pattern.search(i["source"]):
                    g["reporters"][name] = "직접"
                elif pattern.search(i["title"]):
                    g["reporters"].setdefault(name, "인용")
        g["media"] = len({g["source"], *(m["source"] for m in g["more"])})
    return groups


class Store:
    def __init__(self):
        self.lock = threading.Lock()
        self.busy = threading.Lock()
        self.items, self.updated, self.errors = {}, 0, []
        try:
            saved = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            self.items = {i["link"]: i for i in saved["items"]}
            self.updated = saved["updated"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        self.groups = group(self.items.values())

    def refresh(self):
        if not self.busy.acquire(blocking=False):
            return
        try:
            def fetch(feed):
                name, url = feed
                try:
                    handle = url[5:] if url.startswith("bsky:") else ""
                    if handle:
                        url = ("https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed"
                               f"?actor={handle}&limit=50&filter=posts_no_replies")
                    req = Request(url, headers={"User-Agent": "Mozilla/5.0 (personal feed reader)"})
                    with urlopen(req, timeout=20) as r:
                        data = r.read(5_000_000)
                    return name, parse_bluesky(data, name, handle) if handle else parse_feed(data, name), None
                except Exception as e:  # 한 소스가 실패해도 나머지는 계속
                    return name, [], str(e) or type(e).__name__
            with ThreadPoolExecutor(4) as pool:
                results = list(pool.map(fetch, FEEDS))
            oldest = time.time() - KEEP_DAYS * 86400
            merged = dict(self.items)
            for _, items, _ in results:
                for i in items:
                    merged.setdefault(i["link"], i)
            # 같은 매체의 같은 제목은 하나만
            unique = {(i["title"], i["source"]): i for i in merged.values() if i["time"] > oldest}
            merged = {i["link"]: i for i in unique.values()}
            groups = group(merged.values())
            with self.lock:
                self.items, self.groups = merged, groups
                self.errors = [f"{n}: {e}" for n, _, e in results if e]
                if len(self.errors) < len(FEEDS):
                    self.updated = int(time.time())
            tmp = DATA_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps({"updated": self.updated, "items": list(merged.values())},
                                      ensure_ascii=False), encoding="utf-8")
            tmp.replace(DATA_FILE)
        finally:
            self.busy.release()

    def loop(self):
        while True:
            try:
                self.refresh()
            except Exception as e:
                with self.lock:
                    self.errors = [f"새로고침 실패: {e}"]
            time.sleep(REFRESH_MINUTES * 60)

    def snapshot(self):
        with self.lock:
            return {"items": self.groups, "updated": self.updated, "errors": self.errors,
                    "loading": self.busy.locked(), "deadlines": DEADLINES,
                    "reporters": list(REPORTERS), "clubs": {k: list(v) for k, v in CLUBS.items()}}


PAGE = r"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>이적시장</title>
<style>
:root{color-scheme:light dark;--bg:#f3f5f2;--card:#fff;--fg:#18201b;--sub:#5b665f;--line:#d8ded9;--green:#0b6b3a;--amber:#8a5200;--blue:#2457a6;--grey:#5b665f;--glass:rgba(255,255,255,.8);--photo:.38;--pl:#6a2c9e;--ll:#b04a00;--sa:#1559ad;--bl:#b8162c}
@media(prefers-color-scheme:dark){:root{--bg:#121614;--card:#1c221f;--fg:#e9eeea;--sub:#9eaaa2;--line:#303833;--green:#6fd39a;--amber:#f0b45c;--blue:#8fb8f5;--grey:#b4beb7;--glass:rgba(22,28,25,.8);--photo:.34;--pl:#8c4cc4;--ll:#b85510;--sa:#2b6fc4;--bl:#c9303f}}
html{background:var(--bg)}
body::before{content:"";position:fixed;inset:0 0 auto;height:100lvh;z-index:-1;background:url(bg.jpg) 50% 57%/cover no-repeat;opacity:var(--photo)}
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0 auto;padding:20px 16px 60px;max-width:760px;color:var(--fg);font:16px/1.5 system-ui,"Malgun Gothic",sans-serif}
#top{background:var(--glass);border-radius:14px;padding:14px 14px 6px;margin:0 -4px 12px}
header{display:flex;justify-content:space-between;align-items:center;gap:12px}h1{font-size:26px;margin:0}
button,select,input{font:inherit;min-height:44px;padding:8px 14px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg);min-width:0}
button{cursor:pointer}button[aria-pressed=true]{background:var(--fg);color:var(--bg);border-color:var(--fg)}
#status{color:var(--sub);font-size:14px;margin:2px 0 6px;overflow-wrap:anywhere}
#dead{display:flex;flex-wrap:wrap;gap:2px 14px;font-size:14px;color:var(--sub);margin:0 0 12px}#dead b{color:var(--fg);font-variant-numeric:tabular-nums}
.bar{display:flex;gap:8px;margin-bottom:8px}.bar select,.bar input{flex:1 1 0;padding:8px 10px}
.scroll{overflow-x:auto;scrollbar-width:none;margin-inline:-14px;padding-inline:14px}.scroll::-webkit-scrollbar{display:none}.scroll button{flex:none}
.hot{font-weight:700;color:var(--fg)}
article{position:relative;overflow:hidden;background:var(--glass);border-radius:14px;padding:12px 14px 12px 20px;margin:0 -4px 10px}
.stripe{position:absolute;inset:0 auto 0 0;width:7px;background:var(--line)}
.chip{color:#fff;border-radius:6px;padding:0 7px;font-weight:600;font-size:13px;line-height:21px}
.star{background:#ffd35c;color:#3a2a00;border-radius:6px;padding:0 7px;font-weight:700;font-size:13px;line-height:21px}
.rep{border:1px solid currentColor;color:var(--fg);border-radius:6px;padding:0 6px;font-weight:600;font-size:13px;line-height:19px}
#rep{flex:none}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px}
.tr{width:auto;min-height:38px;padding:4px 12px;font-size:14px;margin-top:4px}.ko{margin:2px 0 4px;overflow-wrap:anywhere}.ko a{color:var(--blue);font-size:14px;white-space:nowrap}
.meta{font-size:14px;color:var(--sub);display:flex;flex-wrap:wrap;gap:4px 10px}
.stage{font-weight:700}.official{color:var(--green)}.close{color:var(--amber)}.rumour{color:var(--blue)}.off{color:var(--grey)}
article>a{display:block;font-size:18px;font-weight:600;color:var(--fg);text-decoration:none;margin:3px 0;overflow-wrap:anywhere}a:hover{text-decoration:underline}
details{font-size:14px;color:var(--sub);margin-top:4px}summary{cursor:pointer;padding:6px 0}details a{color:inherit;display:block;padding:5px 0;overflow-wrap:anywhere}
#empty{background:var(--glass);border-radius:14px;padding:24px 16px}
</style></head><body>
<div id="top"><header><h1>이적시장</h1><button id="refresh">새로고침</button></header>
<p id="status" role="status">불러오는 중…</p>
<section id="dead" aria-label="마감까지 남은 시간"></section>
<div class="bar scroll" id="tabs"></div>
<div class="bar"><select id="league" aria-label="리그"></select><select id="club" aria-label="구단"></select>
<input id="q" type="search" placeholder="선수 검색" aria-label="검색"></div>
<div class="bar scroll"><button id="addfav" hidden></button><button id="trust" aria-pressed="false">★ 공신력만</button><select id="rep" aria-label="기자"></select><button id="hot" aria-pressed="false">화제순</button><button id="ko" aria-pressed="false">한국어만</button><button id="fav" aria-pressed="false">관심 구단만</button></div>
</div><main id="list"></main><p id="empty" hidden></p>
<script>
const $=id=>document.getElementById(id),NAMES={official:'오피셜',close:'합의·임박',rumour:'이적설',off:'무산·잔류'};
const STATIC=false;
let D=null,tab='',onlyFav=false,onlyKo=false,hot=false,onlyTrust=false,limit=60,favs=[];
try{favs=JSON.parse(localStorage.getItem('favs'))||[];onlyKo=localStorage.getItem('ko')==='1'}catch(e){}
const LEAGUE={'프리미어리그':'var(--pl)','라리가':'var(--ll)','세리에A':'var(--sa)','분데스리가':'var(--bl)'};
const done={},isKo=t=>/[가-힣]/.test(t);
async function translate(title,box,btn){
  const g=()=>{const a=el('a','','구글 번역으로 보기');a.href='https://translate.google.com/?sl=auto&tl=ko&op=translate&text='+encodeURIComponent(title);a.target='_blank';a.rel='noopener noreferrer';return a};
  box.hidden=false;btn.disabled=true;box.textContent='번역 중…';
  try{
    if(!done[title]){
      const r=await fetch('https://api.mymemory.translated.net/get?langpair=en|ko&q='+encodeURIComponent(title),{signal:AbortSignal.timeout(10000)});
      const d=await r.json(),t=d.responseData&&d.responseData.translatedText;
      if(!r.ok||String(d.responseStatus)!=='200'||!t||!isKo(t))throw 0;
      done[title]=new DOMParser().parseFromString(t,'text/html').body.textContent;
    }
    box.textContent=done[title]+' ';box.append(g());btn.hidden=true;
  }catch(e){box.textContent='지금은 바로 번역할 수 없습니다. ';box.append(g());btn.disabled=false}
}
const el=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e};
const ago=t=>{const m=Math.max(0,Math.floor(Date.now()/6e4-t/60));return m<1?'방금':m<60?m+'분 전':m<1440?Math.floor(m/60)+'시간 전':Math.floor(m/1440)+'일 전'};
const link=i=>{const a=el('a','',i.title);a.href=i.link;a.target='_blank';a.rel='noopener noreferrer';return a};
function options(s,first,list){const v=s.value;s.textContent='';s.append(new Option(first,''));list.forEach(n=>s.append(new Option(n,n)));s.value=list.includes(v)?v:''}
function clubs(){const l=$('league').value;options($('club'),'모든 구단',l?D.clubs[l]:Object.values(D.clubs).flat())}
function deadlines(){
  $('dead').textContent='';
  for(const[n,t]of D.deadlines){
    const d=new Date(t),ms=d-Date.now(),h=Math.floor(ms/36e5),x=el('span'),o=el('i','dot');o.style.background=LEAGUE[n];x.append(o,n+' ');
    x.append(el('b','',ms<=0?'마감':h>=48?'D-'+Math.floor(h/24):h+'시간 '+Math.floor(ms%36e5/6e4)+'분'));
    x.title='한국 시간 '+d.toLocaleString('ko-KR',{timeZone:'Asia/Seoul'})+' 마감';
    $('dead').append(x);
  }
}
function draw(){
  if(!D)return;
  const l=$('league').value,c=$('club').value,q=$('q').value.trim().toLowerCase();
  const rp=$('rep').value;
  const base=D.items.filter(i=>(!onlyTrust||i.trusted.length||Object.values(i.reporters).includes('직접'))&&(!rp||i.reporters[rp])&&(!l||i.clubs.some(x=>x[0]===l))&&(!c||i.clubs.some(x=>x[1]===c))
    &&(!onlyKo||[i,...i.more].some(x=>/[가-힣]/.test(x.title)))&&(!onlyFav||i.clubs.some(x=>favs.includes(x[1])))&&(!q||[i,...i.more].some(x=>x.title.toLowerCase().includes(q))));
  $('tabs').textContent='';
  for(const k of['','official','close','rumour','off']){
    const b=el('button','',(k?NAMES[k]:'전체')+' '+base.filter(i=>!k||i.stage===k).length);
    b.setAttribute('aria-pressed',k===tab);b.onclick=()=>{tab=k;limit=60;draw()};$('tabs').append(b);
  }
  $('fav').setAttribute('aria-pressed',onlyFav);$('ko').setAttribute('aria-pressed',onlyKo);$('hot').setAttribute('aria-pressed',hot);$('trust').setAttribute('aria-pressed',onlyTrust);$('addfav').hidden=!c;
  $('addfav').textContent=c+(favs.includes(c)?' 관심 해제':' 관심 등록');
  const rows=base.filter(i=>!tab||i.stage===tab),open=new Set([...document.querySelectorAll('details[open]')].map(d=>d.dataset.k));
  if(hot)rows.sort((a,b)=>b.media-a.media||b.time-a.time);
  $('list').textContent='';
  for(const g of rows.slice(0,limit)){
    const all=[g,...g.more],top=(onlyTrust&&all.find(x=>g.trusted.includes(x.source)))||(onlyKo&&all.find(x=>/[가-힣]/.test(x.title)))||g;
    const i={...g,title:top.title,link:top.link,source:top.source,time:top.time,more:all.filter(x=>x!==top)};
    const a=el('article'),m=el('div','meta');
    m.append(el('span','stage '+i.stage,NAMES[i.stage]),el('span','',ago(i.time)),...(g.trusted.includes(i.source)?[]:[el('span','',i.source)]));
    if(g.trusted.length)m.append(el('span','star','★ '+g.trusted.slice(0,2).join(', ')+(g.trusted.length>2?' 외':'')));
    for(const[n,k]of Object.entries(g.reporters))m.append(el('span','rep',n+' '+k));
    if(i.media>1)m.append(el('span','hot',i.media+'개 매체'));for(const[l,n]of i.clubs){const c=el('span','chip',n);c.style.background=LEAGUE[l]||'#59635d';m.append(c)}
    const ls=[...new Set(i.clubs.map(x=>x[0]).filter(Boolean))].map(l=>LEAGUE[l]),st=el('i','stripe');
    if(ls.length)st.style.background=ls.length<2?ls[0]:'linear-gradient('+ls.map((c,k)=>c+' '+k/ls.length*100+'% '+(k+1)/ls.length*100+'%').join(',')+')';
    a.append(st,m,link(i));
    if(!isKo(i.title)){const p=el('p','ko'),b=el('button','tr','한국어로 번역');p.hidden=true;p.lang='ko';b.onclick=()=>translate(i.title,p,b);a.append(p,b);if(done[i.title])translate(i.title,p,b)}
    if(i.more.length){const d=el('details');d.dataset.k=g.link;d.open=open.has(g.link);d.append(el('summary','','비슷한 기사 '+i.more.length+'건'));
      i.more.forEach(x=>{const y=link(x);y.append(' ('+x.source+', '+ago(x.time)+')');d.append(y)});a.append(d)}
    $('list').append(a);
  }
  if(rows.length>limit){const b=el('button','','더 보기');b.onclick=()=>{limit+=60;draw()};$('list').append(b)}
  $('empty').hidden=rows.length>0;
  $('empty').textContent=onlyFav&&!favs.length?'구단을 고른 뒤 관심 등록을 눌러 주세요.':D.loading?'기사를 가져오는 중입니다.':'조건에 맞는 기사가 없습니다.';
}
async function load(){
  try{
    const r=await fetch(STATIC?'news.json?t='+Math.floor(Date.now()/6e4):'/api/news'),first=!D;if(!r.ok)throw 0;D=await r.json();
    if(first){options($('league'),'모든 리그',Object.keys(D.clubs));options($('rep'),'모든 기자',D.reporters);clubs()}
    $('status').textContent=(D.loading?'가져오는 중… ':'')+(D.updated?ago(D.updated)+' 갱신':'')+(D.errors.length?' · 실패한 소스: '+D.errors.join(', '):'');
    deadlines();draw();if(D.loading)setTimeout(load,2000);
  }catch(e){$('status').textContent=STATIC?'기사를 불러오지 못했습니다. 인터넷 연결을 확인해 주세요.':'프로그램에 연결할 수 없습니다. 실행 중인지 확인해 주세요.'}
}
$('refresh').onclick=async()=>{if(STATIC)return load();try{await fetch('/api/refresh',{method:'POST'})}catch(e){}setTimeout(load,300)};
$('league').onchange=()=>{clubs();limit=60;draw()};$('club').onchange=$('q').oninput=()=>{limit=60;draw()};
$('ko').onclick=()=>{onlyKo=!onlyKo;try{localStorage.setItem('ko',onlyKo?'1':'0')}catch(e){}draw()};$('trust').onclick=()=>{onlyTrust=!onlyTrust;limit=60;draw()};$('rep').onchange=()=>{limit=60;draw()};$('hot').onclick=()=>{hot=!hot;limit=60;draw()};
$('fav').onclick=()=>{onlyFav=!onlyFav;draw()};
$('addfav').onclick=()=>{const c=$('club').value;favs=favs.includes(c)?favs.filter(x=>x!==c):[...favs,c];try{localStorage.setItem('favs',JSON.stringify(favs))}catch(e){}draw()};
load();setInterval(load,STATIC?600000:60000);
</script></body></html>"""

LOCAL_NETS = [ipaddress.ip_network(n) for n in (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")]
store = None


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *args):
        pass

    def reply(self, status, body, kind):
        if isinstance(body, str):
            body, kind = body.encode("utf-8"), kind + "; charset=utf-8"
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def handle_path(self, method):
        ip = ipaddress.ip_address(self.client_address[0])
        if not any(ip in net for net in LOCAL_NETS):
            self.reply(403, "forbidden", "text/plain")
        elif (method, self.path) == ("GET", "/"):
            self.reply(200, PAGE, "text/html")
        elif (method, self.path) == ("GET", "/bg.jpg") and BACKGROUND.exists():
            self.reply(200, BACKGROUND.read_bytes(), "image/jpeg")
        elif (method, self.path) == ("GET", "/api/news"):
            self.reply(200, json.dumps(store.snapshot(), ensure_ascii=False), "application/json")
        elif (method, self.path) == ("POST", "/api/refresh"):
            # 연타해도 소스에 부담을 주지 않도록 1분에 한 번만
            if time.time() - store.updated > 60:
                threading.Thread(target=store.refresh, daemon=True).start()
            self.reply(200, "{}", "application/json")
        else:
            self.reply(404, "not found", "text/plain")

    def do_GET(self):
        self.handle_path("GET")

    def do_POST(self):
        self.handle_path("POST")


class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True


def build(folder):
    """인터넷에 올릴 파일(index.html, news.json)을 만든다."""
    s = Store()
    s.refresh()
    for e in s.errors:
        print("실패한 소스:", e)
    if len(s.errors) == len(FEEDS) or not s.groups:
        sys.exit("기사를 가져오지 못해 페이지를 바꾸지 않았습니다.")
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    data = {**s.snapshot(), "loading": False, "errors": [e.split(":")[0] for e in s.errors]}
    (out / "news.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (out / "index.html").write_text(PAGE.replace("const STATIC=false", "const STATIC=true"), encoding="utf-8")
    if BACKGROUND.exists():
        (out / "bg.jpg").write_bytes(BACKGROUND.read_bytes())
    print(f"완료: 소식 {len(s.groups)}건")


def main():
    global store
    if "--build" in sys.argv:
        i = sys.argv.index("--build") + 1
        return build(sys.argv[i] if i < len(sys.argv) else "site")
    phone = "--phone" in sys.argv
    try:
        server = Server(("0.0.0.0" if phone else "127.0.0.1", PORT), Handler)
    except OSError as e:
        print(f"시작하지 못했습니다. 이미 실행 중일 수 있습니다: {e}")
        return
    store = Store()
    threading.Thread(target=store.loop, daemon=True).start()
    print(f"http://localhost:{PORT} 에서 볼 수 있습니다. 끝내려면 Ctrl+C")
    if phone:
        print(f"휴대폰에서는 http://(이 PC의 IP):{PORT} 로 접속하세요.")
    webbrowser.open(f"http://localhost:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
