"""Label meaning is part of the saved experiment, not just presentation copy."""

TASK_ID = "rest_vs_during_exercise_v1"
CLASS_LABELS = ["Resting", "Exercising"]


def require_current_lesson(metadata):
    if metadata.get("task_id") != TASK_ID or metadata.get("class_labels") != CLASS_LABELS:
        raise ValueError(
            "This file uses an older or different lesson. Use the updated sample experiment "
            "or collect new resting and during-exercise trials; recovery recordings cannot be relabeled as exercise."
        )
