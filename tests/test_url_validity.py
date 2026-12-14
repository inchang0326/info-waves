import concurrent.futures
import socket
import urllib.parse
import pytest
import requests

from services.scraper_service import FallbackUrlManager, HybridOfficialScraper

# Browser-verified official domains whose edge WAF returns HTTP 403 to Python requests
# (verified HTTP 200 in real Chromium browser)
WAF_403_ALLOWED_HOSTS = {
    "www.oliveyoung.co.kr",
    "www.uniqlo.com",
    "www.musinsa.com",
}

# Browser-verified official hosts omitting intermediate TLS cert (browsers fetch via AIA)
SSL_AIA_ONLY_HOSTS = {
    "www.norangtongdak.co.kr",
    "norangtongdak.co.kr",
}


def test_all_brand_urls_non_404():
    """
    HybridOfficialScraper의 모든 브랜드 실효 클릭 URL(source_url 및 details)을
    병렬(ThreadPool) 검증합니다:
      1. DNS 해석 가능 & 루프백(127.0.0.1)/0.0.0.0 금지
      2. HTTP 4xx/5xx 및 연결/타임아웃 예외 금지 (WAF 403 / AIA-only 화이트리스트 제외)
      3. 로그인 벽(nidlogin), 파킹(공사중), Soft-404 본문 및 404 리다이렉트 금지
      4. 네이버 검색결과(search.naver.com) 랜딩 금지
    """
    scraper = HybridOfficialScraper()
    items = scraper.scrape()

    assert len(items) >= 90, f"Expected >= 90 active brands, got {len(items)}"

    headers = FallbackUrlManager.DEFAULT_HEADERS

    def check_item(item):
        target = item.get("target")
        urls_to_check = []
        src = item.get("source_url")
        det = item.get("details")
        if src:
            urls_to_check.append(("source_url", src))
        if det and det != src:
            urls_to_check.append(("details", det))
        if not urls_to_check:
            return target, "", "No URL"

        errors = []
        for field, url in urls_to_check:
            if not url.startswith(("http://", "https://")):
                errors.append((field, url, "Invalid scheme"))
                continue
            if "search.naver.com" in url:
                errors.append((field, url, "Naver search landing"))
                continue

            parsed = urllib.parse.urlparse(url)
            host = (parsed.hostname or "").lower()
            if not host:
                errors.append((field, url, "Missing hostname"))
                continue

            # 1. DNS & loopback validation (applies to ALL hosts including WAF/AIA)
            try:
                ip = socket.gethostbyname(host)
                if ip.startswith("127.") or ip == "0.0.0.0":
                    errors.append((field, url, f"Loopback/invalid IP: {ip}"))
                    continue
            except Exception as dns_err:
                errors.append((field, url, f"DNS error: {dns_err}"))
                continue

            if host in SSL_AIA_ONLY_HOSTS:
                continue

            # 2. HTTP status, redirect, login-wall, and Soft-404 body validation (with 1 retry on transient timeout)
            last_err = None
            for attempt in range(2):
                resp = None
                try:
                    resp = requests.get(url, headers=headers, timeout=10, stream=True, allow_redirects=True)
                    status = resp.status_code
                    if status == 403 and host in WAF_403_ALLOWED_HOSTS:
                        last_err = None
                        break
                    if status >= 400:
                        last_err = (field, url, f"HTTP {status} -> {resp.url}")
                        break

                    if FallbackUrlManager._is_bad_final_url(url, resp.url):
                        last_err = (field, url, f"Bad redirect/login wall -> {resp.url}")
                        break

                    chunks = []
                    total = 0
                    for chunk in resp.iter_content(chunk_size=4096):
                        if not chunk:
                            break
                        chunks.append(chunk)
                        total += len(chunk)
                        if total >= 16384:
                            break
                    enc = resp.encoding if (resp.encoding and resp.encoding.lower() not in ("iso-8859-1", "ascii")) else "utf-8"
                    snippet = b"".join(chunks).decode(enc, errors="ignore")
                    if FallbackUrlManager._is_soft_404_body(snippet):
                        last_err = (field, url, f"Soft-404 / parked body at {resp.url}")
                        break
                    last_err = None
                    break
                except requests.exceptions.Timeout as req_err:
                    last_err = (field, url, f"Request failed: {type(req_err).__name__}: {req_err}")
                    if attempt == 0:
                        continue
                except Exception as req_err:
                    last_err = (field, url, f"Request failed: {type(req_err).__name__}: {req_err}")
                    break
                finally:
                    if resp is not None:
                        try:
                            resp.close()
                        except Exception:
                            pass
            if last_err is not None:
                errors.append(last_err)

        if errors:
            return target, errors
        return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as executor:
        results = list(executor.map(check_item, items))

    broken = [r for r in results if r is not None]
    assert len(broken) == 0, f"Found broken/invalid brand landing URLs ({len(broken)}): {broken}"
