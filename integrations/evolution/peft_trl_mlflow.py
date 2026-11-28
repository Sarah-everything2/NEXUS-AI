import json
import re
from pathlib import Path
from datetime import datetime, timezone


class TrainingSafetyError(RuntimeError):
    pass


def curate_training_examples(examples):
    result = []
    for item in examples:
        if not isinstance(item, dict):
            continue
        if item.get("approved") is not True or item.get("trusted") is not True:
            continue
        if not item.get("provenance"):
            continue
        prompt, response = item.get("prompt"), item.get("response")
        if not isinstance(prompt, str) or not isinstance(response, str):
            continue
        if not prompt.strip() or not response.strip():
            continue
        secret = re.compile(
            r"(?i)(api[_-]?key|password|secret|access[_-]?token)\s*[:=]\s*\S+"
        )
        if secret.search(prompt) or secret.search(response):
            continue
        result.append({"prompt": prompt.strip(), "response": response.strip()})
    return result


def build_lora_config(rank=8, alpha=16, dropout=0.05):
    if not isinstance(rank, int) or not 1 <= rank <= 256:
        raise ValueError("Invalid LoRA rank")
    if not isinstance(alpha, int) or alpha < 1:
        raise ValueError("Invalid LoRA alpha")
    if not isinstance(dropout, (int, float)) or not 0 <= dropout < 1:
        raise ValueError("Invalid LoRA dropout")
    from peft import LoraConfig, TaskType
    return LoraConfig(
        r=rank, lora_alpha=alpha, lora_dropout=float(dropout),
        task_type=TaskType.CAUSAL_LM, bias="none"
    )



def attach_lora_adapter(model, lora_config=None):
    """Attach a LoRA adapter to a loaded model; does not download or train."""
    try:
        from peft import get_peft_model
    except ImportError as exc:
        raise RuntimeError("Install optional PEFT from requirements-training.txt") from exc

    config = lora_config if lora_config is not None else build_lora_config()
    return get_peft_model(model, config)


def train_candidate(trainer, approved_examples, approved=False):
    if approved is not True:
        raise TrainingSafetyError("Explicit training approval required")
    curated = curate_training_examples(approved_examples)
    if not curated or len(curated) != len(approved_examples):
        raise TrainingSafetyError("All training examples must be approved, trusted and provenance-backed")
    return trainer.train()


def build_trl_sft_trainer(model, tokenizer, dataset, training_args):
    """Build an optional TRL SFT trainer from already-curated examples."""
    curated = curate_training_examples(dataset)
    if not curated or len(curated) != len(dataset):
        raise TrainingSafetyError("TRL dataset contains unapproved or unsafe examples")

    try:
        from trl import SFTTrainer
    except ImportError as exc:
        raise RuntimeError("Install optional dependencies from requirements-training.txt") from exc

    import inspect

    def format_examples(batch):
        return [
            "### User:\\n" + prompt + "\\n### Assistant:\\n" + response
            for prompt, response in zip(batch["prompt"], batch["response"])
        ]

    kwargs = {
        "model": model,
        "args": training_args,
        "train_dataset": curated,
        "formatting_func": format_examples,
    }
    parameters = inspect.signature(SFTTrainer).parameters
    if "processing_class" in parameters:
        kwargs["processing_class"] = tokenizer
    elif "tokenizer" in parameters:
        kwargs["tokenizer"] = tokenizer
    return SFTTrainer(**kwargs)


def log_candidate_to_mlflow(candidate, base_model, metrics, parameters=None):
    """Record experiment metadata and metrics; never register or promote a model."""
    if not candidate or not base_model or not isinstance(metrics, dict) or not metrics:
        raise ValueError("Candidate, base model and evaluation metrics are required")

    try:
        import mlflow
    except ImportError as exc:
        raise RuntimeError("Install optional MLflow from requirements-training.txt") from exc

    with mlflow.start_run(run_name=str(candidate)):
        mlflow.set_tags({
            "nexus.candidate": str(candidate),
            "nexus.base_model": str(base_model),
            "nexus.production": "false",
            "nexus.promotion": "human_approval_required",
        })
        if parameters:
            mlflow.log_params({str(k): str(v) for k, v in parameters.items()})
        numeric_metrics = {
            str(k): float(v) for k, v in metrics.items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }
        if numeric_metrics:
            mlflow.log_metrics(numeric_metrics)
    return True




def register_adapter_candidate(
    engine, candidate_id, base_model, adapter_path,
    baseline_predictor, candidate_predictor, metric,
    training_examples=0
):
    """Register and evaluate a PEFT adapter through NEXUS's existing lifecycle."""
    if not callable(getattr(engine, "register_adapter_candidate", None)):
        raise TypeError("An EvolutionEngine with adapter registration is required.")
    if not isinstance(candidate_id, str) or not candidate_id.strip():
        raise ValueError("A candidate ID is required.")
    if not isinstance(base_model, str) or not base_model.strip():
        raise ValueError("A base model identifier is required.")
    if not isinstance(adapter_path, str) or not adapter_path.strip():
        raise ValueError("An adapter artifact path is required.")
    if (
        isinstance(training_examples, bool)
        or not isinstance(training_examples, int)
        or training_examples < 0
    ):
        raise ValueError("training_examples must be a non-negative integer.")

    metadata = {
        "base_model": base_model,
        "adapter_path": adapter_path,
        "training_examples": training_examples,
        "framework": "peft",
        "production_promotion": False,
        "requires_evaluation": True,
    }
    return engine.register_adapter_candidate(
        candidate_id, metadata, baseline_predictor,
        candidate_predictor, metric
    )


def save_candidate(*args, **kwargs):
    """Reject the legacy standalone registry; use register_adapter_candidate."""
    raise TrainingSafetyError(
        "Standalone candidate saving is disabled. Use "
        "register_adapter_candidate() with the existing EvolutionEngine "
        "and its independent evaluation pipeline."
    )



def log_evaluation_report_to_mlflow(report, base_model, parameters=None):
    """Log a real NEXUS evaluation report; MLflow is tracking, not promotion."""
    import math

    if not isinstance(report, dict):
        raise TypeError("An EvaluationEngine report is required.")

    integrity = report.get("evaluation_integrity")
    fingerprint = report.get("evaluation_dataset_sha256")
    cases = report.get("cases")
    evaluated = report.get("cases_evaluated")
    errors = report.get("errors")
    candidate_id = report.get("candidate_id")

    if (
        not isinstance(candidate_id, str) or not candidate_id.strip()
        or not isinstance(base_model, str) or not base_model.strip()
        or not isinstance(integrity, dict)
        or integrity.get("approved_cases_only") is not True
        or integrity.get("training_overlap_checked") is not True
        or integrity.get("dataset_fingerprint_recorded") is not True
        or integrity.get("dataset_unchanged_during_evaluation") is not True
        or not isinstance(fingerprint, str) or len(fingerprint) != 64
        or any(c not in "0123456789abcdef" for c in fingerprint.lower())
        or isinstance(cases, bool) or not isinstance(cases, int) or cases <= 0
        or isinstance(evaluated, bool) or not isinstance(evaluated, int)
        or not 0 <= evaluated <= cases
        or not isinstance(errors, list)
        or not isinstance(report.get("passed"), bool)
        or (
            report.get("passed") is True
            and (errors or evaluated != cases)
        )
    ):
        raise TrainingSafetyError(
            "Evaluation report is incomplete or failed integrity validation."
        )

    metric_names = (
        "baseline_score", "candidate_score", "improvement"
    )
    metrics = {}
    for name in metric_names:
        value = report.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TrainingSafetyError("Evaluation report contains invalid metrics.")
        if not math.isfinite(float(value)):
            raise TrainingSafetyError("Evaluation metrics must be finite.")
        metrics[name] = float(value)

    metrics["evaluation_cases"] = cases
    metrics["evaluation_cases_completed"] = evaluated

    try:
        import mlflow
    except ImportError as exc:
        raise RuntimeError(
            "Install optional MLflow from requirements-training.txt"
        ) from exc

    with mlflow.start_run(run_name=candidate_id):
        mlflow.set_tags({
            "nexus.candidate": candidate_id,
            "nexus.base_model": base_model,
            "nexus.evaluation_passed": str(report["passed"]).lower(),
            "nexus.evaluation_dataset_sha256": fingerprint,
            "nexus.production": "false",
            "nexus.promotion": "human_approval_required",
        })
        if parameters:
            mlflow.log_params({
                str(k): str(v) for k, v in parameters.items()
            })
        mlflow.log_metrics(metrics)

    return {
        "logged": True,
        "candidate_id": candidate_id,
        "evaluation_passed": report["passed"],
        "production_model_changed": False,
    }
