import logging
from news_scraper.logging_setup import setup_logging
from news_scraper.scheduler import NewsScheduler
from news_scraper.single_instance import exit_if_already_running

# 로깅 설정
setup_logging()

logger = logging.getLogger(__name__)

if __name__ == "__main__":
    # 중복 실행 방지 — main.py 와 같은 잠금 이름
    exit_if_already_running("collector")
    logger.info("뉴스 수집 스케줄러 단독 실행 시작")
    print("뉴스 수집 스케줄러가 시작되었습니다. (로그는 news_scraper.log 파일에 저장됩니다)")
    scheduler = NewsScheduler()
    scheduler.start()
