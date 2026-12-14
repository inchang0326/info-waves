import html as html_lib
import json
import re
import socket
import threading
import urllib.parse
import warnings
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
from services.logger_utils import setup_logger

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

logger = setup_logger(__name__)

KST = timezone(timedelta(hours=9))

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def get_kst_today() -> date:
    """Returns today's calendar date in KST (UTC+9)."""
    return datetime.now(KST).date()


# =============================================================================
# Temporal Date Parsing & Consumer Event Filtering Engine
# =============================================================================

ENDED_BADGE_PATTERNS = (
    "행사종료",
    "종료된 이벤트",
    "종료 이벤트",
    "종료된 프로모션",
    "마감된 이벤트",
    "당첨자 발표",
    "당첨자발표",
    "선정자 발표",
    "수상자 발표",
    "성황리 마무리",
    "성황리에 마무리",
    "성공적 마무리",
    "성료",
    "막 내려",
)

NON_EVENT_TITLE_PATTERNS = (
    "개인정보처리방침",
    "개인정보 처리방침",
    "이용약관",
    "영양성분",
    "알레르기 유발",
    "열량 및 알레르기",
    "휴점일 안내",
    "정기휴무",
    "시스템 점검",
    "서비스 점검",
    "서버 점검",
    "채용",
    "공채",
    "인재채용",
    "가맹문의",
    "가맹점 모집",
    "창업 설명회",
    "임차문의",
    "주가",
    "실적",
    "영업이익",
    "매출액",
    "연매출",
    "상장",
    "공시",
    "배당",
    "목표가",
    "증권",
    "인수합병",
    "지분",
    "신용등급",
    "적자",
    "흑자",
    "대표이사",
    "인사발령",
    "파업",
    "노조",
    "소송",
    "고소",
    "고발",
    "과징금",
    "공정위",
    "불매",
    "논란",
    "사과문",
    "리콜",
    "식중독",
    "위생",
    "폐점",
    "폐업",
    "철수",
    "부도",
    "회생",
    "워크아웃",
    "압수수색",
    "검찰",
    "경찰",
    "화재",
    "사망",
    "구속",
    "국정감사",
    "국감",
    "갑질",
    "점주 협의회",
    "가맹점주",
    "예비창업자",
    # Negative pricing / competitor-attack / corporate-expansion / roundup / spam / sports noise
    "가격 올린",
    "정가보다",
    "꼼수",
    "눈속임",
    "바가지",
    "비싸",
    "도발",
    "대반격",
    "보고 있나",
    "견제",
    "겨냥",
    "갈아타",
    "추가 대응",
    "맞대결",
    "고객 잡기",
    "공세",
    "정면승부",
    "환승",
    "휴무일",
    "행운퀴즈",
    "퀴즈 정답",
    "정답…",
    "정답은",
    "토스플레이스",
    "사장님을 위한",
    "개점 이벤트",
    "창업 프로모션",
    "환송",
    "가발",
    "1인 미디어",
    "꿀조합",
    "시애틀",
    "오픈런",
    "당근엔",
    "eps",
    "1분기",
    "2분기",
    "3분기",
    "4분기",
    "예상 상회",
    "컨센서스",
    "가맹점 부담",
    "전액 분담",
    "비용 분담",
    "[분석]",
    "[단독]",
    "[사설]",
    "[칼럼]",
    "[유통단신]",
    "[식음료 단신]",
    "[단신]",
    "[이슈]",
    "[포착]",
    "[오늘의 특가]",
    "[이 주의",
    "[리테일",
    "출점",
    "호점",
    "개관",
    "성장 가속",
    "배구",
    "장충",
    "구단",
    "홈경기",
    "프로야구",
    "프로농구",
)

# Noise terms filtered only on third-party RSS news (not brand's own official event page)
RSS_ONLY_NOISE_PATTERNS = (
    "고향사랑기부",
    "후원",
    "기부",
    "매출",
    "상생",
    "거래외국환은행",
)

POSITIVE_EVENT_KEYWORDS = (
    "이벤트",
    "할인",
    "세일",
    "프로모션",
    "혜택",
    "쿠폰",
    "특가",
    "증정",
    "1+1",
    "2+1",
    "반값",
    "무료",
    "사은",
    "페스타",
    "기획전",
    "콜라보",
    "굿즈",
    "사전예약",
    "사전 예약",
    "적립",
    "캐시백",
    "팝업",
    "경품",
    "멤버십",
    "달달혜택",
    "t데이",
    "t day",
    "유플투쁠",
    "오픈 기념",
    "오픈 이벤트",
    "출시 기념",
    "행사",
    "선물",
    "할인가",
    "event",
    "sale",
    "deal",
    "promotion",
    "coupon",
    "gift",
    "holiday",
)

PERMANENT_MARKERS = (
    "상시",
    "소진 시",
    "소진시",
    "종료시까지",
    "종료 시까지",
    "별도 공지",
    "별도공지",
    "2099",
    "2999",
)


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        if year < 100:
            year += 2000
        if not (2000 <= year <= 2999):
            return None
        return date(year, month, day)
    except ValueError:
        return None


def is_ended_marker(text: str) -> bool:
    """Checks whether text carries explicit ended/closed/winner-announcement markers."""
    if not text:
        return False
    norm = " ".join(text.split())
    for pat in ENDED_BADGE_PATTERNS:
        if pat in norm:
            return True
    # Only treat standalone '종료'/'마감' as ended when used as a leading or trailing status badge
    # (never reject active phrases like '오늘 마감 특가', '마감 임박', '종료시까지', '소진 시 종료')
    stripped = re.sub(r"종료\s*시\s*까지|소진\s*시\s*종료|조기\s*종료|마감\s*임박|오늘\s*마감", "", norm).strip()
    if re.match(r"^(?:\[?\s*(?:종료|마감)\s*\]?)(?:\s|$)", stripped):
        return True
    if re.search(r"(?:^|\s)(?:\[?\s*(?:종료|마감)\s*\]?)$", stripped):
        return True
    return False


def is_valid_consumer_event_title(title: str, *, require_positive_keyword: bool = False) -> bool:
    """Filters out corporate/financial/controversy/HR/ended non-event headlines."""
    if not title:
        return False
    clean = " ".join(title.split()).strip()
    if len(clean) < 4:
        return False
    if is_ended_marker(clean):
        return False
    lower = clean.lower()
    for bad in NON_EVENT_TITLE_PATTERNS:
        if bad in lower:
            return False
    if require_positive_keyword:
        for bad in RSS_ONLY_NOISE_PATTERNS:
            if bad in lower:
                return False
        # Reject multi-brand hashtag roundups (e.g. '#배민 #뚜레쥬르 #정관장 #에잇세컨즈')
        if clean.count("#") >= 2:
            return False
        # Reject multi-brand '·' listicle roundups (3+ brands listed with middot)
        if clean.count("·") >= 3:
            return False
        # Reject head-to-head competitor comparison articles ('A vs B')
        if re.search(r"(?<![a-z])vs\.?(?![a-z])", lower):
            return False
        # Strip store-category nouns ('할인점', '할인마트', '홀세일') so they don't falsely satisfy '할인'/'세일'
        kw_target = re.sub(r"할인\s*(?:점|마트|매장)|홀세일", "", lower)
        if not any(kw in kw_target for kw in POSITIVE_EVENT_KEYWORDS):
            return False
    return True


def _infer_short_start_year(m1: int, ref: date) -> int:
    """Infers year for a yearless start month `m1` relative to KST `ref` across Dec/Jan boundaries."""
    if ref.month <= 2 and m1 >= 10:
        return ref.year - 1
    if ref.month >= 11 and m1 <= 2:
        return ref.year + 1
    return ref.year


def extract_date_range(text: str, today: Optional[date] = None) -> Tuple[Optional[date], Optional[date]]:
    """
    Dynamically extracts (start_date, end_date) from Korean/standard date strings.
    Supports:
      - 2026.12.01 ~ 2026.12.31 / 2026-12-01 - 2026-12-31 / 2026/12/01 ~ 2026/12/31 / 20261201 ~ 20261231
      - 2026.12.10 (Thu) - 12.23 (Wed) / 2026.12.01 ~ 12.31
      - 26.12.14 ~ 26.12.20 / 26.12.12 - 27.01.03
      - 12월 7~11일 / 12월 1일 ~ 12월 31일 / 2026년 12월 1일 ~ 1월 5일
      - 12/8(화)~1/4(월) / 12.1~31 / 12.01~12.31
      - ~ 2026.12.31 / ~12월 31일까지 / 12월 31일까지 / ~12/31
      - 26년 6-7월 / 26년 10~12월 / 26년 11월
    """
    if not text:
        return None, None
    ref = today or get_kst_today()
    s = re.sub(r"\([월화수목금토일A-Za-z]{1,3}\)", "", text)
    s = re.sub(r"\s+", " ", s)

    # 0. Compact YYYYMMDD ~ YYYYMMDD (e.g. Burger King / Lotte World JSON APIs)
    m = re.search(r"(?<!\d)(20\d{2})(\d{2})(\d{2})\s*[~\-–]\s*(20\d{2})(\d{2})(\d{2})(?!\d)", s)
    if m:
        y1, m1, d1, y2, m2, d2 = map(int, m.groups())
        sd = _safe_date(y1, m1, d1)
        ed = _safe_date(y2, m2, d2)
        if sd or ed:
            return sd, ed

    # 1. Full YYYY.MM.DD ~ YYYY.MM.DD (or YY.MM.DD ~ YY.MM.DD)
    m = re.search(
        r"(?<!\d)(\d{2,4})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})\s*[~\-–]\s*"
        r"(\d{2,4})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})(?!\d)",
        s,
    )
    if m:
        y1, m1, d1, y2, m2, d2 = map(int, m.groups())
        if (y1 >= 2000 or 20 <= y1 <= 99) and (y2 >= 2000 or 20 <= y2 <= 99):
            sd = _safe_date(y1, m1, d1)
            ed = _safe_date(y2, m2, d2)
            if sd or ed:
                return sd, ed

    # 2. Full start YYYY.MM.DD ~ short end MM.DD
    m = re.search(
        r"(?<!\d)(20\d{2})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})\s*[~\-–]\s*"
        r"(\d{1,2})\s*[.\-/]\s*(\d{1,2})(?!\d)",
        s,
    )
    if m:
        y1, m1, d1, m2, d2 = map(int, m.groups())
        sd = _safe_date(y1, m1, d1)
        y2 = y1 + 1 if (m2 < m1) else y1
        ed = _safe_date(y2, m2, d2)
        if sd or ed:
            return sd, ed

    # 2b. Korean month-day range: (YYYY년)? M월 D(일)? ~ (YYYY년)? (M월)? D일
    #     e.g. '12월 7~11일', '12월 1일 ~ 12월 10일', '2026년 12월 20일 ~ 2027년 1월 5일'
    m = re.search(
        r"(?:(?<!\d)(20\d{2}|2\d)\s*년\s*)?(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일?\s*[~\-–]\s*"
        r"(?:(20\d{2}|2\d)\s*년\s*)?(?:(\d{1,2})\s*월\s*)?(\d{1,2})\s*일",
        s,
    )
    if m:
        y1_s, m1_s, d1_s, y2_s, m2_s, d2_s = m.groups()
        m1, d1, d2 = int(m1_s), int(d1_s), int(d2_s)
        m2 = int(m2_s) if m2_s else m1
        if 1 <= m1 <= 12 and 1 <= d1 <= 31 and 1 <= m2 <= 12 and 1 <= d2 <= 31:
            if y1_s:
                y1 = int(y1_s)
                if y1 < 100:
                    y1 += 2000
            else:
                y1 = _infer_short_start_year(m1, ref)
            if y2_s:
                y2 = int(y2_s)
                if y2 < 100:
                    y2 += 2000
            else:
                y2 = y1 + 1 if (m2 < m1) else y1
            sd = _safe_date(y1, m1, d1)
            ed = _safe_date(y2, m2, d2)
            if sd and ed:
                return sd, ed

    # 3. Short M/D ~ M/D or M.D ~ M.D (e.g. 12/8~1/4, 12/1~12/25, 1/5~1/20)
    m = re.search(
        r"(?<!\d)(\d{1,2})\s*[./]\s*(\d{1,2})\s*[~\-–]\s*(\d{1,2})\s*[./]\s*(\d{1,2})(?!\d)",
        s,
    )
    if m:
        m1, d1, m2, d2 = map(int, m.groups())
        if 1 <= m1 <= 12 and 1 <= d1 <= 31 and 1 <= m2 <= 12 and 1 <= d2 <= 31:
            y1 = _infer_short_start_year(m1, ref)
            y2 = y1 + 1 if m2 < m1 else y1
            sd = _safe_date(y1, m1, d1)
            ed = _safe_date(y2, m2, d2)
            if sd and ed:
                return sd, ed

    # 4. Same-month M.D~D (e.g. 12.1~31)
    m = re.search(r"(?<!\d)(\d{1,2})\s*[./]\s*(\d{1,2})\s*[~\-–]\s*(\d{1,2})(?!\d|[./])", s)
    if m:
        m1, d1, d2 = map(int, m.groups())
        if 1 <= m1 <= 12 and 1 <= d1 <= 31 and d1 <= d2 <= 31:
            y1 = _infer_short_start_year(m1, ref)
            sd = _safe_date(y1, m1, d1)
            ed = _safe_date(y1, m1, d2)
            if sd and ed:
                return sd, ed

    # 5. Open-ended start: YYYY.MM.DD ~ (with no end date)
    m = re.search(r"(?<!\d)(20\d{2})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})\s*[~\-–]\s*(?:$|[^0-9])", s)
    if m:
        y1, m1, d1 = map(int, m.groups())
        sd = _safe_date(y1, m1, d1)
        if sd:
            return sd, None

    # 6. Explicit deadline: ~ 2026.12.31 or 2026년 12월 31일까지 or ~12월 18일 or ~12/18
    m = re.search(r"(?:~|까지)\s*(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})", s)
    if not m:
        m = re.search(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?\s*(?:까지|마감)", s)
    if m:
        y2, m2, d2 = map(int, m.groups())
        ed = _safe_date(y2, m2, d2)
        if ed:
            return None, ed

    m = re.search(r"(?:~\s*)?(\d{1,2})\s*월\s*(\d{1,2})\s*일\s*(?:까지|마감)", s)
    if m:
        m2, d2 = map(int, m.groups())
        y2 = _infer_short_start_year(m2, ref)
        ed = _safe_date(y2, m2, d2)
        if ed:
            return None, ed

    m = re.search(r"~\s*(\d{1,2})\s*[./]\s*(\d{1,2})(?!\d|[./])", s)
    if m:
        m2, d2 = map(int, m.groups())
        if 1 <= m2 <= 12 and 1 <= d2 <= 31:
            y2 = _infer_short_start_year(m2, ref)
            ed = _safe_date(y2, m2, d2)
            if ed:
                return None, ed

    # 7. Year + month or month-range hint: '26년 6-7월', '26년 10~12월', '26년 11월', '2026년 10월'
    m = re.search(
        r"(?<!\d)(20\d{2}|2\d)\s*년\s*(\d{1,2})(?:\s*[~\-–]\s*(\d{1,2}))?\s*월(?!\s*\d{1,2}\s*일)",
        s,
    )
    if m:
        yy = int(m.group(1))
        m1 = int(m.group(2))
        m2 = int(m.group(3)) if m.group(3) else m1
        if yy < 100:
            yy += 2000
        if 1 <= m1 <= 12 and 1 <= m2 <= 12:
            y2 = yy + 1 if m2 < m1 else yy
            next_m = date(y2 + (1 if m2 == 12 else 0), 1 if m2 == 12 else m2 + 1, 1)
            ed = next_m - timedelta(days=1)
            return date(yy, m1, 1), ed

    return None, None


def is_event_active(title: str, date_text: str = "", today: Optional[date] = None) -> bool:
    """
    Returns True iff the event is currently active (not ended/expired as of today KST).
    """
    ref = today or get_kst_today()
    combined = f"{title} {date_text}".strip()
    if is_ended_marker(combined):
        return False

    # Check date range from explicit date_text, and ALSO check title if date_text had no end date
    sd, ed = extract_date_range(date_text, ref) if date_text else (None, None)
    if ed is None and title:
        t_sd, t_ed = extract_date_range(title, ref)
        if t_ed is not None:
            sd = sd or t_sd
            ed = t_ed
        elif sd is None:
            sd = t_sd

    if ed is not None:
        if ed.year >= 2090:
            return True
        if ed < ref:
            return False

    # Permanent marker check when no past end date
    if any(p in combined for p in PERMANENT_MARKERS):
        return True

    return True


def format_period_suffix(start_dt: Optional[date], end_dt: Optional[date]) -> str:
    """Formats a concise human-readable period tag like '(~12/31)' for active time-bound promos."""
    if end_dt is None or end_dt.year >= 2090:
        return ""
    if start_dt and end_dt and (end_dt - start_dt).days > 180:
        return ""
    return f" (~{end_dt.month}/{end_dt.day})"


def _clean_event_title(raw: str, max_len: int = 80) -> str:
    """Normalizes whitespace, strips redundant dates/status badges from scraped event titles."""
    if not raw:
        return ""
    t = html_lib.unescape(raw)
    t = re.sub(r"\s+", " ", t).strip()
    # Strip leading stacked badges (e.g. 'D-17 프로모션 ...', 'EVENT ...')
    t = re.sub(r"^(?:(?:진행중|D-\d+|프로모션|공지|EVENT)\s+)+", "", t)
    # Strip full or spaced date ranges (YYYY. MM. DD ~ YYYY. MM. DD, YY.MM.DD ~ YY.MM.DD)
    t = re.sub(
        r"\s*(?:이벤트\s*기간\s*:?\s*|기간\s*:?\s*)?"
        r"(?:20)?\d{2}\s*[.\-/]\s*\d{1,2}\s*[.\-/]\s*\d{1,2}(?:\s*\([월화수목금토일A-Za-z]+\))?\s*[~\-–]\s*"
        r"(?:(?:20)?\d{2}\s*[.\-/]\s*)?\d{1,2}\s*[.\-/]\s*\d{1,2}(?:\s*\([월화수목금토일A-Za-z]+\))?",
        "",
        t,
    )
    # Strip short M/D(화)~M/D(목) date ranges already converted into period suffix
    t = re.sub(
        r"\s*\d{1,2}/\d{1,2}(?:\([월화수목금토일]\))?\s*[~\-–]\s*\d{1,2}/\d{1,2}(?:\([월화수목금토일]\))?",
        "",
        t,
    )
    t = re.sub(r"\s*(?:20)?\d{2}\s*[.\-/]\s*\d{1,2}\s*[.\-/]\s*\d{1,2}\s*[~\-–]\s*(?:소진\s*시\s*까지|종료\s*시\s*까지|상시)?", "", t)
    t = re.sub(r"\s+\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2})?$", "", t)
    t = t.strip(" -|·:")
    # Strip trailing boilerplate / view counts / banner tags (run after date & punctuation stripping)
    t = re.sub(
        r"(?:\s*(?:상세\s*바로가기|상세보기|자세히\s*보기|더보기|진행중|판매중|이벤트\s*배너|HIT\s*:\s*\d+|조회\s*[\d,]+))+\s*$",
        "",
        t,
    )
    t = re.sub(r"\s+", " ", t).strip(" -|·:")
    if len(t) > max_len:
        t = t[: max_len - 1].rstrip() + "…"
    return t


def _pick_best_candidate(
    candidates: List[Dict[str, Any]], today: Optional[date] = None
) -> Optional[Dict[str, Any]]:
    """
    Selects the best currently-active event from a list of parsed official candidates:
      1. Drops ended/expired/non-event candidates dynamically using KST today.
      2. Prefers currently running time-bound events (start <= today <= end < 2090)
         over evergreen/2099 notices and far-future events.
      3. Formats title with concise period suffix and builds a clean summary if multiple events exist.
    """
    ref = today or get_kst_today()
    active: List[Tuple[int, Dict[str, Any]]] = []
    seen_titles = set()

    for idx, c in enumerate(candidates):
        raw_title = (c.get("title") or "").strip()
        date_text = (c.get("date_text") or "").strip()
        if not raw_title:
            continue
        if not is_event_active(raw_title, date_text, ref):
            continue
        cleaned = _clean_event_title(raw_title)
        if not is_valid_consumer_event_title(cleaned):
            continue
        key = cleaned.lower()
        if key in seen_titles:
            continue
        seen_titles.add(key)

        sd, ed = extract_date_range(date_text or raw_title, ref)
        if sd is None and ed is None:
            sd, ed = extract_date_range(raw_title, ref)

        # Priority score (lower is better):
        # 0: currently active time-bound event (start <= today <= end, duration <= 180d)
        # 1: active event with end date (or no date)
        # 2: starting soon (within 7 days)
        # 3: permanent / 2099 / guide
        if ed and ed.year < 2090:
            if sd and sd > ref:
                prio = 2 if (sd - ref).days <= 14 else 4
            elif sd and (ed - sd).days > 180:
                prio = 3
            else:
                prio = 0
        else:
            if any(p in (raw_title + " " + date_text) for p in PERMANENT_MARKERS):
                prio = 3
            else:
                prio = 1

        # Slight boost for explicit discount/promo keywords over plain notices
        promo_boost = 0 if any(k in cleaned.lower() for k in ("할인", "세일", "쿠폰", "1+1", "2+1", "증정", "무료", "특가", "이벤트", "프로모션", "혜택", "콜라보", "사전예약", "적립")) else 1
        period = format_period_suffix(sd, ed)
        if period and ed and f"{ed.month}월 {ed.day}일" in cleaned:
            period = ""
        active.append((prio * 10 + promo_boost, idx, {
            "title": f"{cleaned}{period}",
            "clean_title": cleaned,
            "detail_url": c.get("detail_url") or "",
            "period": period.strip(),
        }))

    if not active:
        return None

    active.sort(key=lambda x: (x[0], x[1]))
    best = active[0][2]

    # Build concise multi-event description only if >=2 active events exist
    if len(active) >= 2:
        second = active[1][2]["title"]
        best["summary"] = f"{best['title']} 외 진행중 ({second})"
    else:
        best["summary"] = best["title"]

    return best


# =============================================================================
# Verified Evergreen Official Brand Catalog (98 Active Brands)
# Never hardcode seasonal event titles or one-off detail URLs here!
# =============================================================================

BRAND_CATALOG: List[Dict[str, Any]] = [
    # 편의점 혜택 (4)
    {
        "target": "CU",
        "main_url": "https://cu.bgfretail.com",
        "event_url": "https://cu.bgfretail.com/event/plus.do",
        "category": "편의점 혜택",
        "parser": "cu",
    },
    {
        "target": "GS25",
        "main_url": "https://www.gsretail.com/brand/gs25",
        "event_url": "https://www.gsretail.com/brand/gs25",
        "category": "편의점 혜택",
    },
    {
        "target": "세븐일레븐",
        "main_url": "https://www.7-eleven.co.kr",
        "event_url": "https://www.7-eleven.co.kr/event/eventList.asp",
        "category": "편의점 혜택",
        "parser": "seven_eleven",
    },
    {
        "target": "이마트24",
        "main_url": "https://emart24.co.kr",
        "event_url": "https://emart24.co.kr/event/ing",
        "category": "편의점 혜택",
        "parser": "emart24",
    },
    # 패스트푸드 (6)
    {
        "target": "버거킹",
        "main_url": "https://www.burgerking.co.kr",
        "event_url": "https://www.burgerking.co.kr/event/ongoing",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "burgerking",
    },
    {
        "target": "롯데리아",
        "main_url": "https://www.lotteeatz.com/brand/ria",
        "event_url": "https://www.lotteeatz.com/event/main",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "lotteeatz_ria",
    },
    {
        "target": "맘스터치",
        "main_url": "https://momstouch.co.kr",
        "event_url": "https://momstouch.co.kr/promotion/list.php",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "momstouch",
    },
    {
        "target": "KFC",
        "main_url": "https://www.kfckorea.com",
        "event_url": "https://www.kfckorea.com/promotion/promotionList/A801",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "kfc",
    },
    {
        "target": "맥도날드",
        "main_url": "https://www.mcdonalds.co.kr",
        "event_url": "https://www.mcdonalds.co.kr/kor/promotion/list",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "mcdonalds",
    },
    {
        "target": "파파이스",
        "main_url": "https://popeyes.co.kr",
        "event_url": "https://popeyes.co.kr/event",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "popeyes",
    },
    # 피자 (4)
    {
        "target": "도미노피자",
        "main_url": "https://web.dominos.co.kr",
        "event_url": "https://web.dominos.co.kr/event/list?gubun=E0200",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "dominos",
    },
    {
        "target": "파파존스",
        "main_url": "https://pji.co.kr",
        "event_url": "https://pji.co.kr/event/ongoing",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "papajohns",
    },
    {
        "target": "피자헛",
        "main_url": "https://www.pizzahut.co.kr",
        "event_url": "https://www.pizzahut.co.kr/cs/event",
        "category": "외식/패스트푸드 및 피자/치킨",
    },
    {
        "target": "노모어피자",
        "main_url": "https://nomorepizza.co.kr",
        "event_url": "https://nomorepizza.co.kr/news",
        "category": "외식/패스트푸드 및 피자/치킨",
    },
    # 치킨 (8)
    {
        "target": "교촌치킨",
        "main_url": "https://www.kyochon.com",
        "event_url": "https://www.kyochon.com/event/ing.asp",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "kyochon",
    },
    {
        "target": "BBQ",
        "main_url": "https://bbq.co.kr",
        "event_url": "https://bbq.co.kr/events",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "bbq",
    },
    {
        "target": "BHC",
        "main_url": "https://www.bhc.co.kr",
        "event_url": "https://www.bhc.co.kr/event/currentEvent",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "bhc",
    },
    {
        "target": "푸라닭",
        "main_url": "https://www.puradakchicken.com",
        "event_url": "https://www.puradakchicken.com/news/event.asp",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "puradak",
    },
    {
        "target": "가마치통닭",
        "main_url": "https://www.gamachi.co.kr",
        "event_url": "https://www.gamachi.co.kr/b/event",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "gamachi",
    },
    {
        "target": "자담치킨",
        "main_url": "https://www.ejadam.co.kr",
        "event_url": "https://www.ejadam.co.kr/bbs/board.php?bo_table=event",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "jadam",
    },
    {
        "target": "굽네치킨",
        "main_url": "https://www.goobne.co.kr",
        "event_url": "https://www.goobne.co.kr/brd/event/list_p",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "goobne",
    },
    {
        "target": "천년닭강정",
        "main_url": "https://xn--939a81hppb979bqff.com",
        "category": "외식/패스트푸드 및 피자/치킨",
    },
    # 베이커리 / 디저트 (4)
    {
        "target": "파리바게뜨",
        "main_url": "https://www.paris.co.kr",
        "event_url": "https://www.paris.co.kr/promotion/",
        "category": "카페 및 베이커리/디저트",
        "parser": "paris_baguette",
    },
    {
        "target": "뚜레쥬르",
        "main_url": "https://www.tlj.co.kr",
        "event_url": "https://www.tlj.co.kr/community/event_tpl/list.asp",
        "category": "카페 및 베이커리/디저트",
        "parser": "tous_les_jours",
    },
    {
        "target": "파리크라상",
        "main_url": "https://www.pariscroissant.co.kr",
        "event_url": "https://www.pariscroissant.co.kr/board/gallery/list.html?board_no=8",
        "category": "카페 및 베이커리/디저트",
        "parser": "paris_croissant",
    },
    {
        "target": "배스킨라빈스",
        "main_url": "https://www.baskinrobbins.co.kr",
        "event_url": "https://www.baskinrobbins.co.kr/play/event/list.php",
        "category": "카페 및 베이커리/디저트",
        "parser": "baskin_robbins",
    },
    # 카페 프랜차이즈 (9)
    {
        "target": "스타벅스",
        "main_url": "https://www.starbucks.co.kr",
        "event_url": "https://www.starbucks.co.kr/whats_new/campaign_list.do",
        "category": "카페 및 베이커리/디저트",
        "parser": "starbucks",
    },
    {
        "target": "메가커피",
        "main_url": "https://www.mega-mgccoffee.com",
        "event_url": "https://www.mega-mgccoffee.com/bbs/?bbs_category=3",
        "category": "카페 및 베이커리/디저트",
        "parser": "mega_coffee",
    },
    {
        "target": "컴포즈커피",
        "main_url": "https://composecoffee.com",
        "event_url": "https://composecoffee.com/event",
        "category": "카페 및 베이커리/디저트",
        "parser": "compose_coffee",
    },
    {
        "target": "빽다방",
        "main_url": "https://paikdabang.com",
        "event_url": "https://paikdabang.com/news/?page_type=event",
        "category": "카페 및 베이커리/디저트",
        "parser": "paikdabang",
    },
    {
        "target": "이디야커피",
        "main_url": "https://www.ediya.com",
        "event_url": "https://www.ediya.com/contents/event.html",
        "category": "카페 및 베이커리/디저트",
        "parser": "ediya",
    },
    {
        "target": "우지커피",
        "main_url": "https://oozycoffee.com",
        "event_url": "https://oozycoffee.com/Notice",
        "category": "카페 및 베이커리/디저트",
    },
    {
        "target": "엔제리너스",
        "main_url": "https://www.lotteeatz.com/brand/angel",
        "event_url": "https://www.lotteeatz.com/event/main",
        "category": "카페 및 베이커리/디저트",
        "parser": "lotteeatz_angel",
    },
    {
        "target": "매머드커피",
        "main_url": "https://www.mmthcoffee.com",
        "event_url": "https://www.mmthcoffee.com/sub/notice/list.html",
        "category": "카페 및 베이커리/디저트",
        "parser": "mammoth",
    },
    {
        "target": "투썸플레이스",
        "main_url": "https://www.twosome.co.kr",
        "event_url": "https://www.twosome.co.kr/co/annoList.do",
        "category": "카페 및 베이커리/디저트",
    },
    # H&B 스토어 (2)
    {
        "target": "올리브영",
        "main_url": "https://www.oliveyoung.co.kr",
        "event_url": "https://www.oliveyoung.co.kr/store/main/getEventList.do",
        "category": "H&B 스토어",
        "waf_protected": True,
    },
    {
        "target": "다이소",
        "main_url": "https://www.daisomall.co.kr",
        "event_url": "https://www.daisomall.co.kr/ev/evc/SCR_EVC_0001",
        "category": "H&B 스토어",
    },
    # 대형마트 / 아울렛 / 백화점 (11)
    {
        "target": "이마트",
        "main_url": "https://store.emart.com",
        "event_url": "https://store.emart.com/news/event/progress_list.do",
        "category": "대형마트 통합",
        "parser": "emart",
    },
    {
        "target": "홈플러스",
        "main_url": "https://mfront.homeplus.co.kr",
        "event_url": "https://mfront.homeplus.co.kr/benefits",
        "category": "대형마트 통합",
    },
    {
        "target": "이마트 트레이더스",
        "main_url": "https://www.traders.co.kr",
        "event_url": "https://www.traders.co.kr/mall/online.html",
        "category": "대형마트 통합",
    },
    {
        "target": "코스트코",
        "main_url": "https://www.costco.co.kr",
        "event_url": "https://www.costco.co.kr/events",
        "category": "대형마트 통합",
    },
    {
        "target": "스타필드",
        "main_url": "https://www.starfield.co.kr",
        "category": "백화점 및 프리미엄 아울렛",
    },
    {
        "target": "현대백화점",
        "main_url": "https://www.ehyundai.com",
        "event_url": "https://hi.thehyundai.com/promotion",
        "category": "백화점 및 프리미엄 아울렛",
    },
    {
        "target": "롯데백화점",
        "main_url": "https://www.lotteshopping.com/main",
        "event_url": "https://www.lotteshopping.com/shopnow/cntsList",
        "category": "백화점 및 프리미엄 아울렛",
        "parser": "lotte_dept",
    },
    {
        "target": "신세계백화점",
        "main_url": "https://www.shinsegae.com",
        "event_url": "https://www.shinsegae.com/shopping/event/list.do",
        "category": "백화점 및 프리미엄 아울렛",
        "parser": "shinsegae_dept",
    },
    {
        "target": "롯데프리미엄아울렛",
        "main_url": "https://www.lotteshopping.com/main",
        "event_url": "https://www.lotteshopping.com/shopnow/cntsList?cstrCd=0339",
        "category": "백화점 및 프리미엄 아울렛",
    },
    {
        "target": "신세계사이먼프리미엄아울렛",
        "main_url": "https://www.premiumoutlets.co.kr",
        "event_url": "https://app.premiumoutlets.co.kr/rpage/shopping-info/event/01",
        "category": "백화점 및 프리미엄 아울렛",
    },
    {
        "target": "현대프리미엄아울렛",
        "main_url": "https://www.ehyundai.com/newPortal/outlet/main.do",
        "event_url": "https://www.ehyundai.com/newPortal/outlet/main.do",
        "category": "백화점 및 프리미엄 아울렛",
    },
    # 의류 / 영화관 / 테마파크 (7)
    {
        "target": "유니클로",
        "main_url": "https://www.uniqlo.com/kr/ko/",
        "event_url": "https://www.uniqlo.com/kr/ko/special-feature/cp/store/event",
        "category": "여가 및 쇼핑 혜택",
        "waf_protected": True,
    },
    {
        "target": "탑텐",
        "main_url": "https://www.goodwearmall.com",
        "event_url": "https://display.goodwearmall.com/event/list",
        "category": "여가 및 쇼핑 혜택",
        "parser": "topten",
    },
    {
        "target": "메가박스",
        "main_url": "https://www.megabox.co.kr",
        "event_url": "https://www.megabox.co.kr/event",
        "category": "영화관 및 문화/테마파크",
        "parser": "megabox",
    },
    {
        "target": "CGV",
        "main_url": "https://cgv.co.kr",
        "event_url": "https://cgv.co.kr/evt/discountInformation",
        "category": "영화관 및 문화/테마파크",
    },
    {
        "target": "롯데시네마",
        "main_url": "https://www.lottecinema.co.kr",
        "event_url": "https://www.lottecinema.co.kr/NLCHS/Event",
        "category": "영화관 및 문화/테마파크",
    },
    {
        "target": "롯데월드",
        "main_url": "https://adventure.lotteworld.com",
        "event_url": "https://adventure.lotteworld.com/price/benefit",
        "category": "영화관 및 문화/테마파크",
        "parser": "lotteworld",
    },
    {
        "target": "에버랜드",
        "main_url": "https://www.everland.com/everland/home/main",
        "event_url": "https://www.everland.com/everland/event",
        "category": "영화관 및 문화/테마파크",
    },
    # 통신사 / 금융 (6)
    {
        "target": "SKT T데이",
        "main_url": "https://sktmembership.tworld.co.kr/mps/pc-bff/sktmembership/main.do",
        "event_url": "https://sktmembership.tworld.co.kr/mps/pc-bff/program/tday.do",
        "category": "통신사 멤버십 혜택",
        "parser": "skt_tday",
    },
    {
        "target": "KT 달달혜택",
        "main_url": "https://membership.kt.com",
        "event_url": "https://membership.kt.com/discount/benefit/DaldalBenefit.do",
        "category": "통신사 멤버십 혜택",
    },
    {
        "target": "유플투쁠",
        "main_url": "https://www.lguplus.com/benefit-membership",
        "event_url": "https://www.lguplus.com/benefit-plus",
        "category": "통신사 멤버십 혜택",
        "parser": "uplus",
    },
    {
        "target": "토스",
        "main_url": "https://toss.im",
        "category": "금융 및 앱테크",
    },
    {
        "target": "네이버페이",
        "main_url": "https://pay.naver.com/benefit/payment/list?firstCategory=ONLINE",
        "event_url": "https://pay.naver.com/benefit/payment/list?firstCategory=ONLINE",
        "category": "금융 및 앱테크",
        "parser": "naverpay",
    },
    {
        "target": "카카오페이",
        "main_url": "https://www.kakaopay.com",
        "category": "금융 및 앱테크",
    },
    # 신규 검증 브랜드 — 외식 (14)
    {
        "target": "서브웨이",
        "main_url": "https://www.subway.co.kr",
        "event_url": "https://www.subway.co.kr/eventList",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "subway",
    },
    {
        "target": "노브랜드버거",
        "main_url": "https://www.shinsegaefood.com/nobrandburger/",
        "event_url": "https://www.shinsegaefood.com/nobrandburger/event_list/event_list.sf",
        "category": "외식/패스트푸드 및 피자/치킨",
    },
    {
        "target": "프랭크버거",
        "main_url": "https://www.frankburger.co.kr",
        "event_url": "https://frankburger.co.kr/board/index.php?board=event_01",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "frankburger",
    },
    {
        "target": "60계치킨",
        "main_url": "https://www.60chicken.co.kr",
        "event_url": "https://www.60chicken.co.kr/bbs/board.php?bo_table=event02",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "sixty_chicken",
    },
    {
        "target": "노랑통닭",
        "main_url": "https://www.norangtongdak.co.kr",
        "event_url": "https://www.norangtongdak.co.kr/community/event_list.html",
        "category": "외식/패스트푸드 및 피자/치킨",
        "ssl_aia_only": True,
    },
    {
        "target": "피자알볼로",
        "main_url": "https://app.pizzaalvolo.co.kr",
        "event_url": "https://app.pizzaalvolo.co.kr/event",
        "category": "외식/패스트푸드 및 피자/치킨",
    },
    {
        "target": "7번가피자",
        "main_url": "https://7thpizza.com",
        "event_url": "https://www.7thpizza.com/sub/promotion/list.php",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "seventh_pizza",
    },
    {
        "target": "동대문엽기떡볶이",
        "main_url": "https://www.yupdduk.com",
        "event_url": "https://www.yupdduk.com/sub/event/yup-event",
        "category": "외식/패스트푸드 및 피자/치킨",
    },
    {
        "target": "한솥도시락",
        "main_url": "https://www.hsd.co.kr",
        "event_url": "https://www.hsd.co.kr/event/event_list",
        "category": "외식/패스트푸드 및 피자/치킨",
    },
    {
        "target": "역전할머니맥주",
        "main_url": "https://yeokjeonfnc.com",
        "event_url": "https://yeokjeonfnc.com/community",
        "category": "외식/패스트푸드 및 피자/치킨",
    },
    {
        "target": "본죽",
        "main_url": "https://www.bonif.co.kr",
        "event_url": "https://www.bonif.co.kr/event/list",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "bonjuk",
    },
    {
        "target": "신전떡볶이",
        "main_url": "https://www.sinjeon.co.kr",
        "category": "외식/패스트푸드 및 피자/치킨",
    },
    {
        "target": "홍콩반점0410",
        "main_url": "https://www.theborn.co.kr/theborn_brand/%ED%99%8D%EC%BD%A9%EB%B0%98%EC%A0%902/",
        "event_url": "https://www.theborn.co.kr/theborn-notice/news/",
        "category": "외식/패스트푸드 및 피자/치킨",
    },
    {
        "target": "원할머니보쌈",
        "main_url": "https://wonandone.co.kr/bossam/",
        "event_url": "https://wonandone.co.kr/bossam/event.asp",
        "category": "외식/패스트푸드 및 피자/치킨",
        "parser": "wonhalmae",
    },
    # 신규 검증 브랜드 — 카페/디저트 (9)
    {
        "target": "더벤티",
        "main_url": "https://www.theventi.co.kr",
        "event_url": "https://www.theventi.co.kr/new2022/news/event.html",
        "category": "카페 및 베이커리/디저트",
        "parser": "theventi",
    },
    {
        "target": "공차",
        "main_url": "https://www.gong-cha.co.kr",
        "event_url": "https://www.gong-cha.co.kr/brand/content/eventlist",
        "category": "카페 및 베이커리/디저트",
        "parser": "gongcha",
    },
    {
        "target": "할리스",
        "main_url": "https://www.hollys.co.kr",
        "event_url": "https://www.hollys.co.kr/news/event/list.do",
        "category": "카페 및 베이커리/디저트",
        "parser": "hollys",
    },
    {
        "target": "던킨",
        "main_url": "https://www.dunkindonuts.co.kr",
        "event_url": "https://www.dunkindonuts.co.kr/event?flag=A",
        "category": "카페 및 베이커리/디저트",
        "parser": "dunkin",
    },
    {
        "target": "크리스피크림도넛",
        "main_url": "https://www.lotteeatz.com/brand/kkd",
        "event_url": "https://www.lotteeatz.com/event/main",
        "category": "카페 및 베이커리/디저트",
        "parser": "lotteeatz_kkd",
    },
    {
        "target": "요아정",
        "main_url": "https://www.yoajung.co.kr",
        "event_url": "https://yoajung.co.kr/bbs/board.php?bo_table=main_events",
        "category": "카페 및 베이커리/디저트",
        "parser": "yoajung",
    },
    {
        "target": "설빙",
        "main_url": "https://sulbing.com",
        "event_url": "https://sapp.sulbing.com/event",
        "category": "카페 및 베이커리/디저트",
        "parser": "sulbing",
    },
    {
        "target": "폴바셋",
        "main_url": "https://www.baristapaulbassett.co.kr",
        "event_url": "https://www.baristapaulbassett.co.kr/whatsNews/event/List.pb",
        "category": "카페 및 베이커리/디저트",
        "parser": "paul_bassett",
    },
    {
        "target": "아티제",
        "main_url": "https://www.cafeartisee.com",
        "event_url": "https://www.cafeartisee.com/news/event/",
        "category": "카페 및 베이커리/디저트",
    },
    # 신규 검증 브랜드 — 대형마트 / 쇼핑 (11)
    {
        "target": "롯데마트",
        "main_url": "https://lottemartzetta.com",
        "event_url": "https://lottemartzetta.com/promotions",
        "category": "대형마트 통합",
    },
    {
        "target": "GS더프레시",
        "main_url": "https://www.gsretail.com/brand/gsthefresh",
        "event_url": "https://www.gsretail.com/brand/gsthefresh",
        "category": "대형마트 통합",
    },
    {
        "target": "이마트에브리데이",
        "main_url": "https://store.emart.com",
        "event_url": "https://store.emart.com/news/event/progress_list.do",
        "category": "대형마트 통합",
    },
    {
        "target": "무인양품",
        "main_url": "https://mujikorea.co.kr",
        "event_url": "https://mujikorea.co.kr/plan/list",
        "category": "여가 및 쇼핑 혜택",
        "parser": "muji",
    },
    {
        "target": "모던하우스",
        "main_url": "https://www.mhmall.co.kr",
        "event_url": "https://www.mhmall.co.kr/shop/page.html?id=2",
        "category": "여가 및 쇼핑 혜택",
        "parser": "modern_house",
    },
    {
        "target": "아트박스",
        "main_url": "https://www.poom.co.kr",
        "event_url": "https://www.poom.co.kr/event/initEventMain.action",
        "category": "여가 및 쇼핑 혜택",
        "parser": "artbox",
    },
    {
        "target": "스파오",
        "main_url": "https://www.spao.com",
        "event_url": "https://www.spao.com/h/member-benefit",
        "category": "여가 및 쇼핑 혜택",
    },
    {
        "target": "ABC마트",
        "main_url": "https://abcmart.a-rt.com",
        "event_url": "https://abcmart.a-rt.com/promotion/event/main",
        "category": "여가 및 쇼핑 혜택",
    },
    {
        "target": "무신사스탠다드",
        "main_url": "https://www.musinsa.com/brand/musinsastandard",
        "event_url": "https://www.musinsa.com/brand/musinsastandard",
        "category": "여가 및 쇼핑 혜택",
        "waf_protected": True,
    },
    {
        "target": "쏘카",
        "main_url": "https://www.socar.kr",
        "event_url": "https://www.socar.kr/benefit",
        "category": "여가 및 쇼핑 혜택",
        "parser": "socar",
    },
    {
        "target": "GS칼텍스",
        "main_url": "https://www.gscenergyplus.com",
        "event_url": "https://www.gscenergyplus.com/energyplus/event",
        "category": "여가 및 쇼핑 혜택",
    },
    # 팝업스토어 & 전시/행사 (3)
    {
        "target": "팝플리 (POPPLY)",
        "main_url": "https://popply.co.kr",
        "event_url": "https://popply.co.kr/popup",
        "category": "팝업스토어 & 전시/행사",
        "parser": "popply",
    },
    {
        "target": "팝가 (POPGA)",
        "main_url": "https://popga.co.kr",
        "event_url": "https://popga.co.kr/event",
        "category": "팝업스토어 & 전시/행사",
        "parser": "popga",
    },
    {
        "target": "헤이팝 (heyPOP)",
        "main_url": "https://heypop.kr",
        "event_url": "https://heypop.kr/n/?c=POP-UP",
        "category": "팝업스토어 & 전시/행사",
        "parser": "heypop",
    },
]


# =============================================================================
# Direct Official Brand Event Parsers
# =============================================================================

def _is_dns_error(exc: BaseException) -> bool:
    """Walks an exception chain to determine whether it represents a DNS resolution error (NXDOMAIN/gaierror)."""
    seen = set()
    cur: Optional[BaseException] = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, socket.gaierror):
            return True
        name = type(cur).__name__
        if "NameResolutionError" in name or "gaierror" in name:
            return True
        msg = str(cur).lower()
        if any(m in msg for m in ("nameresolutionerror", "nodename nor servname", "getaddrinfo failed", "name or service not known")):
            return True
        cur = getattr(cur, "__cause__", None) or getattr(cur, "__context__", None)
        if cur is None and getattr(exc, "args", None):
            for arg in exc.args:
                if isinstance(arg, BaseException) and id(arg) not in seen:
                    cur = arg
                    break
    return False


def _normalize_detail_url(url: str) -> str:
    """Normalizes default :443 port, strips trailing '&', and percent-encodes non-ASCII path segments."""
    u = re.sub(r"^(https://[^/]+):443/", r"\1/", url).rstrip("&")
    parsed = urllib.parse.urlsplit(u)
    safe_path = urllib.parse.quote(urllib.parse.unquote(parsed.path), safe="/:@!$&'()*+,;=-._~%")
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, safe_path, parsed.query, parsed.fragment))


class OfficialEventParser:
    """
    Fetches and parses live ongoing events directly from verified evergreen
    official brand event pages/APIs with dynamic KST-date freshness filtering.
    """

    def __init__(self, http_get: Callable, http_post: Callable, timeout: int = 5):
        self._get = http_get
        self._post = http_post
        self._timeout = timeout
        self._shared_lock = threading.Lock()
        self._shared_cache: Dict[str, Any] = {}
        self._url_status: Dict[str, str] = {}

    def get_url_status(self, url: str) -> Optional[str]:
        with self._shared_lock:
            return self._url_status.get(url)

    def _record_url_status(self, url: str, status: str) -> None:
        with self._shared_lock:
            self._url_status[url] = status

    def _fetch_text(self, url: str, *, method: str = "GET", data: Optional[dict] = None, extra_headers: Optional[dict] = None) -> Tuple[int, str, str]:
        headers = dict(DEFAULT_HEADERS)
        if extra_headers:
            headers.update(extra_headers)
        try:
            if method == "POST":
                resp = self._post(url, headers=headers, data=data, timeout=self._timeout)
            else:
                resp = self._get(url, headers=headers, timeout=self._timeout)
        except Exception as exc:
            self._record_url_status(url, "dns_error" if _is_dns_error(exc) else "network_error")
            raise
        status = getattr(resp, "status_code", 0)
        if status >= 400:
            self._record_url_status(url, f"http_{status}")
            return status, getattr(resp, "url", url), ""
        self._record_url_status(url, "ok")
        enc = getattr(resp, "encoding", None)
        if isinstance(enc, str) and enc.lower() in ("iso-8859-1", "ascii"):
            app_enc = getattr(resp, "apparent_encoding", None)
            if isinstance(app_enc, str) and app_enc:
                resp.encoding = app_enc
        text = getattr(resp, "text", "") or ""
        final_url = getattr(resp, "url", url)
        if not isinstance(final_url, str) or not final_url.startswith("http"):
            final_url = url
        return status, final_url, text

    def fetch_official_event(self, brand_info: Dict[str, Any], today: Optional[date] = None) -> Optional[Dict[str, str]]:
        """
        Attempts to extract a live ongoing official event for `brand_info`.
        Returns None if parser is absent, site DOM changed, network failed, or 0 active events today.
        """
        parser_name = brand_info.get("parser")
        if not parser_name:
            return None
        fn = getattr(self, f"_parse_{parser_name}", None)
        if fn is None:
            return None
        ref = today or get_kst_today()
        try:
            candidates = fn(brand_info, ref)
            if not candidates:
                return None
            best = _pick_best_candidate(candidates, today=ref)
            if not best:
                return None
            detail_url = best.get("detail_url") or brand_info.get("event_url") or brand_info.get("main_url")
            if not isinstance(detail_url, str) or not detail_url.startswith(("http://", "https://")):
                detail_url = brand_info.get("event_url") or brand_info.get("main_url")
            detail_url = _normalize_detail_url(detail_url)
            return {
                "title": best["title"],
                "detail_url": detail_url,
                "description": best.get("summary", best["title"]),
                "source_type": "official",
            }
        except Exception as e:
            logger.debug(f"Official parser [{parser_name}] failed for {brand_info.get('target')}: {e}")
            return None

    # --- Shared Lotte Eatz parser (롯데리아 / 엔제리너스 / 크리스피크림도넛) ---

    def _get_lotteeatz_items(self) -> List[Dict[str, str]]:
        with self._shared_lock:
            if "lotteeatz" in self._shared_cache:
                return self._shared_cache["lotteeatz"]
        _, final_url, text = self._fetch_text("https://www.lotteeatz.com/event/main")
        parsed: List[Dict[str, str]] = []
        if text:
            soup = BeautifulSoup(text, "html.parser")
            for li in soup.select("li.grid-item"):
                txt = " ".join(li.get_text(" ", strip=True).split())
                a = li.find("a", href=True)
                href = urllib.parse.urljoin(final_url, a["href"]) if a else final_url
                if txt and len(txt) >= 6:
                    parsed.append({"raw": txt, "href": href})
        with self._shared_lock:
            self._shared_cache["lotteeatz"] = parsed
        return parsed

    def _parse_lotteeatz_for(self, brand_tokens: Tuple[str, ...]) -> List[Dict[str, str]]:
        all_items = self._get_lotteeatz_items()
        brand_hits: List[Dict[str, str]] = []
        shared_hits: List[Dict[str, str]] = []
        for it in all_items:
            raw = it["raw"]
            if any(tok in raw for tok in brand_tokens):
                # Strip leading brand label duplication if repeated
                cleaned = raw
                for tok in brand_tokens:
                    if cleaned.startswith(tok + " "):
                        cleaned = cleaned[len(tok):].strip()
                brand_hits.append({"title": cleaned, "date_text": raw, "detail_url": it["href"]})
            elif "LOTTE EATZ" in raw or "잇츠" in raw:
                shared_hits.append({"title": raw.replace("LOTTE EATZ ", "", 1), "date_text": raw, "detail_url": it["href"]})
        return brand_hits if brand_hits else shared_hits

    def _parse_lotteeatz_ria(self, b, ref):
        return self._parse_lotteeatz_for(("롯데리아",))

    def _parse_lotteeatz_angel(self, b, ref):
        return self._parse_lotteeatz_for(("엔제리너스",))

    def _parse_lotteeatz_kkd(self, b, ref):
        return self._parse_lotteeatz_for(("크리스피크림 도넛", "크리스피크림도넛", "크리스피크림"))

    # --- Convenience Stores ---

    def _parse_cu(self, b, ref):
        _, _, text = self._fetch_text(
            "https://cu.bgfretail.com/event/plusAjax.do",
            method="POST",
            data={"pageIndex": 1, "listType": 1, "searchCondition": ""},
        )
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        names = []
        for el in soup.select(".prod_text .name p, li.prod_list .name p"):
            n = " ".join(el.get_text(" ", strip=True).split())
            # Strip CU's manufacturer prefix like '코카)' or '웅진)' to avoid unbalanced parens
            n = re.sub(r"^[^()\s]{1,10}\)\s*", "", n).strip()
            if n and n not in names:
                names.append(n)
            if len(names) >= 2:
                break
        if not names:
            return []
        month_label = f"{ref.month}월"
        return [{
            "title": f"{month_label} 1+1·2+1 행사상품 진행중 ({', '.join(names)} 등)",
            "date_text": "",
            "detail_url": "https://cu.bgfretail.com/event/plus.do",
        }]

    def _parse_seven_eleven(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='fncGoView']"):
            m = re.search(r"fncGoView\(['\"](\d+)['\"]", a.get("href", ""))
            if not m:
                continue
            seq = m.group(1)
            li = a.find_parent("li") or a.parent
            img = (li.find("img", alt=True) if li else None) or a.find("img", alt=True)
            title = (img["alt"].strip() if img and img.get("alt") else "") or a.get_text(" ", strip=True)
            if not title or title == "자세히보기":
                continue
            date_txt = " ".join(li.get_text(" ", strip=True).split()) if li else ""
            out.append({
                "title": title,
                "date_text": date_txt,
                "detail_url": f"https://www.7-eleven.co.kr/event/eventView.asp?seqNo={seq}",
            })
        return out

    def _parse_emart24(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("div.eventList a[href*='/event/'], a[href^='/event/']"):
            href = a.get("href", "")
            if not re.search(r"/event/\d+", href):
                continue
            full_txt = " ".join(a.get_text(" ", strip=True).split())
            if not full_txt:
                continue
            out.append({
                "title": full_txt,
                "date_text": full_txt,
                "detail_url": urllib.parse.urljoin(final_url, href),
            })
        return out

    # --- Fast Food / Pizza / Chicken / Dining ---

    def _parse_momstouch(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='go_view']"):
            m = re.search(r"go_view\(['\"]?(\d+)['\"]?\)", a.get("href", ""))
            txt = " ".join(a.get_text(" ", strip=True).split())
            if not txt:
                continue
            detail = f"https://momstouch.co.kr/promotion/view.php?idx={m.group(1)}" if m else final_url
            out.append({"title": txt, "date_text": txt, "detail_url": detail})
        return out

    def _parse_kfc(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='/promotion/promotionList/detail/']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if not txt:
                continue
            out.append({
                "title": txt,
                "date_text": txt,
                "detail_url": urllib.parse.urljoin(final_url, a["href"]),
            })
        return out

    def _parse_popeyes(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("div._evtList a[href*='/event/'], a[href^='/event/']"):
            href = a.get("href", "")
            if not re.search(r"/event/\d+", href):
                continue
            # Prefer heading inside card so body blurb isn't glued
            h = a.find(["h2", "h3", "h4", "strong", "p"])
            txt = " ".join((h.get_text(" ", strip=True) if h else a.get_text(" ", strip=True)).split())
            if len(txt) > 55 and "!" in txt[:55]:
                txt = txt[: txt.index("!") + 1].strip()
            if txt:
                out.append({
                    "title": txt,
                    "date_text": a.get_text(" ", strip=True),
                    "detail_url": urllib.parse.urljoin(final_url, href),
                })
        return out

    def _parse_dominos(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='goViewHtml'], a[href*='viewHtml']"):
            href = a.get("href", "")
            img = a.find("img", alt=True)
            title = img["alt"].strip() if img and img.get("alt") else a.get_text(" ", strip=True)
            if not title or "맛있게 즐기는 방법" in title:
                continue
            m = re.search(r"goViewHtml\(['\"][^'\"]*['\"],\s*['\"](\d+)['\"]", href)
            if m:
                detail = f"https://web.dominos.co.kr/event/viewHtml?seq={m.group(1)}&gubun=E0200"
            elif href.startswith("/"):
                detail = urllib.parse.urljoin(final_url, href)
            else:
                detail = final_url
            out.append({"title": title, "date_text": "", "detail_url": detail})
        return out

    def _parse_kyochon(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='ing_view.asp']"):
            href = a.get("href", "")
            li = a.find_parent("li") or a.parent
            img = a.find("img", alt=True)
            title = (img["alt"].strip() if img and img.get("alt") else "") or a.get_text(" ", strip=True)
            if not title:
                continue
            date_txt = " ".join(li.get_text(" ", strip=True).split()) if li else ""
            out.append({
                "title": title,
                "date_text": date_txt,
                "detail_url": urllib.parse.urljoin(final_url, href),
            })
        return out

    def _parse_puradak(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='mode=view']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if not txt:
                continue
            out.append({
                "title": txt,
                "date_text": txt,
                "detail_url": urllib.parse.urljoin(final_url, a["href"]),
            })
        return out

    def _parse_gamachi(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for li in soup.select("li, .gall_li, .item"):
            a = li.find("a", href=re.compile(r"/b/event/\d+"))
            if not a:
                continue
            txt = " ".join(li.get_text(" ", strip=True).split())
            h3 = li.find(["h3", "h4", ".subject"])
            title = " ".join(h3.get_text(" ", strip=True).split()) if h3 else txt
            out.append({
                "title": title,
                "date_text": txt,
                "detail_url": urllib.parse.urljoin(final_url, a["href"]),
            })
        return out

    def _parse_jadam(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='bo_table=event'][href*='wr_id=']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if len(txt) < 6 or "점주님" in txt:
                continue
            out.append({
                "title": txt,
                "date_text": txt,
                "detail_url": urllib.parse.urljoin(final_url, a["href"]),
            })
        return out

    def _parse_goobne(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("li.list a[href*='/brd/event/view_p']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if txt:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out

    def _parse_subway(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for li in soup.select(".event_list_wrapper li, .event_list li, ul li"):
            txt = " ".join(li.get_text(" ", strip=True).split())
            if not re.search(r"202\d\.\d{2}\.\d{2}", txt) or len(txt) > 120:
                continue
            out.append({"title": txt, "date_text": txt, "detail_url": final_url})
        return out

    def _parse_frankburger(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='board=event_01'][href*='type=view']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if len(txt) >= 6:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out

    def _parse_sixty_chicken(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("li.gall_text_href a[href*='wr_id='], a[href*='bo_table=event02'][href*='wr_id=']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if len(txt) >= 6:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out

    def _parse_seventh_pizza(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='goView(']"):
            m = re.search(r"goView\(['\"]?(\d+)['\"]?\)", a.get("href", ""))
            txt = " ".join(a.get_text(" ", strip=True).split())
            if not txt:
                continue
            detail = f"https://www.7thpizza.com/sub/promotion/view.php?promotionSeq={m.group(1)}" if m else final_url
            out.append({"title": txt, "date_text": txt, "detail_url": detail})
        return out

    def _parse_wonhalmae(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for li in soup.select("li, .event_list > div"):
            a = li.find("a", href=re.compile(r"event_view\.asp"))
            if not a:
                continue
            txt = " ".join(li.get_text(" ", strip=True).split())
            if len(txt) > 180:
                continue
            out.append({
                "title": txt,
                "date_text": txt,
                "detail_url": urllib.parse.urljoin(final_url, a["href"]),
            })
        return out

    # --- Cafe / Bakery / Dessert ---

    def _parse_paris_baguette(self, b, ref):
        _, _, text = self._fetch_text("https://www.paris.co.kr/wp-json/wp/v2/promotion?per_page=8")
        if not text:
            return []
        data = json.loads(text.lstrip("\ufeff"))
        if not isinstance(data, list):
            return []
        out = []
        for row in data:
            if not isinstance(row, dict):
                continue
            title = (row.get("title") or {}).get("rendered", "")
            link = row.get("link") or b["event_url"]
            if title:
                out.append({"title": title, "date_text": title, "detail_url": link})
        return out

    def _parse_tous_les_jours(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("li.item_wrap a[href*='view.asp'], a[href*='eventkey=']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if txt:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out

    def _parse_paris_croissant(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for li in soup.select("li.xans-record-"):
            a = li.find("a", href=re.compile(r"/article/"))
            if not a:
                continue
            txt = " ".join(li.get_text(" ", strip=True).split())
            if txt:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out

    def _parse_baskin_robbins(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("li.card-list__item a[href*='view.php']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if txt:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out

    def _parse_starbucks(self, b, ref):
        _, _, text = self._fetch_text(
            "https://www.starbucks.co.kr/whats_new/getIngList.do",
            method="POST",
            data={"MENU_CD": "all"},
        )
        if not text:
            return []
        data = json.loads(text)
        rows = data.get("list") if isinstance(data, dict) else []
        out = []
        for r in (rows or [])[:15]:
            title = (r.get("title") or "").strip()
            seq = str(r.get("pro_SEQ") or "").strip()
            sd = (r.get("start_DT") or "").strip()
            ed = (r.get("end_DT") or "").strip()
            date_txt = f"{sd} ~ {ed}".strip(" ~")
            detail = (
                f"https://www.starbucks.co.kr/whats_new/campaign_view.do?pro_seq={seq}"
                if seq
                else b["event_url"]
            )
            if title:
                out.append({"title": title, "date_text": date_txt, "detail_url": detail})
        return out

    def _parse_mega_coffee(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='detail/?']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            txt = re.sub(r"\s*메가MGC커피\s*$", "", txt).strip()
            if len(txt) < 6:
                continue
            out.append({
                "title": txt,
                "date_text": txt,
                "detail_url": urllib.parse.urljoin(final_url, a["href"]),
            })
        return out

    def _parse_compose_coffee(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for li in soup.select("li.webzine_h_style2, .board_list li"):
            a = li.find("a", href=re.compile(r"/event/\d+"))
            if not a:
                continue
            txt = " ".join(a.get_text(" ", strip=True).split())
            if txt:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out

    def _parse_paikdabang(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for tr in soup.select("table tr, .board_wrap li"):
            a = tr.find("a", href=re.compile(r"/post_news/"))
            if not a:
                continue
            txt = " ".join(a.get_text(" ", strip=True).split())
            if txt:
                out.append({
                    "title": txt,
                    "date_text": tr.get_text(" ", strip=True),
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out

    def _parse_ediya(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for dt in soup.select("dl dt a[href*='bbs_section=view'], a[href*='bbs_section=view']"):
            txt = " ".join(dt.get_text(" ", strip=True).split())
            if len(txt) < 4:
                continue
            dl = dt.find_parent("dl")
            date_txt = " ".join(dl.get_text(" ", strip=True).split()) if dl else ""
            out.append({
                "title": txt,
                "date_text": date_txt,
                "detail_url": urllib.parse.urljoin(final_url, dt["href"]),
            })
        return out

    def _parse_mammoth(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("td a[href*='goView(']"):
            m = re.search(r"goView\((\d+)\)", a.get("href", ""))
            txt = " ".join(a.get_text(" ", strip=True).split())
            if not txt:
                continue
            detail = f"https://www.mmthcoffee.com/sub/notice/view.html?noticeSeq={m.group(1)}" if m else final_url
            out.append({"title": txt, "date_text": txt, "detail_url": detail})
        return out

    def _parse_theventi(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='bmain=view']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if len(txt) >= 6:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out

    def _parse_gongcha(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("div.text-a a[href*='eventdetail'], a[href*='eventdetail']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if len(txt) >= 5:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out

    def _parse_hollys(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for dl in soup.select("dl"):
            txt = " ".join(dl.get_text(" ", strip=True).split())
            if "기간" not in txt or len(txt) > 180:
                continue
            dt = dl.find("dt")
            title = " ".join(dt.get_text(" ", strip=True).split()) if dt else txt
            # Clean leading category tag
            title = re.sub(r"^(?:멤버십\s*이벤트|매장\s*이벤트|온라인\s*이벤트|이벤트)\s+", "", title)
            out.append({"title": title, "date_text": txt, "detail_url": final_url})
        return out

    def _parse_dunkin(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='/event/view?id=']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if txt:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out

    def _parse_yoajung(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("div.bo_tit a[href*='wr_id=']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if txt:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out

    def _parse_paul_bassett(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='View.pb?eventSeq=']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if len(txt) >= 5:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out

    # --- Mart / Dept / Shopping / Cinema / Telecom / Popups ---

    def _parse_emart(self, b, ref):
        _, _, text = self._fetch_text(
            "https://store.emart.com/news/event/evenList.do",
            method="POST",
            data={"page": 1, "eventStatus": "ing"},
            extra_headers={"X-Requested-With": "XMLHttpRequest"},
        )
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for li in soup.select("li.each"):
            img = li.find("img", alt=True)
            full_txt = " ".join(li.get_text(" ", strip=True).split())
            title = (img["alt"].strip() if img and img.get("alt") else "") or full_txt.split("펼쳐 보기")[0].strip()
            if title and title != "-":
                out.append({"title": title, "date_text": full_txt, "detail_url": b["event_url"]})
        return out

    def _parse_shinsegae_dept(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='view.do?eventSeq=']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if len(txt) >= 5:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out

    def _parse_lotte_dept(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for el in soup.select(".tit, .title, h3, h4"):
            txt = " ".join(el.get_text(" ", strip=True).split())
            if 6 <= len(txt) <= 75 and not any(skip in txt for skip in ("지점안내", "쇼핑 하이라이트", "고객서비스", "백화점 아울렛", "APP 소개")):
                out.append({"title": txt, "date_text": txt, "detail_url": final_url})
            if len(out) >= 6:
                break
        return out

    def _parse_megabox(self, b, ref):
        _, _, text = self._fetch_text(
            "https://www.megabox.co.kr/on/oh/ohe/Event/eventMngDiv.do",
            method="POST",
            data={
                "currentPage": 1,
                "recordCountPerPage": 8,
                "eventStatCd": "ONG",
                "eventTitle": "",
                "eventDivCd": "CED03",
            },
            extra_headers={"X-Requested-With": "XMLHttpRequest"},
        )
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for li in soup.select("li"):
            txt = " ".join(li.get_text(" ", strip=True).split())
            if len(txt) >= 6:
                out.append({"title": txt, "date_text": txt, "detail_url": b["event_url"]})
        return out

    def _parse_skt_tday(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        deals = []
        for el in soup.select("h2, h3, h4, .tit, .title, strong, p"):
            t = " ".join(el.get_text(" ", strip=True).split())
            if any(k in t for k in ("할인", "증정", "쿠폰", "무료")) and 8 <= len(t) <= 55:
                if not any(bad in t for bad in ("쿠폰 등록", "다운로드", "유의사항", "안내", "멤버십 포인트", "개인정보")):
                    if t not in deals:
                        deals.append(t)
            if len(deals) >= 3:
                break
        if not deals:
            return []
        month_label = f"{ref.month}월 T데이 혜택"
        return [{
            "title": f"{month_label}: {', '.join(deals[:2])}",
            "date_text": "",
            "detail_url": final_url,
        }]

    def _parse_topten(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        topten_hits = []
        mall_hits = []
        for card in soup.select(".marketspot, .spot-item"):
            a = card.find("a", href=True)
            h3 = card.find(["h3", "h4", ".spot-title"])
            sub = card.find(class_="spot-sub-text")
            title = " ".join(h3.get_text(" ", strip=True).split()) if h3 else ""
            date_txt = " ".join(sub.get_text(" ", strip=True).split()) if sub else ""
            if not title:
                continue
            entry = {
                "title": title,
                "date_text": date_txt,
                "detail_url": urllib.parse.urljoin(final_url, a["href"]) if a else final_url,
            }
            full = " ".join(card.get_text(" ", strip=True).split())
            if any(k in full.upper() for k in ("탑텐", "TOPTEN")):
                topten_hits.append(entry)
            elif any(k in full.upper() for k in ("HOLIDAY", "홀리데이", "굿웨어", "전 브랜드", "멤버십", "세일")):
                mall_hits.append(entry)
        # Prefer time-bound TOPTEN events first, then time-bound mall events, then evergreen TOPTEN guides
        return topten_hits + mall_hits

    def _parse_muji(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='/plan/view/']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if 5 <= len(txt) <= 80 and txt not in ("커뮤니티 예약", "카탈로그"):
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        if not out:
            for el in soup.select("h2, h3, h4"):
                txt = " ".join(el.get_text(" ", strip=True).split())
                if 6 <= len(txt) <= 65 and not any(skip in txt for skip in ("기획전", "카테고리", "무인양품", "고객센터", "공지사항", "커뮤니티")):
                    out.append({"title": f"기획전: {txt}", "date_text": "", "detail_url": final_url})
                if len(out) >= 4:
                    break
        return out

    def _parse_modern_house(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for dt_el in soup.select(".eventDate"):
            parent = dt_el.parent
            if not parent:
                continue
            a = parent.find("a", href=True)
            txt = " ".join(parent.get_text(" ", strip=True).split())
            if txt:
                out.append({
                    "title": txt,
                    "date_text": dt_el.get_text(" ", strip=True),
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]) if a else final_url,
                })
        return out

    def _parse_artbox(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='EVENTDETAIL']"):
            m = re.search(r"event_no\s*:\s*['\"]([A-Z0-9]+)['\"]", a.get("href", ""))
            txt = " ".join(a.get_text(" ", strip=True).split())
            if not txt:
                continue
            detail = (
                f"https://www.poom.co.kr/event/initEventDetail.action?event_no={m.group(1)}"
                if m
                else final_url
            )
            out.append({"title": txt, "date_text": txt, "detail_url": detail})
        return out

    def _parse_socar(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        # 1. Nationwide event coupons in Next.js RSC payload: list_name / list_time / list_comment
        nationwide = []
        for m in re.finditer(
            r'\\"list_name\\":\\"([^\\"]{4,70})\\",\\"list_time\\":\\"([^\\"]{0,45})\\"(?:,\\"list_comment\\":\\"([^\\"]{0,75})\\")?',
            text,
        ):
            name = m.group(1).strip()
            period = (m.group(2) or "").strip()
            comment = (m.group(3) or "").strip()
            title = f"{name} - {comment}" if (comment and comment not in name and len(name) < 30) else name
            nationwide.append({
                "title": title,
                "date_text": period,
                "detail_url": final_url,
            })
        # 2. Fallback to regional affiliate coupons: activate_start_at / activate_end_at / title_comment
        regional = []
        for m in re.finditer(
            r'\\"activate_start_at\\":\\"(\d{4}-\d{2}-\d{2})[^\\"]*\\",\\"activate_end_at\\":\\"(\d{4}-\d{2}-\d{2})[^\\"]*\\".{0,250}?\\"title_comment\\":\\"([^\\"]{4,75})\\"',
            text,
        ):
            start_s, end_s, title = m.group(1), m.group(2), m.group(3)
            regional.append({
                "title": title,
                "date_text": f"{start_s} ~ {end_s}",
                "detail_url": final_url,
            })
        return nationwide + regional

    # --- Newly Added Direct Official JSON/HTML API Parsers ---

    def _parse_burgerking(self, b, ref):
        bk_msg = json.dumps({
            "header": {
                "result": True,
                "error_code": "",
                "error_text": "",
                "info_text": "",
                "message_version": "",
                "login_session_id": "",
                "trcode": "BKR0608",
                "cd_call_chnn": "01",
            },
            "body": {"cdTypeEvent": "00", "page": "1", "pageCount": "20", "tpStatusEvent": "C"},
        })
        _, _, text = self._fetch_text(
            "https://www.burgerking.co.kr/burgerking/BKR0608.json",
            method="POST",
            data={"message": bk_msg},
            extra_headers={"Accept": "application/json", "Referer": b["event_url"]},
        )
        if not text:
            return []
        data = json.loads(text)
        rows = (data.get("body") or {}).get("eventList") or []
        # Sort newest start date first so current limited-time promos beat older ongoing launches
        rows = sorted(rows, key=lambda r: str(r.get("dtStart") or ""), reverse=True)
        out = []
        for r in rows[:15]:
            title = " ".join(str(r.get("eventTitle") or "").split())
            sd = str(r.get("dtStart") or "").strip()
            ed = str(r.get("dtEnd") or "").strip()
            if not title:
                continue
            out.append({
                "title": title,
                "date_text": f"{sd} ~ {ed}".strip(" ~"),
                "detail_url": b["event_url"],
            })
        return out

    def _parse_mcdonalds(self, b, ref):
        _, _, text = self._fetch_text(
            "https://www.mcdonalds.co.kr/api/v1/kor/promotion/list?page=1&view_rows=10",
            extra_headers={"Accept": "application/json", "Referer": b["event_url"]},
        )
        if not text:
            return []
        data = json.loads(text)
        rows = (data.get("resultObject") or {}).get("list") or []
        out = []
        for r in rows:
            if str(r.get("status") or "").upper() != "Y":
                continue
            title = " ".join(str(r.get("title") or "").split())
            if not title or "앱에서 만나보세요" in title:
                continue
            sd = str(r.get("promotionStartDay") or "").strip()
            ed = str(r.get("promotionEndDay") or "").strip()
            out.append({
                "title": title,
                "date_text": f"{sd} ~ {ed}".strip(" ~"),
                "detail_url": b["event_url"],
            })
        return out

    def _parse_papajohns(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href*='/event/ongoing/']"):
            href = a.get("href", "")
            if not re.search(r"/event/ongoing/\d+", href):
                continue
            txt = " ".join(a.get_text(" ", strip=True).split())
            if len(txt) < 5:
                continue
            out.append({
                "title": txt,
                "date_text": txt,
                "detail_url": urllib.parse.urljoin(final_url, href),
            })
        return out

    def _parse_bbq(self, b, ref):
        _, _, text = self._fetch_text(
            "https://bbq.co.kr/api/delivery/content/event?searchType=OPEN&page=1&size=10",
            extra_headers={"Accept": "application/json", "Referer": b["event_url"]},
        )
        if not text:
            return []
        data = json.loads(text)
        rows = data.get("content") or []
        out = []
        for r in rows:
            title = " ".join(str(r.get("title") or "").split())
            eid = r.get("id")
            sd = str(r.get("startsAt") or "")[:10]
            ed = str(r.get("endsAt") or "")[:10]
            if not title:
                continue
            detail = f"https://bbq.co.kr/events/{eid}" if eid else b["event_url"]
            out.append({
                "title": title,
                "date_text": f"{sd} ~ {ed}".strip(" ~"),
                "detail_url": detail,
            })
        return out

    def _parse_bhc(self, b, ref):
        _, _, text = self._fetch_text(
            "https://www.bhc.co.kr/api/v1/web/events/list",
            extra_headers={"Accept": "application/json", "Referer": b["event_url"]},
        )
        if not text:
            return []
        data = json.loads(text)
        rows = data.get("body") or []
        out = []
        for r in rows:
            if str(r.get("isUse") or "Y").upper() != "Y":
                continue
            title = " ".join(str(r.get("eventNm") or "").split())
            sd = str(r.get("startDate") or "")[:10]
            ed = str(r.get("endDate") or "")[:10]
            if not title:
                continue
            out.append({
                "title": title,
                "date_text": f"{sd} ~ {ed}".strip(" ~"),
                "detail_url": b["event_url"],
            })
        return out

    def _parse_bonjuk(self, b, ref):
        _, _, text = self._fetch_text(
            "https://api.bonif.co.kr/event/v1/list?pageNo=1&brdCd=BF101&evtEnd=N&rowSize=10",
            extra_headers={"Accept": "application/json", "Referer": b["event_url"]},
        )
        if not text:
            return []
        data = json.loads(text)
        rows = (data.get("data") or {}).get("eventList") or []
        out = []
        for r in rows:
            brd_nm = str(r.get("brdNm") or "")
            if brd_nm and "본죽" not in brd_nm:
                continue
            raw_title = re.sub(r"<br\s*/?>", " ", str(r.get("title") or ""), flags=re.I)
            title = " ".join(raw_title.split())
            idx = r.get("bdCmIdx")
            sd = str(r.get("eventStYmd") or "").strip()
            ed = str(r.get("eventEdYmd") or "").strip()
            if not title:
                continue
            detail = f"https://www.bonif.co.kr/event/detail?bdCmIdx={idx}" if idx else b["event_url"]
            out.append({
                "title": title,
                "date_text": f"{sd} ~ {ed}".strip(" ~"),
                "detail_url": detail,
            })
        return out

    def _parse_sulbing(self, b, ref):
        today_iso = ref.strftime("%Y-%m-%d")
        _, _, text = self._fetch_text(
            f"https://app-api.easymembership.co.kr/api/v1/news?page=0&size=15&viewYn=Y&periodEndDt={today_iso}",
            extra_headers={
                "Accept": "application/json",
                "headquarters-code": "HE9",
                "Referer": "https://sapp.sulbing.com/",
            },
        )
        if not text:
            return []
        data = json.loads(text)
        rows = data.get("content") or []
        out = []
        for r in rows:
            title = " ".join(str(r.get("title") or "").split())
            sd = str(r.get("periodStartDt") or "")[:10]
            ed = str(r.get("periodEndDt") or "")[:10]
            if not title:
                continue
            out.append({
                "title": title,
                "date_text": f"{sd} ~ {ed}".strip(" ~"),
                "detail_url": b["event_url"],
            })
        return out

    def _parse_naverpay(self, b, ref):
        out = []
        _, _, b_text = self._fetch_text(
            "https://pay.naver.com/web-api/pub/benefit/payment/banners/home?firstCategory=ONLINE",
            extra_headers={"Accept": "application/json", "Referer": b["event_url"]},
        )
        if b_text:
            banners = json.loads(b_text)
            if isinstance(banners, list):
                for row in banners[:8]:
                    if not isinstance(row, dict) or row.get("isAd"):
                        continue
                    t = " ".join(str(row.get("title") or "").split())
                    sub = " ".join(re.sub(r"<br\s*/?>", " ", str(row.get("sub") or ""), flags=re.I).split())
                    if not t:
                        continue
                    full = f"{t}: {sub}" if (sub and sub not in t) else t
                    out.append({"title": full, "date_text": "", "detail_url": b["event_url"]})
        if len(out) < 2:
            _, _, a_text = self._fetch_text(
                "https://pay.naver.com/web-api/pub/benefit/payment/accumulation-promotions?firstCategory=ONLINE&secondCategory=&page=1",
                extra_headers={"Accept": "application/json", "Referer": b["event_url"]},
            )
            if a_text:
                elems = (json.loads(a_text).get("elements") or [])[:6]
                for el in elems:
                    name = " ".join(str(el.get("promotionName") or "").split())
                    benefit = " ".join(str(el.get("exposeTitle") or el.get("promotionDescription") or "").split())
                    if name and benefit:
                        out.append({"title": f"{name} {benefit}", "date_text": "", "detail_url": b["event_url"]})
        return out

    def _parse_uplus(self, b, ref):
        _, _, text = self._fetch_text(
            "https://www.lguplus.com/uhdc/slit/exhibition/v1/section/PCUpTpBenefitListSection?pcMobileDivisionType=PC&osType=ALL",
            extra_headers={"Accept": "application/json", "Referer": b["event_url"]},
        )
        if not text:
            return []
        data = json.loads(text)
        contents = (data.get("data") or {}).get("contentsList") or []
        out = []
        for cont in contents[:2]:
            c_start = str(cont.get("exhibitionStartDateTime") or "")[:10]
            c_end = str(cont.get("exhibitionEndDateTime") or "")[:10]
            c_range = f"{c_start} ~ {c_end}".strip(" ~")
            # Skip expired monthly exhibitions automatically
            if c_range and not is_event_active("", c_range, ref):
                continue
            for det in (cont.get("contentsDetailList") or []):
                html_str = det.get("exhibitionContentsHtmlContent") or ""
                if not html_str:
                    continue
                soup = BeautifulSoup(html_str, "html.parser")
                for li in soup.select("li"):
                    t = " ".join(li.get_text(" ", strip=True).split())
                    if len(t) < 8:
                        continue
                    m_day = re.search(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", t)
                    if m_day:
                        mm, dd = int(m_day.group(1)), int(m_day.group(2))
                        yy = _infer_short_start_year(mm, ref)
                        item_dt = _safe_date(yy, mm, dd)
                        if item_dt and item_dt < ref:
                            continue
                        day_iso = item_dt.strftime("%Y-%m-%d") if item_dt else ""
                        out.append({
                            "title": f"유플투쁠 {t}",
                            "date_text": f"{day_iso} ~ {day_iso}" if day_iso else c_range,
                            "detail_url": b["event_url"],
                        })
                    if len(out) >= 8:
                        break
            if not out:
                nm = " ".join(str(cont.get("exhibitionContentsNm") or "").split())
                if nm:
                    out.append({"title": nm, "date_text": c_range, "detail_url": b["event_url"]})
        return out

    def _parse_lotteworld(self, b, ref):
        _, _, text = self._fetch_text(
            "https://adventure.lotteworld.com/api/price/benefit/list?storeCd=HC01801&langCd=HC01701&page=1&size=10",
            extra_headers={"Accept": "application/json", "Referer": b["event_url"]},
        )
        if not text:
            return []
        data = json.loads(text)
        rows = data.get("list") or []
        out = []
        for r in rows:
            title = " ".join(str(r.get("titl") or "").split())
            sd = str(r.get("prgrsBgnDtFmt") or r.get("prgrsBgnDt") or "").strip()
            ed = str(r.get("prgrsEndDtFmt") or r.get("prgrsEndDt") or "").strip()
            if not title:
                continue
            out.append({
                "title": title,
                "date_text": f"{sd} ~ {ed}".strip(" ~"),
                "detail_url": b["event_url"],
            })
        return out

    def _parse_popply(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href^='/popup/']"):
            href = a.get("href", "")
            if not re.match(r"^/popup/\d+$", href):
                continue
            txt = " ".join(a.get_text(" ", strip=True).split())
            txt = re.sub(r"^카테고리\s*없음\s*", "", txt).strip()
            if len(txt) < 6:
                continue
            out.append({
                "title": txt,
                "date_text": txt,
                "detail_url": urllib.parse.urljoin(final_url, href),
            })
        return out

    def _parse_popga(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("a[href^='/event/']"):
            href = a.get("href", "")
            if href in ("/event/", "/event"):
                continue
            txt = " ".join(a.get_text(" ", strip=True).split())
            if len(txt) >= 5:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, href),
                })
        return out

    def _parse_heypop(self, b, ref):
        _, final_url, text = self._fetch_text(b["event_url"])
        if not text:
            return []
        soup = BeautifulSoup(text, "html.parser")
        out = []
        for a in soup.select("div.card-item a[href*='/n/']"):
            txt = " ".join(a.get_text(" ", strip=True).split())
            if len(txt) >= 6:
                out.append({
                    "title": txt,
                    "date_text": txt,
                    "detail_url": urllib.parse.urljoin(final_url, a["href"]),
                })
        return out
