import math
import urllib.parse
import concurrent.futures
import re
import streamlit as st

import services.scraper_service as scraper_module
from services.location_service import LocationService
from services.scraper_service import (
    RuliwebHotDealScraper, NaverPlaceDirectScraper,
    HybridOfficialScraper
)
from services.logger_utils import setup_logger

logger = setup_logger(__name__)


@st.cache_data(ttl=60 * 60, show_spinner=False)
def fetch_global_alerts() -> dict:
    """
    글로벌(위치 무관) 데이터 스크래퍼를 병렬 실행하여 카테고리별 데이터를 수집합니다.
    """
    logger.info("글로벌(위치 무관) 데이터 수집을 시작합니다...")
    
    # 1. 기본 공식 혜택 스크래퍼 등록
    scrapers = [
        HybridOfficialScraper(),
    ]
    
    # 2. scraper_service에 정의된 거지맵 및 가성비 수집기 동적 등록 (클래스명 불일치 방어)
    candidate_scraper_names = [
        "GeojiMapScraper", "GuziMapScraper", "GujiMapScraper", 
        "GuziScraper", "GeojimapScraper", "CheapestFoodScraper"
    ]
    for name in candidate_scraper_names:
        scraper_cls = getattr(scraper_module, name, None)
        if scraper_cls and callable(scraper_cls):
            try:
                scrapers.append(scraper_cls())
                logger.info(f"추가 스크래퍼 로드 완료: {name}")
            except Exception as e:
                logger.warning(f"스크래퍼 {name} 인스턴스화 실패: {e}")

    return _run_scrapers(scrapers)


@st.cache_data(ttl=60, show_spinner=False)
def fetch_local_alerts(lat: float, lon: float, _global_results: dict, radius_km: float = 3.0, _cache_ver: int = 2) -> dict:
    """
    사용자 중심 좌표(lat, lon) 및 지정 반경(radius_km)을 기준으로 주변 혜택 매장을 역매핑합니다.
    """
    lat = round(float(lat), 5)
    lon = round(float(lon), 5)
    radius_km = round(float(radius_km), 2)
    logger.info(f"로컬(위치 기반) 데이터 역매핑을 시작합니다 (좌표: {lat}, {lon}, 반경: {radius_km}km)...")
    
    location_service = LocationService()
    neighborhood = location_service.get_neighborhood(lat, lon)
    
    local_categorized_results = {
        "가볼만한 곳": [],
        "추천 맛집": [],
        "거지맵 (가성비 식당 & 초저가 혜택)": [],
        "팝업스토어 & 전시/행사": [],
        "대형 이벤트": [],
        "카페 및 베이커리/디저트": [],
        "백화점 및 프리미엄 아울렛": [],
        "영화관 및 문화/테마파크": [],
        "대형마트 통합": [],
        "여가 및 쇼핑 혜택": [],
        "H&B 스토어": [],
        "편의점 혜택": [],
        "외식/패스트푸드 및 피자/치킨": [],
    }
    
    all_local_items = []

    # =========================================================================
    # 1. 거지맵 Bounding Box 정밀 필터링 및 데이터 표준화
    # =========================================================================
    guzi_global = _global_results.get("거지맵 (가성비 식당 & 초저가 혜택)", [])
    guzi_with_dist = []
    
    lat_margin = radius_km / 111.0
    current_lat_rad = math.radians(lat)
    lon_degree_len = max(111.0 * math.cos(current_lat_rad), 1e-6)
    lon_margin = radius_km / lon_degree_len

    for item in guzi_global:
        raw_lat = item.get("lat")
        raw_lon = item.get("lon")
        if raw_lat is None or raw_lon is None:
            continue
        
        # 문자열 좌표 파싱 및 유효성 검증
        try:
            i_lat = float(raw_lat)
            i_lon = float(raw_lon)
        except (TypeError, ValueError):
            continue

        # 대한민국 좌표 유효 범위 검증
        if not (33.0 <= i_lat <= 43.0 and 124.0 <= i_lon <= 132.0):
            continue

        # 1차 Bounding Box 필터링
        if not (lat - lat_margin <= i_lat <= lat + lat_margin and 
                lon - lon_margin <= i_lon <= lon + lon_margin):
            continue
        
        # 2차 구면 거리 정밀 계산
        try:
            dist = location_service._calculate_distance(lat, lon, i_lat, i_lon)
        except Exception:
            # Haversine 안전 계산 대체
            R = 6371.0
            dlat = math.radians(i_lat - lat)
            dlon = math.radians(i_lon - lon)
            a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat)) * math.cos(math.radians(i_lat)) * math.sin(dlon / 2) ** 2
            dist = R * (2 * math.atan2(math.sqrt(a), math.sqrt(1 - a)))

        if dist <= radius_km:
            dist_val = round(dist, 2)
            store_name = item.get("brand") or item.get("target") or item.get("name") or "가성비 식당"
            raw_title = item.get("title") or item.get("menu") or item.get("price") or item.get("description") or "가성비 메뉴"
            clean_title = re.sub(r"^📍\s*\[[\d\.]+km\]\s*", "", str(raw_title)).strip()
            if not clean_title:
                clean_title = "가성비 혜택 매장"
            
            encoded_name = urllib.parse.quote(str(store_name))
            details_url = item.get("details") or item.get("source_url") or item.get("link") or f"https://search.naver.com/search.naver?query={encoded_name}"
            
            mapped_item = dict(item)
            mapped_item["brand"] = store_name
            mapped_item["target"] = store_name
            mapped_item["title"] = f"📍 [{dist_val}km] {clean_title}"
            mapped_item["details"] = details_url
            mapped_item["category"] = "거지맵 (가성비 식당 & 초저가 혜택)"
            mapped_item["orig_category"] = "거지맵 (가성비 식당 & 초저가 혜택)"
            mapped_item["distance_km"] = dist_val
            mapped_item["address"] = item.get("address") or item.get("road_address") or ""
            mapped_item["road_address"] = item.get("road_address", "")
            mapped_item["lat"] = i_lat
            mapped_item["lon"] = i_lon
            
            guzi_with_dist.append((dist, mapped_item))

    # 근거리 순 정렬
    guzi_with_dist.sort(key=lambda x: x[0])

    for _, item_copy in guzi_with_dist:
        local_categorized_results["거지맵 (가성비 식당 & 초저가 혜택)"].append(item_copy)
        
        local_item = dict(item_copy)
        local_item["category"] = "내 주변 매장 혜택"
        all_local_items.append(local_item)
    
    # =========================================================================
    # 2. 브랜드 핫딜 매장 검색 로직
    # =========================================================================
    for cat in list(local_categorized_results.keys()):
        if cat in ["거지맵 (가성비 식당 & 초저가 혜택)", "추천 맛집", "가볼만한 곳", "대형 이벤트"]:
            continue
        items_in_cat = _global_results.get(cat, [])
        if not items_in_cat: 
            continue
        
        unique_brands = list(set(item.get("target") for item in items_in_cat if item.get("target")))
        
        brand_to_places = {}
        def _fetch_brand(b):
            return b, location_service.search_nearby_brand(lat, lon, neighborhood, b, max_distance_km=radius_km)

        with concurrent.futures.ThreadPoolExecutor(max_workers=30) as executor:
            futures = [executor.submit(_fetch_brand, b) for b in unique_brands]
            for future in concurrent.futures.as_completed(futures):
                try:
                    b, places = future.result()
                    brand_to_places[b] = places
                except Exception as e:
                    logger.exception(f"주변 매장 검색 중 오류 발생: {e}")

        seen_popup_coords = set()
        for item in items_in_cat:
            brand = item.get("target")
            if not brand: 
                continue
            places = brand_to_places.get(brand, [])
            for p in places:
                event_details = {}
                if cat == "팝업스토어 & 전시/행사":
                    coord_key = (round(p["lat"], 4), round(p["lon"], 4), p["name"])
                    if coord_key in seen_popup_coords:
                        continue
                    seen_popup_coords.add(coord_key)
                    actual_brand = p["name"]
                    actual_title = f"[{p['name']}] {p.get('address', '')} - 팝업스토어 & 브랜드 행사진행 현황"
                    actual_details = item.get("source_url") or item.get("details")

                    event_details = location_service.fetch_popup_event_details(
                        brand=p["name"],
                        confirmid=p.get("confirmid"),
                        address=p.get("address", "")
                    )
                else:
                    actual_brand = brand
                    actual_title = item.get("title")
                    actual_details = item.get("source_url") or item.get("details")

                mapped_item = {
                    "brand": actual_brand,
                    "target": p["name"],
                    "title": actual_title,
                    "details": actual_details,
                    "category": cat,
                    "orig_category": cat,
                    "address": p["address"],
                    "road_address": p.get("road_address", ""),
                    "lat": p.get("lat"),
                    "lon": p.get("lon"),
                    "description": event_details.get("description", item.get("description", "")),
                    "event_status": event_details.get("event_status", "🔥 진행중"),
                    "schedule": event_details.get("schedule", ""),
                    "event_content": event_details.get("event_content", ""),
                    "source_url": event_details.get("source_url") or actual_details
                }
                local_categorized_results[cat].append(mapped_item)
                
                local_item = dict(mapped_item)
                local_item["category"] = "내 주변 매장 혜택"
                all_local_items.append(local_item)

    # =========================================================================
    # 3. 주변 맛집, 가볼만한 곳, 대형 이벤트 병렬 다이렉트 조회
    # =========================================================================
    keywords_to_search = {
        "추천 맛집": "맛집",
        "가볼만한 곳": "가볼만한 곳",
        "대형 이벤트": "페스티벌"
    }

    def _fetch_keyword_places(cat_name, keyword):
        places = location_service.search_nearby_brand(lat, lon, neighborhood, keyword, max_distance_km=radius_km)
        return cat_name, places

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as kw_executor:
        kw_futures = [kw_executor.submit(_fetch_keyword_places, cat, kw) for cat, kw in keywords_to_search.items()]
        
        for future in concurrent.futures.as_completed(kw_futures):
            try:
                cat_name, places = future.result()
                
                for p in places[:20]:
                    dist_km = round(p.get("distance_km", 0.0), 2)
                    encoded_name = urllib.parse.quote(p["name"])
                    naver_url = f"https://search.naver.com/search.naver?query={encoded_name}"
                    
                    mapped_item = {
                        "brand": p["name"],
                        "target": p["name"],
                        "title": f"📍 [{dist_km}km] {p.get('address', '')}",
                        "details": naver_url,
                        "category": cat_name,
                        "orig_category": cat_name,
                        "address": p.get("address", ""),
                        "road_address": p.get("road_address", ""),
                        "lat": p.get("lat"),
                        "lon": p.get("lon")
                    }
                    
                    local_categorized_results[cat_name].append(mapped_item)
                    
                    local_item = dict(mapped_item)
                    local_item["category"] = "내 주변 매장 혜택"
                    all_local_items.append(local_item)
                    
            except Exception as e:
                logger.exception(f"주변 {cat_name} 검색 중 오류 발생: {e}")

    # 통합 카테고리 병합
    local_categorized_results["내 주변 매장 혜택"] = all_local_items
    return local_categorized_results


def _run_scrapers(scrapers) -> dict:
    """
    지정된 스크래퍼 인스턴스들을 병렬로 실행하여 결과를 카테고리별로 취합합니다.
    """
    categorized_results = {
        "통신사 멤버십 혜택": [],
        "금융 및 앱테크": [],
        "배달앱 주간 할인": [],
        "편의점 혜택": [],
        "카페 및 베이커리/디저트": [],
        "H&B 스토어": [],
        "외식/패스트푸드 및 피자/치킨": [],
        "대형마트 통합": [],
        "백화점 및 프리미엄 아울렛": [],
        "여가 및 쇼핑 혜택": [],
        "영화관 및 문화/테마파크": [],
        "여행 및 숙박": [],
        "핫딜 커뮤니티": [],
        "팝업스토어 & 전시/행사": [],
        "거지맵 (가성비 식당 & 초저가 혜택)": [],
        "기타": []
    }
    
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, len(scrapers))) as executor:
        future_to_scraper = {executor.submit(scraper.scrape): scraper for scraper in scrapers}
        for future in concurrent.futures.as_completed(future_to_scraper):
            scraper = future_to_scraper[future]
            try:
                results = future.result()
                if not results:
                    continue
                for result in results:
                    cat = result.get('category', '기타')
                    if cat not in categorized_results:
                        cat = '기타'
                    categorized_results[cat].append(result)
            except Exception as e:
                logger.exception(f"[{getattr(scraper, 'name', type(scraper).__name__)}] 실행 중 오류 발생: {e}")
                
    return categorized_results
