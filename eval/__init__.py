import os

# 테스트에서 서버를 띄워도 RAG 모델을 불러오지 않는다 (backend/rag/warmup.py)
os.environ.setdefault("RAG_WARMUP", "0")
