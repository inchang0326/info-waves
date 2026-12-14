from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from services.official_event_parser import (
    BRAND_CATALOG,
    KST,
    OfficialEventParser,
    _clean_event_title,
    _pick_best_candidate,
    extract_date_range,
    is_ended_marker,
    is_event_active,
    is_valid_consumer_event_title,
)
from services.scraper_service import (
    FallbackUrlManager,
    HybridOfficialScraper,
    _brand_matches_title,
    _clean_rss_description,
)
from services.ui_utils import generate_card_html, get_brand_logo


# =============================================================================
# 1. Temporal Freshness & Date Parsing Tests
# =============================================================================

def test_extract_date_range_various_korean_formats():
    ref = date(2026, 12, 14)

    # Full ISO/dot ranges
    assert extract_date_range("2026-12-01 ~ 2026-12-31", ref) == (date(2026, 12, 1), date(2026, 12, 31))
    assert extract_date_range("2026. 12. 11 - 2026. 12. 20", ref) == (date(2026, 12, 11), date(2026, 12, 20))
    # Short 2-digit years & year rollover
    assert extract_date_range("26.12.12 - 27.01.03", ref) == (date(2026, 12, 12), date(2027, 1, 3))
    # Full start + short end with weekday
    assert extract_date_range("2026.12.10 (Thu)-12.23 (Wed)", ref) == (date(2026, 12, 10), date(2026, 12, 23))
    # Short M/D ~ M/D crossing year boundary (Dec -> Jan)
    assert extract_date_range("12/8(화)~1/4(월)", ref) == (date(2026, 12, 8), date(2027, 1, 4))
    # Same-month M.D~D
    assert extract_date_range("12.1~31 삼성카드 할인", ref) == (date(2026, 12, 1), date(2026, 12, 31))
    # Korean deadline
    assert extract_date_range("~12월 18일까지 특가", ref) == (None, date(2026, 12, 18))
    # Past month hint
    assert extract_date_range("26년 11월 요아정 반갑데이!", ref) == (date(2026, 11, 1), date(2026, 11, 30))


def test_temporal_expiry_drops_past_events_dynamically():
    today_dec14 = date(2026, 12, 14)
    future_jan15 = date(2027, 1, 15)

    # Active on Dec 14, automatically expires on Jan 15
    assert is_event_active("겨울 할인 프로모션", "2026-12-01 ~ 2026-12-31", today_dec14) is True
    assert is_event_active("겨울 할인 프로모션", "2026-12-01 ~ 2026-12-31", future_jan15) is False

    # Ended yesterday (Dec 13) -> expired on Dec 14
    assert is_event_active("카카오페이 굿딜", "2026-12-07 ~ 2026-12-13", today_dec14) is False
    # Ends today (Dec 14) -> still active
    assert is_event_active("오늘 마감 특가", "2026-12-10 ~ 2026-12-14", today_dec14) is True
    # Explicit ended badges rejected even without dates
    assert is_event_active("행사종료 배달의민족 할인", "", today_dec14) is False
    assert is_event_active("마감 [프로모션] 굿딜", "", today_dec14) is False
    assert is_event_active("팬사인회 당첨자 발표", "", today_dec14) is False
    # Permanent '종료시까지' / '소진 시 까지' NOT falsely rejected as ended
    assert is_ended_marker("BEST메뉴 런치할인 2026/06/01 ~ 종료시까지") is False
    assert is_event_active("BEST메뉴 런치할인", "2026/06/01 ~ 종료시까지", today_dec14) is True
    assert is_event_active("키링 증정", "2026-12-09 ~ 소진 시 까지", today_dec14) is True


def test_pick_best_candidate_prioritizes_active_timebound_over_expired_and_2099():
    ref = date(2026, 12, 14)
    candidates = [
        {"title": "종료 배달의민족 할인", "date_text": "2026.12.07 ~ 2026.12.13", "detail_url": "https://ex.com/1"},
        {"title": "멤버십 쿠폰 사용 가이드", "date_text": "2025.09.29 ~ 2099.12.31", "detail_url": "https://ex.com/2"},
        {"title": "크리스마스 특별 2,000원 할인", "date_text": "2026.12.04 ~ 2026.12.27", "detail_url": "https://ex.com/3"},
    ]
    best = _pick_best_candidate(candidates, today=ref)
    assert best is not None
    assert "크리스마스 특별 2,000원 할인" in best["title"]
    assert "(~12/27)" in best["title"]
    assert best["detail_url"] == "https://ex.com/3"

    # When ALL candidates have expired in the future, returns None cleanly (evergreen fallback)
    expired_only = [
        {"title": "12월 한정 세일", "date_text": "2026.12.01 ~ 2026.12.31", "detail_url": "https://ex.com/4"},
    ]
    assert _pick_best_candidate(expired_only, today=date(2027, 2, 1)) is None


def test_rss_recency_window_and_newest_first_sorting():
    now_kst = datetime.now(KST)
    old_date = (now_kst - timedelta(days=25)).strftime("%a, %d %b %Y %H:%M:%S +0900")
    older_recent = (now_kst - timedelta(days=5)).strftime("%a, %d %b %Y %H:%M:%S +0900")
    newest_recent = (now_kst - timedelta(days=1)).strftime("%a, %d %b %Y %H:%M:%S +0900")

    rss_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
        <item>
            <title>버거킹, 25일 전 옛날 와퍼 할인 이벤트 - 연합뉴스</title>
            <pubDate>{old_date}</pubDate>
        </item>
        <item>
            <title>버거킹, 5일 전 프로모션 할인 - 뉴시스</title>
            <pubDate>{older_recent}</pubDate>
        </item>
        <item>
            <title>버거킹, 어제 시작한 최신 와퍼 특가 이벤트 - 매일경제</title>
            <pubDate>{newest_recent}</pubDate>
        </item>
    </channel></rss>"""

    with patch("services.scraper_service.requests.get") as mock_get:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = rss_xml
        mock_get.return_value = mock_resp

        scraper = HybridOfficialScraper()
        res = scraper._fetch_rss_event("버거킹", now_kst.date())
        assert "어제 시작한 최신 와퍼 특가 이벤트" in res["title"]


# =============================================================================
# 2. Brand Title Matching & Anti-Noise Filtering Tests
# =============================================================================

def test_brand_matches_title_word_boundary_and_anti_overshortening():
    # Word-boundary protection for ASCII short brand names
    assert _brand_matches_title("CU", "Focus on security updates") is False
    assert _brand_matches_title("CU", "CU 12월 1+1 이벤트") is True
    assert _brand_matches_title("KT 달달혜택", "Marketing tips for small business") is False
    assert _brand_matches_title("KT 달달혜택", "KT 주가 급등 및 배당 확대") is False
    assert _brand_matches_title("KT 달달혜택", "12월 KT 달달혜택 50% 할인") is True

    # No dangerous over-shortening to parent conglomerates
    assert _brand_matches_title("현대백화점", "현대자동차 연말 신차 할인 이벤트") is False
    assert _brand_matches_title("현대백화점", "더현대 서울 겨울 팝업 할인") is True
    assert _brand_matches_title("롯데백화점", "롯데자이언츠 팬 감사 이벤트") is False
    assert _brand_matches_title("롯데백화점", "롯데백화점 연말 블랙딜 세일") is True
    assert _brand_matches_title("신세계백화점", "신세계푸드 실적 발표") is False

    # Disambiguation guards
    assert _brand_matches_title("BBQ", "곤지암리조트 야외 BBQ 등 가족형 콘텐츠 확대") is False
    assert _brand_matches_title("BBQ", "BBQ 치킨, 연말 4,000원 할인 프로모션") is True
    assert _brand_matches_title("롯데월드", "아웃도어보잇, 잠실 롯데월드몰서 팝업") is False
    assert _brand_matches_title("롯데월드", "애니팡2, 롯데월드 제휴 이벤트 개시") is True

    # Roundup '外' guard
    assert _brand_matches_title("BHC", "배민 7000원 할인 쿠폰 제공 外 스타벅스·bhc") is False


def test_non_event_noise_articles_rejected():
    assert is_valid_consumer_event_title("무인양품, 가격 올린 뒤 '10% 할인'…정가보다 비싸", require_positive_keyword=True) is False
    assert is_valid_consumer_event_title("유니클로 감사제 할인 스카프…일본 정가보다 1만원 비싸", require_positive_keyword=True) is False
    assert is_valid_consumer_event_title("[분석] 올리브영 쇼핑백 가져오면 혜택…무신사 도발", require_positive_keyword=True) is False
    assert is_valid_consumer_event_title("이마트 영업이익 20% 급등…실적 컨센서스 상회", require_positive_keyword=True) is False
    assert is_valid_consumer_event_title("스타벅스 하반기 신입사원 공개 채용 진행", require_positive_keyword=True) is False
    assert is_valid_consumer_event_title("장충에 뜬다! GS칼텍스 배구단 홈경기 이벤트", require_positive_keyword=True) is False
    assert is_valid_consumer_event_title("스타벅스 겨울 프리퀀시 1+1 이벤트 진행", require_positive_keyword=True) is True


def test_clean_rss_description_prevents_press_concatenation():
    raw = '<a href="https://news.example.com/1">올리브영 연말 최대 70% 할인</a>&nbsp;&nbsp;<font color="#6f6f6f">뉴시스</font>'
    # Same as headline -> suppressed (empty string) and never leaks '뉴시스'
    cleaned_dup = _clean_rss_description(raw, "올리브영 연말 최대 70% 할인")
    assert "뉴시스" not in cleaned_dup
    assert cleaned_dup == ""

    # Distinct descriptive text -> preserved cleanly without publisher glued on
    raw_distinct = '<span>CU에서 12월 한 달간 1+1 득템 행사를 진행합니다.</span><font color="#6f6f6f">연합뉴스</font>'
    cleaned_ok = _clean_rss_description(raw_distinct, "CU 12월 행사")
    assert "연합뉴스" not in cleaned_ok
    assert "1+1 득템 행사" in cleaned_ok


# =============================================================================
# 3. FallbackUrlManager Soft-404, Login Wall & WAF Handling Tests
# =============================================================================

def test_fallback_url_manager_detects_soft_404_login_wall_and_root_redirect():
    fallback = "https://www.kyochon.com"

    # Soft-404 HTTP 200 body
    with patch("services.scraper_service.requests.get") as mock_get:
        resp = MagicMock()
        resp.status_code = 200
        resp.url = "https://www.kyochon.com/events/list"
        resp.encoding = "utf-8"
        resp.iter_content.return_value = [b"<title>\xec\x9a\x94\xec\xb2\xad\xed\x95\x98\xec\x8b\xa0 \xed\x8e\x98\xec\x9d\xb4\xec\xa7\x80\xeb\xa5\xbc \xec\xb0\xbe\xec\x9d\x84 \xec\x88\x98 \xec\x97\x86\xec\x8a\xb5\xeb\x8b\x88\xeb\x8b\xa4.</title>"]
        mock_get.return_value = resp

        resolved = FallbackUrlManager.resolve_valid_event_url(
            "https://www.kyochon.com/events/list", fallback, check_body=True
        )
        assert resolved == fallback

    # Login-wall redirect (Naver Pay)
    with patch("services.scraper_service.requests.head") as mock_head, \
         patch("services.scraper_service.requests.get") as mock_get:
        resp = MagicMock()
        resp.status_code = 200
        resp.url = "https://nid.naver.com/nidlogin.login?url=http%3A%2F%2Fpay.naver.com"
        mock_head.return_value = resp
        mock_get.return_value = resp

        resolved = FallbackUrlManager.resolve_valid_event_url(
            "https://pay.naver.com/pc/history", "https://pay.naver.com/benefit/payment/list"
        )
        assert resolved == "https://pay.naver.com/benefit/payment/list"

    # Misdirected bounce to root/store-finder
    with patch("services.scraper_service.requests.head") as mock_head, \
         patch("services.scraper_service.requests.get") as mock_get:
        resp = MagicMock()
        resp.status_code = 200
        resp.url = "https://mega-mgccoffee.com/store/find/"
        mock_head.return_value = resp
        mock_get.return_value = resp

        resolved = FallbackUrlManager.resolve_valid_event_url(
            "https://mega-mgccoffee.com/bbs/board.php?bo_table=event", "https://www.mega-mgccoffee.com"
        )
        assert resolved == "https://www.mega-mgccoffee.com"

    # Next.js dormant <script> NotFound template MUST NOT trigger Soft-404 false positive
    nextjs_ok = '<html><head><title>이벤트 | POPEYES</title></head><body><div>할인</div><script>self.__next_f.push(["요청하신 페이지를 찾을 수 없습니다."])</script></body></html>'
    assert FallbackUrlManager._is_soft_404_body(nextjs_ok) is False
    assert FallbackUrlManager._is_soft_404_body("<html><head><title>요청하신 페이지를 찾을 수 없습니다.</title></head></html>") is True

    # WAF 403 preserved when waf_tolerant=True
    with patch("services.scraper_service.requests.head") as mock_head:
        resp = MagicMock()
        resp.status_code = 403
        resp.url = "https://www.oliveyoung.co.kr/store/main/getEventList.do"
        mock_head.return_value = resp

        resolved = FallbackUrlManager.resolve_valid_event_url(
            "https://www.oliveyoung.co.kr/store/main/getEventList.do",
            "https://www.oliveyoung.co.kr",
            waf_tolerant=True,
        )
        assert resolved == "https://www.oliveyoung.co.kr/store/main/getEventList.do"

    # Overseas cloud IP geo-block/timeout preserves curated evergreen event_url when preserve_on_network_error=True,
    # while explicit HTTP 404 STILL falls back to main_url!
    with patch("services.scraper_service.requests.get", side_effect=TimeoutError("US IP geo-blocked")):
        resolved = FallbackUrlManager.resolve_valid_event_url(
            "https://cu.bgfretail.com/event/plus.do",
            "https://cu.bgfretail.com",
            check_body=True,
            preserve_on_network_error=True,
        )
        assert resolved == "https://cu.bgfretail.com/event/plus.do"

    with patch("services.scraper_service.requests.get") as mock_get:
        resp404 = MagicMock()
        resp404.status_code = 404
        resp404.url = "https://cu.bgfretail.com/event/removed.do"
        mock_get.return_value = resp404
        resolved = FallbackUrlManager.resolve_valid_event_url(
            "https://cu.bgfretail.com/event/removed.do",
            "https://cu.bgfretail.com",
            check_body=True,
            preserve_on_network_error=True,
        )
        assert resolved == "https://cu.bgfretail.com"


# =============================================================================
# 4. Catalog Integrity, Logos, Card Brand Visibility & No Truncation Tests
# =============================================================================

def test_brand_catalog_evergreen_and_no_dead_community_brands():
    assert len(BRAND_CATALOG) == 98
    categories = {b["category"] for b in BRAND_CATALOG}
    assert "핫딜 커뮤니티" not in categories

    with_event_url = [b for b in BRAND_CATALOG if b.get("event_url")]
    assert len(with_event_url) >= 85, f"Expected >=85 brands with evergreen event_url, got {len(with_event_url)}"

    # Ensure NO dead/parked/wrong domains remain in catalog
    bad_hosts = ("1000dak.co.kr", "yeokjeonhalmae.com", "modernhousemall.com", "topten10mall.com", "muji.kr", "pay.kakao.com")
    for b in BRAND_CATALOG:
        assert "title" not in b, f"Catalog must not hardcode seasonal title for {b['target']}"
        for field in ("main_url", "event_url"):
            u = b.get(field) or ""
            for bh in bad_hosts:
                assert bh not in u, f"Dead/wrong host {bh} still in {b['target']}.{field}"


def test_fixed_brand_logos_not_mismapped():
    # 이마트24 must NOT use E-Mart's emart.ssg.com favicon
    emart24_logo = get_brand_logo("이마트24")
    assert "emart.ssg.com" not in emart24_logo
    assert emart24_logo.startswith("data:image/svg+xml;base64,")

    # 탑텐 must NOT use dead topten10mall.com
    topten_logo = get_brand_logo("탑텐")
    assert "topten10mall.com" not in topten_logo
    assert topten_logo.startswith("data:image/svg+xml;base64,")

    # 파리크라상 must NOT steal 파리바게뜨's paris.co.kr logo
    pc_logo = get_brand_logo("파리크라상")
    assert "paris.co.kr" not in pc_logo
    assert pc_logo.startswith("data:image/svg+xml;base64,")

    # ABC마트 must use abcmart.a-rt.com, NOT unrelated abc.co.kr
    abc_logo = get_brand_logo("ABC마트")
    assert "abcmart.a-rt.com" in abc_logo
    assert "domain=abc.co.kr" not in abc_logo


def test_card_html_displays_brand_name_and_app_has_no_30_item_truncation():
    card = generate_card_html("이마트24", "12월 소문내기 이벤트 (~12/25)", "https://emart24.co.kr/event/8845")
    assert 'class="info-card-brand">이마트24</span>' in card
    assert "https://emart24.co.kr/event/8845" in card

    with open("app.py", "r", encoding="utf-8") as f:
        app_code = f.read()
    assert "items[:30]" not in app_code, "app.py must not truncate global deals to 30 items"
