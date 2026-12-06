"""서버 시작 시 RAG 준비 (소유자: 고원영)

임베딩 모델 다운로드·로드와 인덱스 적재를 뒤에서 한다.
서버는 바로 뜨므로 응급 안내는 준비를 기다리지 않는다.
RAG_WARMUP=0 이면 끈다 (테스트).
"""
import logging
import os
import threading

from backend.rag import retriever
from backend.rag.build_index import main as build_index

logger = logging.getLogger("uvicorn.error")  # 서버 로그에 보이도록
_thread = None
_lock = threading.Lock()


def _run() -> None:
    try:
        build_index()  # 문서가 바뀐 것만 다시 임베딩
        retriever.get_collection().query(query_texts=["두통"], n_results=1)  # 임베딩 모델을 메모리에 올려 첫 질문을 빠르게
        logger.info("RAG 준비 완료")
    except Exception as e:  # noqa: BLE001 - 준비에 실패해도 서버는 계속 동작한다
        logger.warning("RAG 준비 실패: %s: %s", type(e).__name__, e)
    finally:
        retriever.warming.clear()


def start() -> None:
    """FastAPI가 시작 함수를 두 번 부를 수 있어 한 번만 동작하게 한다."""
    global _thread
    if os.getenv("RAG_WARMUP", "1") == "0":
        return
    with _lock:
        if _thread is not None:
            return
        retriever.warming.set()
        logger.info("RAG 준비 시작 (처음에는 모델 다운로드로 몇 분 걸릴 수 있음)")
        _thread = threading.Thread(target=_run, name="rag-warmup", daemon=True)
        _thread.start()
