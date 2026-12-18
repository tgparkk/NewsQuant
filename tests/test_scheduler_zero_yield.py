"""0건 사이클을 «성공» 으로 덮지 않는지 검증한다.

2026-11-19 16:14 부터 네이버 API 가 pageSize > 20 을 HTTP 400 으로 거절했는데,
크롤러는 400 을 빈 목록으로 돌려주고 스케줄러는 그것을 status="success" ·
「수집된 뉴스 없음」 으로 적었다. 그래서 naver_finance 가 한 달간 0건이어도
collection_log 에는 오류가 한 줄도 없었다.
"""
import logging

import pytest

from news_scraper.scheduler import NewsScheduler


class FakeDb:
    def __init__(self):
        self.logs = []

    def log_collection(self, source, news_count, status, error_message=None):
        self.logs.append(
            {"source": source, "news_count": news_count,
             "status": status, "error_message": error_message}
        )

    def insert_news_batch(self, news_list):
        return len(news_list)


class PassThroughAnalyzer:
    def analyze_news(self, news):
        return news


class FailingCrawler:
    """요청을 냈지만 실패해 빈 목록을 돌려준 크롤러 대역."""

    def __init__(self, source_name="naver_finance", news=None,
                 note="요청 4 · 성공 0 · HTTP 400 4 · 생략 0"):
        self.source_name = source_name
        self._news = news if news is not None else []
        self._note = note

    def begin_cycle(self):
        pass

    def cycle_summary(self):
        return ""

    def crawl_news_list(self, max_pages=5):
        return self._news

    def failure_note(self):
        return self._note


@pytest.fixture
def scheduler():
    """DB·크롤러 초기화를 건너뛴 스케줄러 (가짜 DB·분석기만 물린다)."""
    s = NewsScheduler.__new__(NewsScheduler)
    s.db = FakeDb()
    s.global_sources = set()
    s.sentiment_analyzer = PassThroughAnalyzer()
    s.english_sentiment_analyzer = PassThroughAnalyzer()
    s._zero_streaks = {}
    return s


# --------------------------------------------------------------------------
# 요청 실패로 0건 → 오류
# --------------------------------------------------------------------------

def test_요청이_실패해_0건이면_오류로_넘긴다(scheduler):
    source, news_list, error = scheduler._run_single_crawler(FailingCrawler())

    assert (source, news_list) == ("naver_finance", [])
    assert "HTTP 400" in error


def test_실패_없이_0건이면_오류가_아니다(scheduler):
    _, _, error = scheduler._run_single_crawler(FailingCrawler(note=None))

    assert error is None


def test_기사가_있으면_일부_요청이_실패해도_오류로_넘기지_않는다(scheduler):
    """오류로 넘기면 _handle_crawler_result 가 수확물을 버린다."""
    crawler = FailingCrawler(news=[{"title": "t"}], note="요청 5 · 성공 4 · HTTP 404 1 · 생략 0")

    _, news_list, error = scheduler._run_single_crawler(crawler)

    assert (len(news_list), error) == (1, None)


def test_실패_0건은_collection_log에_error와_상태코드로_적힌다(scheduler):
    source, news_list, error = scheduler._run_single_crawler(FailingCrawler())

    scheduler._handle_crawler_result(source, news_list, error)

    (log,) = scheduler.db.logs
    assert log["status"] == "error"
    assert log["news_count"] == 0
    assert "HTTP 400" in log["error_message"]


# --------------------------------------------------------------------------
# 연속 0건 → 경고 (실패 집계에 안 잡히는 «200 인데 빈 응답» 도 잡기 위해)
# --------------------------------------------------------------------------

def zero_streak_errors(caplog):
    return [r for r in caplog.records
            if r.levelno >= logging.ERROR and "연속" in r.getMessage()]


def test_연속_0건이_기준에_닿으면_ERROR를_한_줄_남긴다(scheduler, caplog):
    n = NewsScheduler.ZERO_STREAK_ALERT

    with caplog.at_level(logging.WARNING, logger="news_scraper.scheduler"):
        for _ in range(n + 2):
            scheduler._handle_crawler_result("naver_finance", [], None)

    assert len(zero_streak_errors(caplog)) == 1
    assert f"연속 {n}회" in zero_streak_errors(caplog)[0].getMessage()


def test_기준_이상_0건은_collection_log에_연속_횟수를_적는다(scheduler):
    n = NewsScheduler.ZERO_STREAK_ALERT

    for _ in range(n):
        scheduler._handle_crawler_result("naver_finance", [], None)

    assert "연속" not in scheduler.db.logs[0]["error_message"]
    assert f"연속 {n}회" in scheduler.db.logs[-1]["error_message"]
    assert scheduler.db.logs[-1]["status"] == "success"


def test_기준_전에는_경고하지_않는다(scheduler, caplog):
    with caplog.at_level(logging.WARNING, logger="news_scraper.scheduler"):
        for _ in range(NewsScheduler.ZERO_STREAK_ALERT - 1):
            scheduler._handle_crawler_result("naver_finance", [], None)

    assert zero_streak_errors(caplog) == []


def test_한_번_수집되면_연속_0건_세기가_처음부터다(scheduler, caplog):
    n = NewsScheduler.ZERO_STREAK_ALERT

    with caplog.at_level(logging.WARNING, logger="news_scraper.scheduler"):
        for _ in range(n - 1):
            scheduler._handle_crawler_result("naver_finance", [], None)
        scheduler._handle_crawler_result("naver_finance", [{"title": "t"}], None)
        for _ in range(n - 1):
            scheduler._handle_crawler_result("naver_finance", [], None)

    assert zero_streak_errors(caplog) == []


def test_요청_실패_0건도_연속에_센다(scheduler, caplog):
    n = NewsScheduler.ZERO_STREAK_ALERT

    with caplog.at_level(logging.WARNING, logger="news_scraper.scheduler"):
        for _ in range(n):
            scheduler._handle_crawler_result("naver_finance", [], "요청 4 · 성공 0 · HTTP 400 4")

    assert len(zero_streak_errors(caplog)) == 1


def test_출처마다_따로_센다(scheduler, caplog):
    n = NewsScheduler.ZERO_STREAK_ALERT

    with caplog.at_level(logging.WARNING, logger="news_scraper.scheduler"):
        for _ in range(n - 1):
            scheduler._handle_crawler_result("naver_finance", [], None)
            scheduler._handle_crawler_result("hankyung", [], None)

    assert zero_streak_errors(caplog) == []


def test_dart는_밤_주말_0건이_정상이라_연속_경고를_하지_않는다(scheduler, caplog):
    """10-19~11-19 dart 0건 사이클 953회 · 최장 175연속 (공시 없는 밤·주말)."""
    with caplog.at_level(logging.WARNING, logger="news_scraper.scheduler"):
        for _ in range(NewsScheduler.ZERO_STREAK_ALERT * 10):
            scheduler._handle_crawler_result("dart", [], None)

    assert zero_streak_errors(caplog) == []
    assert all("연속" not in log["error_message"] for log in scheduler.db.logs)


# --------------------------------------------------------------------------
# 끝에서 끝까지: 진짜 NaverFinanceCrawler 가 HTTP 400 을 맞으면 collection_log 가 error
# (대역 없이 stats 집계 → failure_note → 스케줄러 오류 → log_collection 까지 잇는다)
# --------------------------------------------------------------------------

class Always400Session:
    """모든 GET 에 400 too_big 을 돌려주는 가짜 세션 (2026-11-19~12-18 의 네이버)."""

    def __init__(self):
        self.headers = {}
        self.requested = []

    def get(self, url, timeout=None, params=None, **kwargs):
        self.requested.append((url, dict(params or {})))

        class Response:
            status_code = 400
            content = b'{"code":"too_big","message":"expected number to be <=20"}'

        return Response()

    def close(self):
        pass


def test_네이버가_400을_주면_collection_log에_error_HTTP_400으로_적힌다(scheduler, monkeypatch):
    from news_scraper.crawlers.naver_finance_crawler import NaverFinanceCrawler

    monkeypatch.setattr("news_scraper.base_crawler.time.sleep", lambda s: None)
    crawler = NaverFinanceCrawler(detail_fetch_limit=0)
    crawler.session = Always400Session()

    source, news_list, error = scheduler._run_single_crawler(crawler)
    scheduler._handle_crawler_result(source, news_list, error)

    (log,) = scheduler.db.logs
    assert (log["source"], log["status"], log["news_count"]) == ("naver_finance", "error", 0)
    assert "HTTP 400" in log["error_message"]
    assert "성공 0" in log["error_message"]
