import re

from agent.config.settings import settings
from agent.evidence.schemas import EvidenceGateResult
from agent.schemas.intent_policy import IntentPolicy
from agent.schemas.query_plan import QueryPlan
from agent.schemas.tool_execution import Evidence


class EvidenceGate:
    """Apply intent-specific, deterministic evidence acceptance rules."""

    def __init__(self, *, min_score: float | None = None) -> None:
        self.min_score = (
            settings.MIN_RETRIEVAL_SCORE if min_score is None else min_score
        )
        if not 0.0 <= self.min_score <= 1.0:
            raise ValueError("min_score must be between zero and one")

    def evaluate(
        self,
        query_plan: QueryPlan,
        policy: IntentPolicy,
        evidence: list[Evidence],
        *,
        retrieval_attempt: int,
    ) -> EvidenceGateResult:
        if retrieval_attempt not in {1, 2}:
            raise ValueError("retrieval_attempt must be one or two")

        eligible = self._filter_and_deduplicate(evidence)
        covered = self._covered_targets(eligible)
        counts = {
            "candidate_evidence_count": len(evidence),
            "eligible_evidence_count": len(eligible),
            "rejected_evidence_count": max(0, len(evidence) - len(eligible)),
        }

        if policy.evidence_policy == "none":
            return self._result(
                accepted=True,
                evidence=[],
                reason="evidence_not_required",
                policy=policy,
                retrieval_attempt=retrieval_attempt,
                **counts,
            )

        if policy.evidence_policy in {"single_fact", "document_identity"}:
            accepted = bool(eligible) and self._has_required_conceptual_support(
                query_plan.standalone_query,
                eligible,
            )
            missing = [] if accepted else self._missing_targets(query_plan, covered)
            return self._result(
                accepted=accepted,
                evidence=eligible if accepted else [],
                reason="evidence_accepted" if accepted else "no_valid_evidence",
                covered_targets=covered,
                missing_targets=missing,
                policy=policy,
                retrieval_attempt=retrieval_attempt,
                **counts,
            )

        if policy.evidence_policy == "topic_coverage":
            accepted = len(eligible) >= 2
            missing = [] if accepted else self._missing_targets(query_plan, covered)
            return self._result(
                accepted=accepted,
                evidence=eligible if accepted else [],
                reason=(
                    "topic_coverage_sufficient"
                    if accepted
                    else "topic_coverage_insufficient"
                ),
                covered_targets=covered,
                missing_targets=missing,
                policy=policy,
                retrieval_attempt=retrieval_attempt,
                **counts,
            )

        if policy.evidence_policy == "bilateral_coverage":
            targets = self._comparison_targets(query_plan)
            single_target_comparison = False
            if not targets and re.search(
                r"(?:对比|比较|compare|versus|\bvs\.?\b)",
                query_plan.standalone_query.casefold(),
            ):
                # Some comparisons concern two metrics of the same entity and
                # legitimately need one retrieval query rather than two source
                # sub-queries. Still apply the strict metric/value checks below.
                targets = [query_plan.standalone_query]
                single_target_comparison = True
            missing = [
                target
                for target in targets
                if not self._has_retrieval_for(target, eligible)
            ]
            accepted = bool(targets) and not missing
            reason = (
                "single_query_comparison_coverage_sufficient"
                if accepted and single_target_comparison
                else "comparison_coverage_sufficient"
                if accepted
                else (
                    "comparison_sub_queries_missing"
                    if not targets
                    else "comparison_coverage_insufficient"
                )
            )
            return self._result(
                accepted=accepted,
                evidence=eligible if accepted else [],
                reason=reason,
                covered_targets=covered,
                missing_targets=missing,
                policy=policy,
                retrieval_attempt=retrieval_attempt,
                **counts,
            )

        raise ValueError(f"unsupported evidence policy: {policy.evidence_policy}")

    @staticmethod
    def _has_required_conceptual_support(
        query: str,
        evidence: list[Evidence],
    ) -> bool:
        """Reject formula-only NSFR hits for causal one-year-horizon questions."""
        normalized_query = query.casefold()
        asks_nsfr_horizon_reason = (
            ("nsfr" in normalized_query or "净稳定资金比率" in query)
            and any(term in normalized_query for term in (
                "why", "one-year", "one year", "一年期", "为什么", "为何",
            ))
        )
        if not asks_nsfr_horizon_reason:
            return True

        combined = "\n".join(
            f"{item.title}\n{item.content}" for item in evidence
        ).casefold()
        has_horizon = any(term in combined for term in (
            "one-year", "one year", "一年期", "一年时间",
        ))
        has_purpose = any(term in combined for term in (
            "maturity mismatch", "short-term wholesale funding", "over-reliance",
            "sustainable funding", "stable funding profile", "structural liquidity",
            "期限错配", "短期批发融资", "过度依赖短期", "稳定融资结构",
            "结构性流动性",
        ))
        return has_horizon and has_purpose

    def _filter_and_deduplicate(
        self,
        evidence: list[Evidence],
    ) -> list[Evidence]:
        best_by_chunk: dict[tuple[str, str], Evidence] = {}
        for item in evidence:
            if item.score < self.min_score:
                continue
            key = (item.doc_id, item.chunk_id)
            current = best_by_chunk.get(key)
            if current is None or item.score > current.score:
                best_by_chunk[key] = item
        return sorted(
            best_by_chunk.values(),
            key=lambda item: item.score,
            reverse=True,
        )

    @staticmethod
    def _comparison_targets(query_plan: QueryPlan) -> list[str]:
        return [query.strip() for query in query_plan.sub_queries if query.strip()]

    @staticmethod
    def _covered_targets(evidence: list[Evidence]) -> list[str]:
        return list(dict.fromkeys(item.retrieval_query for item in evidence))

    @staticmethod
    def _missing_targets(query_plan: QueryPlan, covered: list[str]) -> list[str]:
        targets = [query.strip() for query in query_plan.sub_queries if query.strip()]
        if not targets:
            return [query_plan.standalone_query]
        covered_normalized = {value.casefold() for value in covered}
        missing = [target for target in targets if target.casefold() not in covered_normalized]
        return missing or [query_plan.standalone_query]

    @staticmethod
    def _has_retrieval_for(target: str, evidence: list[Evidence]) -> bool:
        normalized_target = target.strip().casefold()
        target_document_ids = {
            identifier
            for identifier in ("bis", "basel iii", "ecb")
            if identifier in normalized_target
        }
        matched = []
        for item in evidence:
            retrieval_query = item.retrieval_query.strip().casefold()
            same_target = normalized_target in retrieval_query
            if target_document_ids:
                same_target = same_target or any(
                    identifier in retrieval_query for identifier in target_document_ids
                )
            if same_target:
                matched.append(item)
        if not matched:
            return False

        combined = "\n".join(
            f"{item.title}\n{item.content}" for item in matched
        ).casefold()
        requested_metrics = [
            metric
            for metric in ("lcr", "nsfr")
            if metric in normalized_target
        ]
        if "流动性指标" in normalized_target:
            requested_metrics = ["lcr", "nsfr"]
        metric_aliases = {
            "lcr": ("lcr", "liquidity coverage ratio", "流动性覆盖率"),
            "nsfr": ("nsfr", "net stable funding ratio", "净稳定资金比率"),
        }
        if requested_metrics and any(
            not any(alias in combined for alias in metric_aliases[metric])
            for metric in requested_metrics
        ):
            return False

        asks_for_results = bool(re.search(
            r"(?:具体|数值|结果|指标结果|specific|value|values|result|results)",
            normalized_target,
        ))
        if asks_for_results and requested_metrics:
            percentages = re.findall(r"\b\d+(?:\.\d+)?\s*%", combined)
            if len(percentages) < len(requested_metrics):
                return False
            aggregation_terms = (
                "weighted average",
                "aggregate",
                "加权平均",
                "聚合",
            )
            if not any(term in combined for term in aggregation_terms):
                return False

        asks_for_population = bool(re.search(
            r"(?:统计对象|样本|范围|population|sample|scope)",
            normalized_target,
        ))
        if asks_for_population and not re.search(
            r"(?:banks?|institutions?|groups?|sample|银行|机构|样本)",
            combined,
        ):
            return False
        return True

    @staticmethod
    def _result(
        *,
        accepted: bool,
        evidence: list[Evidence],
        reason: str,
        policy: IntentPolicy,
        retrieval_attempt: int,
        covered_targets: list[str] | None = None,
        missing_targets: list[str] | None = None,
        candidate_evidence_count: int = 0,
        eligible_evidence_count: int = 0,
        rejected_evidence_count: int = 0,
    ) -> EvidenceGateResult:
        return EvidenceGateResult(
            accepted=accepted,
            evidence=evidence,
            reason=reason,
            covered_targets=covered_targets or [],
            missing_targets=missing_targets or [],
            candidate_evidence_count=candidate_evidence_count,
            eligible_evidence_count=eligible_evidence_count,
            rejected_evidence_count=rejected_evidence_count,
            should_retry=(
                not accepted
                and retrieval_attempt < policy.max_retrieval_attempts
            ),
            retrieval_attempt=retrieval_attempt,
        )
