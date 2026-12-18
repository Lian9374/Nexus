package dev.nexus.commerce;

import java.util.Map;
import java.util.Set;

/**
 * Deterministic durable transaction state machine with explicit legal transitions
 * and separated state dimensions (execution state, external certainty, local finalization).
 */
final class TransactionStateMachine {
    private TransactionStateMachine() {}

    enum ExecutionState {
        PREPARED,
        EXECUTING,
        EXTERNAL_CONFIRMED,
        FINALIZING,
        FINALIZATION_PENDING,
        COMMITTED,
        UNKNOWN,
        NO_EFFECT_CONFIRMED,
        FAILED,
        RECONCILIATION_REQUIRED,
        MANUAL_REVIEW_REQUIRED
    }

    enum ExternalCertainty {
        NOT_ATTEMPTED,
        UNKNOWN,
        PROVIDER_PENDING,
        NOT_FOUND,
        CONFLICT,
        NO_EFFECT_CONFIRMED,
        EFFECT_CONFIRMED
    }

    enum LocalFinalizationState {
        NOT_STARTED,
        IN_PROGRESS,
        PENDING,
        COMPLETED
    }

    enum AttemptDispatchState {
        CREATED,
        ACQUIRED,
        DISPATCH_POSSIBLE,
        CONFIRMED,
        REJECTED,
        OUTCOME_UNKNOWN
    }

    enum ReservationStatus {
        RESERVED,
        CONSUMED,
        RELEASED,
        HELD_FOR_RECONCILIATION
    }

    static final Set<String> UNFINISHED_STATES = Set.of(
        ExecutionState.PREPARED.name(),
        ExecutionState.EXECUTING.name(),
        ExecutionState.EXTERNAL_CONFIRMED.name(),
        ExecutionState.FINALIZING.name(),
        ExecutionState.FINALIZATION_PENDING.name(),
        ExecutionState.UNKNOWN.name(),
        ExecutionState.RECONCILIATION_REQUIRED.name(),
        ExecutionState.MANUAL_REVIEW_REQUIRED.name()
    );

    static final Set<String> DISPATCHED_OR_TERMINAL_STATES = Set.of(
        ExecutionState.EXECUTING.name(),
        ExecutionState.EXTERNAL_CONFIRMED.name(),
        ExecutionState.FINALIZING.name(),
        ExecutionState.FINALIZATION_PENDING.name(),
        ExecutionState.COMMITTED.name(),
        ExecutionState.UNKNOWN.name(),
        ExecutionState.RECONCILIATION_REQUIRED.name(),
        ExecutionState.MANUAL_REVIEW_REQUIRED.name()
    );

    static final Set<String> LOCAL_FINALIZATION_ELIGIBLE_STATES = Set.of(
        ExecutionState.EXTERNAL_CONFIRMED.name(),
        ExecutionState.FINALIZING.name(),
        ExecutionState.FINALIZATION_PENDING.name()
    );

    private static final Map<ExecutionState, Set<ExecutionState>> TRANSITIONS = Map.ofEntries(
        Map.entry(ExecutionState.PREPARED, Set.of(ExecutionState.EXECUTING)),
        Map.entry(ExecutionState.EXECUTING, Set.of(
            ExecutionState.EXTERNAL_CONFIRMED,
            ExecutionState.NO_EFFECT_CONFIRMED,
            ExecutionState.FAILED,
            ExecutionState.UNKNOWN,
            ExecutionState.RECONCILIATION_REQUIRED,
            ExecutionState.MANUAL_REVIEW_REQUIRED
        )),
        Map.entry(ExecutionState.EXTERNAL_CONFIRMED, Set.of(
            ExecutionState.FINALIZING,
            ExecutionState.FINALIZATION_PENDING
        )),
        Map.entry(ExecutionState.FINALIZING, Set.of(
            ExecutionState.COMMITTED,
            ExecutionState.FINALIZATION_PENDING
        )),
        Map.entry(ExecutionState.FINALIZATION_PENDING, Set.of(
            ExecutionState.FINALIZING,
            ExecutionState.COMMITTED
        )),
        // UNKNOWN / RECONCILIATION_REQUIRED can transition ONLY via verified reconciliation or safe retry
        Map.entry(ExecutionState.UNKNOWN, Set.of(
            ExecutionState.RECONCILIATION_REQUIRED,
            ExecutionState.EXTERNAL_CONFIRMED,
            ExecutionState.EXECUTING,
            ExecutionState.MANUAL_REVIEW_REQUIRED
        )),
        Map.entry(ExecutionState.RECONCILIATION_REQUIRED, Set.of(
            ExecutionState.EXTERNAL_CONFIRMED,
            ExecutionState.EXECUTING,
            ExecutionState.MANUAL_REVIEW_REQUIRED
        )),
        Map.entry(ExecutionState.MANUAL_REVIEW_REQUIRED, Set.of(
            ExecutionState.EXTERNAL_CONFIRMED,
            ExecutionState.NO_EFFECT_CONFIRMED
        )),
        Map.entry(ExecutionState.COMMITTED, Set.of()),
        Map.entry(ExecutionState.NO_EFFECT_CONFIRMED, Set.of()),
        Map.entry(ExecutionState.FAILED, Set.of())
    );

    static boolean canTransition(ExecutionState from, ExecutionState to) {
        return TRANSITIONS.getOrDefault(from, Set.of()).contains(to);
    }

    static boolean canTransition(String from, String to) {
        if (from == null || to == null) return false;
        try {
            return canTransition(ExecutionState.valueOf(from), ExecutionState.valueOf(to));
        } catch (IllegalArgumentException invalid) {
            return false;
        }
    }

    static void requireTransition(String from, String to) {
        if (!canTransition(from, to)) {
            throw ApiError.conflict("ILLEGAL_EFFECT_TRANSITION");
        }
    }

    static boolean requiresReconciliation(String state) {
        return ExecutionState.UNKNOWN.name().equals(state)
            || ExecutionState.EXECUTING.name().equals(state)
            || ExecutionState.RECONCILIATION_REQUIRED.name().equals(state)
            || ExecutionState.MANUAL_REVIEW_REQUIRED.name().equals(state);
    }

    static String requiredAction(String state) {
        if (state == null) return "NONE";
        return switch (state) {
            case "PREPARED" -> "EXECUTE";
            case "EXECUTING" -> "INSPECT_AND_RECONCILE";
            case "EXTERNAL_CONFIRMED", "FINALIZING", "FINALIZATION_PENDING" -> "FINALIZE_LOCAL";
            case "UNKNOWN", "RECONCILIATION_REQUIRED" -> "RECONCILE_EXTERNAL";
            case "MANUAL_REVIEW_REQUIRED" -> "HUMAN_REVIEW";
            default -> "NONE";
        };
    }
}
