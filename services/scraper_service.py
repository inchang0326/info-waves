import os
import concurrent.futures
import requests
import urllib.parse
from bs4 import BeautifulSoup
from typing import List, Dict, Optional
from playwright.sync_api import sync_playwright
from services.logger_utils import setup_logger

logger = setup_logger(__name__)

class AbstractScraper:
    def __init__(self, name: str):
        self.name = name

    def scrape(self) -> List[Dict[str, str]]:
        raise NotImplementedError

class GuziMapScraper(AbstractScraper):
    def __init__(self):
        super().__init__("거지맵 (저예산 식당 & 초저가 혜택)")

    @staticmethod
    def _parse_rows(data) -> List[Dict[str, str]]:
        parsed = []
        if not isinstance(data, list):
            return parsed
        for r in data:
            name = r.get("name")
            if not name:
                continue
            menu = r.get("latest_menu_name") or "가성비 식단"
            price = r.get("latest_price_krw")
            price_str = ""
            if price is not None and price != "":
                try:
                    price_num = int(float(price))
                    if price_num:
                        price_str = f" ({price_num:,}원)"
                except (TypeError, ValueError):
                    price_str = f" ({price}원)"
            addr = r.get("address", "")
            link = "https://xn--v69ak0xskm.com"
            title = f"거지맵 가성비 식당: {menu}{price_str} | {addr}"
            try:
                lat_val = float(r.get("lat")) if r.get("lat") is not None else None
                lon_val = float(r.get("lng")) if r.get("lng") is not None else None
            except (TypeError, ValueError):
                lat_val, lon_val = None, None

            parsed.append({
                "target": f"거지맵 - {name}",
                "title": title,
                "details": link,
                "category": "거지맵 (가성비 식당 & 초저가 혜택)",
                "lat": lat_val,
                "lon": lon_val,
                "address": addr,
                "brand": name
            })
        return parsed

    def scrape(self) -> List[Dict[str, str]]:
        url = "https://lzeazgyvjzireemncjep.supabase.co/rest/v1/restaurants_public?select=name,address,latest_menu_name,latest_price_krw,lat,lng&order=id.asc"
        supabase_key = os.getenv("GUZIMAP_API_KEY") or os.getenv("SUPABASE_KEY") or "sb_publishable_b7EOyF1IuulD2ZU-VYqtCA_2L3X6PSV"
        base_headers = {
            "apikey": supabase_key,
            "Authorization": f"Bearer {supabase_key}",
            "User-Agent": "Mozilla/5.0"
        }
        results = []
        page_size = 1000
        max_pages = 20
        try:
            first_headers = dict(base_headers)
            first_headers["Range"] = f"0-{page_size - 1}"
            first_headers["Prefer"] = "count=exact"
            first_resp = requests.get(url, headers=first_headers, timeout=15)
            if first_resp.status_code not in (200, 206):
                return results
            first_data = first_resp.json()
            if not isinstance(first_data, list) or not first_data:
                return results
            results.extend(self._parse_rows(first_data))
            if len(first_data) < page_size:
                return results

            # Determine total row count from Content-Range header for parallel pagination
            total_rows = None
            content_range = first_resp.headers.get("Content-Range", "") if hasattr(first_resp, "headers") else ""
            if isinstance(content_range, str) and "/" in content_range:
                total_part = content_range.split("/")[-1].strip()
                if total_part.isdigit():
                    total_rows = int(total_part)

            if total_rows and total_rows > page_size:
                max_total = min(total_rows, page_size * max_pages)
                offsets = list(range(page_size, max_total, page_size))

                def _fetch_page(offset: int):
                    try:
                        headers = dict(base_headers)
                        headers["Range"] = f"{offset}-{offset + page_size - 1}"
                        resp = requests.get(url, headers=headers, timeout=15)
                        if resp.status_code not in (200, 206):
                            return []
                        return self._parse_rows(resp.json())
                    except Exception as page_err:
                        logger.warning(f"GuziMap page fetch failed at offset {offset}: {page_err}")
                        return []

                with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(offsets))) as executor:
                    for batch in executor.map(_fetch_page, offsets):
                        results.extend(batch)
            else:
                for page in range(1, max_pages):
                    offset = page * page_size
                    headers = dict(base_headers)
                    headers["Range"] = f"{offset}-{offset + page_size - 1}"
                    resp = requests.get(url, headers=headers, timeout=15)
                    if resp.status_code not in (200, 206):
                        break
                    data = resp.json()
                    if not isinstance(data, list) or not data:
                        break
                    results.extend(self._parse_rows(data))
                    if len(data) < page_size:
                        break
        except Exception as e:
            logger.exception(f"GuziMap scraping failed: {e}")
        return results

class NaverPlaceDirectScraper(AbstractScraper):
    def __init__(self, query: str, category: str):
        super().__init__(f"네이버 플레이스 직접 크롤링: {query}")
        self.query = query
        self.category = category

    def scrape(self) -> List[Dict[str, str]]:
        results = []
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                try:
                    page = browser.new_page(user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 14_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/14.0 Mobile/15E148 Safari/604.1")
                    search_url = f"https://m.map.naver.com/search2/search.naver?query={self.query}"
                    page.goto(search_url, wait_until="domcontentloaded", timeout=10000)
                    
                    soup = BeautifulSoup(page.content(), 'html.parser')
                    items = soup.select('.item_tit')
                    for item in items[:3]:
                        text = item.text.strip()
                        if text:
                            results.append({
                                "target": "네이버 플레이스",
                                "title": text,
                                "details": search_url,
                                "category": self.category
                            })
                finally:
                    browser.close()
        except Exception as e:
            logger.exception(f"Naver Place scraping failed: {e}")
        return results

class RuliwebHotDealScraper(AbstractScraper):
    def __init__(self):
        super().__init__("루리웹 핫딜 게시판")

    def scrape(self) -> List[Dict[str, str]]:
        url = "https://bbs.ruliweb.com/market/board/1020"
        headers = {"User-Agent": "Mozilla/5.0"}
        results = []
        try:
            resp = requests.get(url, headers=headers, timeout=5)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, 'html.parser')
            titles = soup.select("a.deco")
            for t in titles[:3]:
                text = t.text.strip()
                if text:
                    link = t.get('href', url)
                    results.append({
                        "target": "루리웹",
                        "title": text,
                        "details": link,
                        "category": "핫딜 커뮤니티"
                    })
        except Exception as e:
            logger.exception(f"Ruliweb scraping failed: {e}")
        return results

class DynamicTopBrandsScraper(AbstractScraper):
    def __init__(self):
        super().__init__("동적 메이저 브랜드 스크래퍼 (Playwright)")

    def scrape(self) -> List[Dict[str, str]]:
        results = []
        
        # 1. 스타벅스 동적 파싱
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                try:
                    page = browser.new_page(user_agent="Mozilla/5.0")
                    page.goto("https://www.starbucks.co.kr/whats_new/campaign_list.do", wait_until="domcontentloaded", timeout=10000)
                    page.wait_for_selector('.campaign_list dl dt a', timeout=5000)
                    
                    items = page.evaluate(r"""
                    () => {
                        let arr = [];
                        document.querySelectorAll('.campaign_list dl dt a').forEach(a => {
                            let img = a.querySelector('img');
                            let title = img ? img.getAttribute('alt') : a.innerText;
                            let onclick = a.getAttribute('onclick');
                            let seq = onclick ? onclick.match(/goView\('(\d+)'\)/) : null;
                            let href = seq ? "https://www.starbucks.co.kr/whats_new/campaign_view.do?pro_seq=" + seq[1] : a.href;
                            if(title) arr.push({title: title.trim(), href: href});
                        });
                        return arr;
                    }
                    """)
                    for i in items[:3]:
                        results.append({"target": "스타벅스", "title": i['title'], "details": i['href'], "category": "카페 및 베이커리/디저트"})
                finally:
                    browser.close()
        except Exception as e:
            logger.exception(f"Starbucks dynamic scraping failed: {e}")

        # 2. 맥도날드 동적 파싱
        try:
            res = requests.get('https://www.mcdonalds.co.kr/kor/promotion/list.do', headers={'User-Agent': 'Mozilla/5.0'})
            soup = BeautifulSoup(res.text, 'html.parser')
            links = soup.select('.promotList ul li a')
            for a in links[:3]:
                img = a.find('img')
                title = img.get('alt', '').strip() if img else a.text.strip()
                href = a.get('href')
                if href and href.startswith('javascript:'):
                    seq = href.split("'")[1] if "'" in href else ""
                    href = f"https://www.mcdonalds.co.kr/kor/promotion/detail.do?promtNo={seq}"
                elif href and href.startswith('/'):
                    href = "https://www.mcdonalds.co.kr" + href
                results.append({"target": "맥도날드", "title": title, "details": href, "category": "외식/패스트푸드 및 피자/치킨"})
        except Exception as e:
            logger.exception(f"McDonalds dynamic scraping failed: {e}")
            
        return results

class FallbackUrlManager:
    """
    Verifies link health for scraped event URLs and manages fallback to brand main landing page URLs.
    Detects HTTP 4xx/5xx, timeouts, login walls, parked pages, root-home redirects, and HTTP 200 Soft-404s.
    """
    DEFAULT_HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
    }

    BAD_FINAL_URL_PATTERNS = (
        "nid.naver.com/nidlogin",
        "/nidlogin.login",
        "/404.html",
        "/error.html",
        "/error.do",
        "search.naver.com",
    )

    SOFT_404_MARKERS = (
        "요청하신 페이지를 찾을 수 없습니다",
        "페이지를 찾을 수 없습니다",
        "404 not found",
        "404 - 파일 또는 디렉터리를 찾을 수 없습니다",
        "error | shinsegae",
        "오류안내 페이지",
        "<title>error</title>",
        "<title>공사중</title>",
        "<title>404",
        "존재하지 않는 페이지",
        "잘못된 접근입니다",
    )

    @classmethod
    def _is_bad_final_url(cls, requested_url: str, final_url: object) -> bool:
        if not isinstance(final_url, str) or not final_url.startswith(("http://", "https://")):
            return False
        low_final = final_url.lower()
        for pat in cls.BAD_FINAL_URL_PATTERNS:
            if pat in low_final:
                return True
        # Detect misdirected event URL bouncing back to root homepage or store-finder
        req_parsed = urllib.parse.urlparse(requested_url)
        fin_parsed = urllib.parse.urlparse(final_url)
        req_path = (req_parsed.path or "/").rstrip("/")
        fin_path = (fin_parsed.path or "/").rstrip("/")
        if len(req_path) > 1 and fin_path in ("", "/index.php", "/index.html", "/store/find"):
            return True
        return False

    @classmethod
    def _is_soft_404_body(cls, body_snippet: str) -> bool:
        if not body_snippet:
            return False
        # Strip <script> and <style> blocks so Next.js/SPA dormant error templates don't trigger false positives
        visible = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", body_snippet, flags=re.IGNORECASE | re.DOTALL)
        # Also drop unclosed trailing <script> in truncated chunks
        visible = re.sub(r"<script\b[^>]*>.*$", " ", visible, flags=re.IGNORECASE | re.DOTALL)
        low = visible.lower()
        return any(marker in low for marker in cls.SOFT_404_MARKERS)

    @classmethod
    def resolve_valid_event_url(
        cls,
        event_url: str,
        fallback_url: str,
        *,
        check_body: bool = False,
        waf_tolerant: bool = False,
        preserve_on_network_error: bool = False,
        timeout: int = 5,
    ) -> str:
        """
        Validates event_url via HTTP HEAD/GET request with Soft-404 and redirect detection.
        If event_url is empty, invalid, returns 404/410/500, or serves a Soft-404/login wall,
        gracefully returns fallback_url.
        When `preserve_on_network_error=True` (used for pre-verified curated evergreen Korean
        official event URLs checked from overseas cloud servers), timeouts / connection drops /
        WAF 403s do NOT falsely demote working user-clickable event pages to main_url, while
        definitive 404/410/Soft-404/login-wall/root-redirect responses still safely fall back.
        """
        if not event_url or not isinstance(event_url, str) or not (event_url.startswith("http://") or event_url.startswith("https://")):
            return fallback_url

        if event_url == fallback_url:
            return fallback_url

        headers = cls.DEFAULT_HEADERS

        # Fast HEAD check when body inspection is not requested
        if not check_body:
            try:
                resp = requests.head(event_url, headers=headers, timeout=timeout, allow_redirects=True)
                status = getattr(resp, "status_code", 500)
                if status < 400 and not cls._is_bad_final_url(event_url, getattr(resp, "url", None)):
                    return event_url
                if waf_tolerant and status in (403, 429):
                    return event_url
            except Exception:
                pass

        # Streamed GET check (reads only first 16KB for Soft-404 inspection)
        resp = None
        network_failed = False
        dns_failed = False
        try:
            resp = requests.get(event_url, headers=headers, timeout=timeout, stream=True, allow_redirects=True)
            status = getattr(resp, "status_code", 500)
            if waf_tolerant and status in (403, 429):
                return event_url
            if status < 400:
                if cls._is_bad_final_url(event_url, getattr(resp, "url", None)):
                    return fallback_url
                if check_body and hasattr(resp, "iter_content"):
                    chunks = []
                    total = 0
                    for chunk in resp.iter_content(chunk_size=4096):
                        if not chunk:
                            break
                        chunks.append(chunk)
                        total += len(chunk)
                        if total >= 16384:
                            break
                    raw_bytes = b"".join(chunks)
                    enc = getattr(resp, "encoding", None)
                    if not isinstance(enc, str) or enc.lower() in ("iso-8859-1", "ascii"):
                        enc = "utf-8"
                    snippet = raw_bytes.decode(enc, errors="ignore")
                    if cls._is_soft_404_body(snippet):
                        return fallback_url
                return event_url
        except Exception as exc:
            network_failed = True
            dns_failed = _is_dns_error(exc)
        finally:
            if resp is not None:
                try:
                    resp.close()
                except Exception:
                    pass

        if network_failed and preserve_on_network_error and not dns_failed:
            return event_url

        # Fallback to main brand page URL
        return fallback_url


import email.utils
import re
import warnings
from datetime import datetime, timedelta
from bs4 import XMLParsedAsHTMLWarning
warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

from services.official_event_parser import (
    BRAND_CATALOG,
    KST,
    OfficialEventParser,
    _is_dns_error,
    get_kst_today,
    is_event_active,
    is_valid_consumer_event_title,
)

# Curated safe brand alias table for RSS title matching (avoids parent-conglomerate collisions)
_BRAND_MATCH_ALIASES: Dict[str, List[str]] = {
    "SKT T데이": ["t데이", "t day", "티데이", "t멤버십"],
    "KT 달달혜택": ["달달혜택", "달.달.혜택", "kt 멤버십", "kt멤버십"],
    "유플투쁠": ["유플투쁠", "유플러스 멤버십", "u+ 멤버십", "u+멤버십"],
    "현대백화점": ["현대백화점", "더현대"],
    "현대프리미엄아울렛": ["현대프리미엄아울렛", "현대아울렛"],
    "롯데백화점": ["롯데백화점"],
    "롯데프리미엄아울렛": ["롯데프리미엄아울렛", "롯데아울렛"],
    "신세계백화점": ["신세계백화점"],
    "신세계사이먼프리미엄아울렛": ["신세계사이먼", "신세계프리미엄아울렛", "신세계 아울렛"],
    "이마트 트레이더스": ["트레이더스"],
    "이마트에브리데이": ["이마트에브리데이", "이마트 에브리데이"],
    "메가커피": ["메가커피", "메가mgc커피", "메가mgc"],
    "서브웨이": ["서브웨이", "써브웨이"],
    "배스킨라빈스": ["배스킨라빈스", "베스킨라빈스"],
    "파리바게뜨": ["파리바게뜨", "파리바게트"],
    "동대문엽기떡볶이": ["동대문엽기떡볶이", "엽기떡볶이", "엽떡"],
    "홍콩반점0410": ["홍콩반점0410", "홍콩반점"],
    "크리스피크림도넛": ["크리스피크림도넛", "크리스피크림"],
    "무신사스탠다드": ["무신사스탠다드", "무신사 스탠다드"],
    "GS더프레시": ["gs더프레시", "gs the fresh"],
    "GS칼텍스": ["gs칼텍스", "에너지플러스"],
    "원할머니보쌈": ["원할머니보쌈", "원할머니 보쌈"],
    "역전할머니맥주": ["역전할머니맥주", "역전할머니"],
    "한솥도시락": ["한솥도시락", "한솥"],
    "던킨": ["던킨", "던킨도너츠"],
    "GS25": ["gs25", "지에스25"],
    "ABC마트": ["abc마트", "abc-mart"],
}


def _token_in_text(token: str, text_lower: str) -> bool:
    """
    Matches `token` inside `text_lower`, enforcing ASCII alphanumeric word boundaries
    for pure-ASCII / short Latin tokens (e.g. 'CU' must not match 'focus' or 'security').
    """
    tok = token.strip().lower()
    if not tok:
        return False
    if re.fullmatch(r"[a-z0-9\s\.\-\+]+", tok):
        pattern = r"(?<![a-z0-9])" + re.escape(tok) + r"(?![a-z0-9])"
        return re.search(pattern, text_lower) is not None
    return tok in text_lower


def _brand_matches_title(brand: str, title: str) -> bool:
    if not brand or not title:
        return False
    # Ignore roundup suffix after '外' (e.g. '배민 할인 外 bhc·스타벅스') so secondary mentions don't hijack
    primary_title = title.split("外")[0].strip()
    if not primary_title:
        return False
    title_lower = primary_title.lower()
    brand_clean = brand.strip()

    # Brand-specific disambiguation guards
    if brand_clean == "BBQ":
        # Avoid matching outdoor barbecue ('야외 BBQ', '캠핑 BBQ', '리조트 BBQ') unless chicken brand context exists
        if any(k in title_lower for k in ("야외 bbq", "캠핑", "리조트", "글램핑", "바비큐", "바베큐")):
            if not any(k in title_lower for k in ("치킨", "제너시스", "비비큐", "bbq치킨")):
                return False
    elif brand_clean == "롯데월드":
        # Avoid matching '롯데월드몰' / '롯데월드타워' shopping mall events when searching for 롯데월드 theme park
        scrubbed = re.sub(r"롯데월드\s*(?:몰|타워)", "", title_lower)
        if "롯데월드" not in scrubbed:
            return False

    # Build candidate brand tokens
    tokens: List[str] = [brand_clean]
    aliases = _BRAND_MATCH_ALIASES.get(brand_clean)
    if aliases is not None:
        tokens.extend(aliases)
    else:
        no_paren = re.sub(r"\(.*?\)", "", brand_clean).strip()
        if no_paren and no_paren != brand_clean:
            tokens.append(no_paren)
        for p in re.findall(r"\((.*?)\)", brand_clean):
            p_clean = p.strip()
            if len(p_clean) >= 2:
                tokens.append(p_clean)

    matched_tok = None
    for tok in tokens:
        if _token_in_text(tok, title_lower):
            matched_tok = tok.strip().lower()
            break
    if not matched_tok:
        return False

    # Reject venue/secondary-mention hijacks where ANOTHER brand leads the headline and this brand
    # is merely a host venue ('공차 15일 현대백화점 매장 1+1', '탑텐키즈, 스타필드서 팝업')
    # or buried in a trailing multi-brand marketplace roundup ('11번가...던킨부터 할리스·매드포갈릭',
    # '배달특급, 14개 브랜드 할인…피자헛·7번가피자').
    pos = title_lower.find(matched_tok)
    if pos > 0:
        prefix = title_lower[:pos].strip()
        after = title_lower[pos + len(matched_tok):]
        # 1) Secondary brand buried after ellipsis ('...' / '…' / '···') alongside another brand with '·' or '부터'
        if any(sep in prefix for sep in ("...", "…", "···")):
            tail_segment = re.split(r"\.{3}|…|···", title_lower, maxsplit=1)[-1]
            if "·" in tail_segment or "부터" in prefix:
                return False
        # 2) Retail/mall venue mention led by a tenant brand ('A, 현대백화점 판교점 팝업', '공차 현대백화점 매장 1+1', '신성통상 탑텐키즈, 스타필드 크리스마스 팝업')
        if brand_clean in (
            "현대백화점", "롯데백화점", "신세계백화점", "스타필드", "코스트코",
            "롯데프리미엄아울렛", "현대프리미엄아울렛", "신세계사이먼프리미엄아울렛",
        ):
            if re.match(r"^\s*(?:매장|점|서\s|[가-힣]{1,5}점서?)", after) or ("," in prefix and "팝업" in after):
                # Allow if the brand itself is the headline subject (prefix is only a short promo lead-in like '아우터 최대 70% 할인…')
                if not any(lead in prefix for lead in ("할인", "세일", "특가", "연말", "겨울", "봄", "여름", "가을", "최대")):
                    return False
                if any(other in prefix for other in ("공차", "탑텐", "커세어", "하이모", "스파오", "무신사", "스타벅스")):
                    return False

    return True


def _clean_rss_description(raw_desc: str, headline: str) -> str:
    """
    Cleans Google News RSS <description> HTML:
      - If Google News returns an <ol><li> multi-article cluster, reads ONLY the first <li>
        so unrelated secondary headlines are never concatenated.
      - Removes <font> press/publisher tags so journalist/outlet names ('뉴시스', '매일경제')
        are NEVER glued onto the end of sentences.
      - Uses space-separated text extraction and suppresses redundant duplicates of the headline.
    """
    if not raw_desc:
        return ""
    desc_soup = BeautifulSoup(raw_desc, "html.parser")
    first_li = desc_soup.find("li")
    target_node = first_li if first_li is not None else desc_soup
    for font_tag in target_node.find_all("font"):
        font_tag.decompose()
    cleaned = " ".join(target_node.get_text(" ", strip=True).split())
    cleaned = cleaned.split(" - ")[0].strip()
    if not cleaned:
        return ""
    norm_head = re.sub(r"\s+", "", headline or "")
    norm_desc = re.sub(r"\s+", "", cleaned)
    if norm_head and (norm_desc == norm_head or norm_head in norm_desc and len(norm_desc) - len(norm_head) <= 8):
        return ""
    return cleaned[:150]


def _parse_rss_pubdate(item) -> Optional[datetime]:
    pub_elem = item.find("pubDate") or item.find("pubdate")
    if not pub_elem or not pub_elem.text:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(pub_elem.text.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=KST)
        return dt.astimezone(KST)
    except Exception:
        return None


class HybridOfficialScraper(AbstractScraper):
    def __init__(self):
        super().__init__("하이브리드 스크래퍼 (공식 이벤트 직접 파싱 + 실시간 핫트렌드)")
        self.brands = [dict(b) for b in BRAND_CATALOG]
        self._rss_recency_days = 14

    def _fetch_rss_event(self, brand: str, today) -> Dict[str, str]:
        """
        Fetches strictly filtered recent consumer-event RSS news (14-day sliding window,
        newest-first pubDate sorting, non-event & expired filtering).
        """
        event_title = None
        event_desc = None
        try:
            encoded_brand = urllib.parse.quote(brand)
            url = (
                f"https://news.google.com/rss/search?"
                f"q={encoded_brand}+이벤트+OR+할인+OR+세일+OR+프로모션+when:{self._rss_recency_days}d"
                f"&hl=ko&gl=KR&ceid=KR:ko"
            )
            headers = FallbackUrlManager.DEFAULT_HEADERS
            resp = requests.get(url, headers=headers, timeout=5)
            if getattr(resp, "status_code", 0) == 200:
                soup = BeautifulSoup(resp.text, "xml")
                items = soup.find_all("item")

                cutoff_dt = datetime.now(KST) - timedelta(days=self._rss_recency_days + 1)
                parsed_items = []
                for idx, item in enumerate(items):
                    pub_dt = _parse_rss_pubdate(item)
                    if pub_dt is not None and pub_dt < cutoff_dt:
                        continue
                    parsed_items.append((pub_dt, idx, item))

                # Sort newest-first when pubDate is available; preserve original order otherwise
                parsed_items.sort(
                    key=lambda x: (
                        x[0].timestamp() if x[0] is not None else float("-inf"),
                        -x[1],
                    ),
                    reverse=True,
                )

                for _, _, item in parsed_items:
                    title_elem = item.find("title")
                    if not title_elem or not title_elem.text:
                        continue
                    title = title_elem.text.split(" - ")[0].strip()
                    if not _brand_matches_title(brand, title):
                        continue
                    if not is_valid_consumer_event_title(title, require_positive_keyword=True):
                        continue
                    if not is_event_active(title, "", today):
                        continue
                    event_title = f"✨ [실시간 혜택] {title}"
                    desc_elem = item.find("description")
                    if desc_elem and desc_elem.text:
                        cleaned_desc = _clean_rss_description(desc_elem.text, title)
                        if cleaned_desc:
                            event_desc = cleaned_desc
                    break
        except Exception as e:
            logger.debug(f"RSS fetch failed for {brand}: {e}")

        return {"title": event_title, "description": event_desc}

    def _fetch_dynamic_event_info(self, brand_info: Dict[str, str], official_parser: OfficialEventParser = None) -> Dict[str, str]:
        brand = brand_info["target"]
        main_url = brand_info["main_url"]
        category = brand_info["category"]
        event_url = brand_info.get("event_url")
        waf_protected = bool(brand_info.get("waf_protected"))
        ssl_aia_only = bool(brand_info.get("ssl_aia_only"))
        today = get_kst_today()

        parser = official_parser or OfficialEventParser(requests.get, requests.post, timeout=5)

        # Stage 1: Direct official event page / API parsing (live temporal freshness)
        official_res = None
        if brand_info.get("parser"):
            official_res = parser.fetch_official_event(brand_info, today=today)

        event_title = None
        event_desc = None
        target_detail_url = None
        source_type = "evergreen"

        if official_res:
            event_title = official_res["title"]
            # Avoid duplicating exact title into description for single-event official items
            summary = official_res.get("description") or ""
            if summary and summary != event_title:
                event_desc = summary
            target_detail_url = official_res.get("detail_url")
            source_type = "official"
        else:
            # Stage 2: Strictly filtered recent RSS fallback (sliding 14d window + newest-first)
            rss_res = self._fetch_rss_event(brand, today)
            if rss_res.get("title"):
                event_title = rss_res["title"]
                event_desc = rss_res.get("description")
                source_type = "rss"

        # Stage 3: Evergreen official fallback title if 0 active events today
        final_title = event_title if event_title else f"{brand} 상시 혜택 및 이벤트 (공식 홈페이지 참조)"

        # Validate landing URLs: preserve curated evergreen Korean event URLs against
        # overseas US cloud geo-blocking/WAF timeouts while still demoting definitive 404/Soft-404/login-walls/DNS errors.
        # Reuse Stage 1 fetch status to avoid double-timeouting the same geo-blocked event_url.
        if waf_protected or ssl_aia_only:
            validated_main = main_url
            validated_event = event_url or main_url
        else:
            validated_main = FallbackUrlManager.resolve_valid_event_url(main_url, main_url)
            if event_url:
                stage1_status = parser.get_url_status(event_url) if hasattr(parser, "get_url_status") else None
                if official_res:
                    # Already fetched and parsed live official events from event_url
                    validated_event = event_url
                elif stage1_status == "network_error":
                    # Already hit overseas geo-block/socket timeout on event_url in Stage 1; avoid 5s double-timeout
                    validated_event = event_url
                elif stage1_status == "dns_error":
                    # Dead domain (NXDOMAIN) -> safely fall back to main_url
                    validated_event = validated_main
                else:
                    validated_event = FallbackUrlManager.resolve_valid_event_url(
                        event_url,
                        validated_main,
                        check_body=True,
                        waf_tolerant=True,
                        preserve_on_network_error=True,
                    )
            else:
                validated_event = validated_main

        # Prefer individual official detail URL when directly parsed from official page
        effective_source_url = validated_event
        if target_detail_url and target_detail_url != validated_event:
            if target_detail_url.startswith(("http://", "https://")):
                effective_source_url = target_detail_url

        res = {
            "target": brand,
            "title": final_title,
            "details": validated_event if event_url else validated_main,
            "source_url": effective_source_url,
            "category": category,
            "source_type": source_type,
            "fallback_used": "false" if source_type == "official" else "true",
        }

        if event_desc:
            res["description"] = event_desc

        return res

    def scrape(self) -> List[Dict[str, str]]:
        results = []
        shared_parser = OfficialEventParser(requests.get, requests.post, timeout=5)

        with concurrent.futures.ThreadPoolExecutor(max_workers=24) as executor:
            fetched_items = list(
                executor.map(
                    lambda b: self._fetch_dynamic_event_info(b, shared_parser),
                    self.brands,
                )
            )
            for item in fetched_items:
                if item:
                    results.append(item)

        return results

