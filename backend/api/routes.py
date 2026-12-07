"""API 엔드포인트 (소유자: 최건)"""
from fastapi import APIRouter

from backend.api.schemas import ChatRequest, ChatResponse, RegionCandidateOut, RegionRequest, RegionResponse
from backend.agent.graph import run_agent
from backend.agent.nodes import search
from backend.tools import egen
from backend.rag import retriever, warmup

# 서버가 뜰 때만 응급실 실시간 병상 조회를 켠다 (서버 없이 도는 테스트는 병상 API를 부르지 않음)
# 서버가 뜰 때 RAG 모델·인덱스도 뒤에서 미리 준비한다
router = APIRouter(on_startup=[egen.enable_realtime_beds, warmup.start],
                   on_shutdown=[egen.disable_realtime_beds])


@router.get("/health")
def health():
    # rag: 서버 시작 직후 RAG 준비 중이면 "warming", 끝나면 "ready" (시연 전 확인·트레이 표시용)
    return {"status": "ok", "rag": "warming" if retriever.warming.is_set() else "ready"}


@router.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest) -> ChatResponse:
    """증상 입력 → 에이전트 실행 → 진료과/병원 안내 반환"""
    return run_agent(req)


@router.post("/regions", response_model=RegionResponse)
def regions(req: RegionRequest) -> RegionResponse:
    """지역 입력란 자동완성: 입력한 지역명이 한 곳인지, 여러 곳이면 후보를 돌려준다(FR-29·FR-30).
    채팅 질문 없이 입력란에서 지역을 확정하도록 돕는다. 병원 DB만 쓰고 외부 API·LLM은 부르지 않는다."""
    q = (req.q or "").strip()
    if len(q) < 2:
        return RegionResponse(status="too_short")
    near = (req.lat, req.lng) if req.lat is not None and req.lng is not None else None
    found = search.find_region(q, near=near)
    status = found.get("status") or "not_found"
    if status == "ok":
        name = found.get("name") or q
        note = found.get("note")
        return RegionResponse(status="ok", name=name, label=f"{name} ({note})" if note else name)
    candidates = [RegionCandidateOut(name=c["name"], label=c.get("label") or c["name"])
                  for c in found.get("candidates") or [] if c.get("name")]
    return RegionResponse(status=status, candidates=candidates)
