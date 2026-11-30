"""
Top-3 정확도 평가 (소유자: 박태준)
testset.csv(증상→정답 진료과)에 대해 에이전트의 추천 상위 3개 안에
정답이 들어있는 비율을 측정한다.

실행: python -m eval.evaluate --mode classify (분류만, 기본)
      python -m eval.evaluate --mode pipeline (응급 분기를 포함한 전체 흐름)
"""
import argparse
import csv
import json
import statistics
import time
from pathlib import Path

from backend.agent.graph import run_agent
from backend.api.schemas import ChatRequest
from backend.agent.nodes.classify import classify_department
from backend import config
from backend.core.emergency_rules import is_emergency

TESTSET = Path(__file__).with_name("testset.csv")


def top_k_departments(message: str, k: int = 3, mode: str = "classify"):
    if mode == "classify":
        result = classify_department({"user_input": message})
        return [d["name"] for d in result["departments"][:k]]
    if mode == "pipeline":
        res = run_agent(ChatRequest(message=message))
        return [d.name for d in res.departments[:k]]
    raise ValueError(f"Unknown evaluation mode: {mode}")


def evaluate_rows(rows, mode="classify", repeat=1):
    """응급 우회·빈 결과·호출 실패를 숨기지 않고 전체 표본에 포함한다."""
    records = []
    for run in range(1, repeat + 1):
        for index, row in enumerate(rows, 1):
            started = time.perf_counter()
            error = None
            try:
                predictions = top_k_departments(row["symptom"], mode=mode)
            except Exception as exc:
                predictions, error = [], type(exc).__name__  # 키/응답 본문은 기록하지 않는다.
            seconds = time.perf_counter() - started
            hit = row["answer_dept"] in predictions
            records.append({"run": run, "case": index, "symptom": row["symptom"],
                            "expected": row["answer_dept"], "predictions": predictions,
                            "hit": hit, "seconds": seconds, "error": error,
                            "triage_rule_match": is_emergency(row["symptom"])})
            print(f"[{run}/{repeat} {'O' if hit else 'X'}] {row['symptom'][:30]} → {predictions} "
                  f"(정답: {row['answer_dept']}, {seconds:.2f}초{', ' + error if error else ''})")
    durations = [r["seconds"] for r in records]
    hit_count = sum(r["hit"] for r in records)
    return {"mode": mode, "model": config.LLM_MODEL, "cases": len(rows), "repeat": repeat,
            "total": len(records), "hits": hit_count, "accuracy": hit_count / len(records) if records else 0,
            "empty_count": sum(not r["predictions"] for r in records),
            "error_count": sum(r["error"] is not None for r in records),
            "median_seconds": statistics.median(durations) if durations else 0,
            "max_seconds": max(durations, default=0), "over_5_seconds": sum(t > 5 for t in durations),
            "records": records}


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("1 이상의 정수를 입력하세요.")
    return number


def main():
    parser = argparse.ArgumentParser(description="실제 RAG/LLM을 사용하는 유료 분류 평가")
    parser.add_argument("--mode", choices=("classify", "pipeline"), default="classify")
    parser.add_argument("--repeat", type=positive_int, default=1, help="반복 횟수 (문항 수 × 횟수만큼 호출)")
    parser.add_argument("--output", type=Path, help="실측 결과를 JSON 파일로 저장 (선택)")
    args = parser.parse_args()
    if not config.LLM_API_KEY:
        parser.error("LLM_API_KEY 설정이 필요합니다. 키 없이 나온 빈 결과를 정확도로 평가하지 않습니다.")
    if not Path(config.CHROMA_DIR).exists():
        parser.error("RAG 인덱스가 없습니다. 먼저 python -m backend.rag.build_index 를 실행하세요.")
    with TESTSET.open(encoding="utf-8-sig") as source:
        rows = list(csv.DictReader(source))
    print(f"평가 모드: {args.mode} · 모델: {config.LLM_MODEL}")
    if args.mode == "pipeline":
        print("응급 분기로 추천이 생략되는 문항도 오답에 포함됩니다. 순수 분류 정확도와 구분하세요.")
    report = evaluate_rows(rows, mode=args.mode, repeat=args.repeat)
    print(f"\nTop-3 정확도: {report['hits']}/{report['total']} = {report['accuracy']:.1%}")
    print(f"빈 결과: {report['empty_count']}건 · 평가 호출 예외: {report['error_count']}건")
    print(f"응답 시간: 중앙값 {report['median_seconds']:.2f}초 · 최대 {report['max_seconds']:.2f}초 · 5초 초과 {report['over_5_seconds']}건")
    print("빈 결과에는 낮은 확신·근거 없음·분류 내부 시간 초과/오류가 포함될 수 있습니다. 시간 초과 건수로 단정하지 않습니다.")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if len(rows) < 20:
        print("주의: 현재 평가셋은 20건 미만이므로 요구사항의 평가 문항 수를 충족하지 않습니다.")


if __name__ == "__main__":
    main()
