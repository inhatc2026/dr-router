"""
RAG 인덱스 구축 (소유자: 고원영) — 최초 1회 + 문서가 바뀔 때마다 실행
data/departments/*.md (진료과 요약 문서) → 임베딩 → Chroma 적재

실행: python -m backend.rag.build_index
"""
import re
from pathlib import Path

from backend.rag.retriever import get_collection

DATA_DIR = Path("data/departments")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


def main():
    docs = sorted(DATA_DIR.glob("*.md"))
    print(f"[build_index] 문서 {len(docs)}개 발견")
    if not docs:
        # 실패로 끝낸다. 기존 인덱스는 지우지 않는다.
        raise FileNotFoundError(
            f"문서가 없습니다: {DATA_DIR.resolve()}/*.md (저장소 루트에서 실행했는지 확인하세요)"
        )

    ids, documents, metadatas = [], [], []
    for p in docs:
        text = _COMMENT.sub("", p.read_text(encoding="utf-8")).strip()  # 양식 안내 주석 제거
        ids.append(p.stem)  # 파일명 = 진료과명 = id
        documents.append(text)
        metadatas.append({"dept": p.stem, "source": p.name})  # 출처(근거 문서명)

    col = get_collection()
    stored = col.get(include=["documents", "metadatas"])
    current = {i: (d, m) for i, d, m in zip(stored["ids"], stored["documents"] or [], stored["metadatas"] or [])}
    changed = [i for i, d, m in zip(ids, documents, metadatas) if current.get(i) != (d, m)]
    stale = [i for i in current if i not in set(ids)]

    if changed:
        # 바뀐 문서만 다시 임베딩한다 (서버를 켤 때마다 22개를 모두 다시 만들지 않도록)
        pick = [ids.index(i) for i in changed]
        col.upsert(ids=[ids[k] for k in pick], documents=[documents[k] for k in pick],
                   metadatas=[metadatas[k] for k in pick])
    # 삭제된 문서가 인덱스에 남지 않도록 정리
    if stale:
        col.delete(ids=stale)
        print(f"[build_index] 삭제된 문서 제거: {stale}")

    print(f"적재 완료: {len(ids)}개 진료과 문서 (새로 임베딩 {len(changed)}개)")


if __name__ == "__main__":
    main()
