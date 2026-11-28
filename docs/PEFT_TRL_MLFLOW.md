# PEFT, TRL and MLflow integration

NEXUS provides an optional training foundation in
`integrations/evolution/peft_trl_mlflow.py`.

- **PEFT:** validates and builds LoRA configuration, then can attach an adapter
  to an already-loaded model.
- **TRL:** provides a lazy-loaded supervised fine-tuning trainer builder.
- **MLflow:** records candidate metadata and numeric evaluation metrics.
- **Candidate registry:** uses the existing EvolutionEngine and ModelRegistry. A preliminary candidate entry is created first; it becomes eligible for review only after independent evaluation passes.

## Safety rules

Training is disabled by default. Training requires explicit approval, and every
example must be approved, trusted, provenance-backed, and free of detected
credential patterns. Evaluation is required before candidate eligibility. Failed or incomplete evaluations leave candidates ineligible.
MLflow is tracking only, not a second model registry or promotion authority. Production promotion is never automatic and requires the existing registry's evaluation-integrity checks, enabled promotion policy, and explicit human approval.

The integration does not download models, start MLflow services, train models,
or promote candidates automatically. Optional packages are listed in
`requirements-training.txt` and are not part of the base installation.

Copy `config/evolution_training.example.json` to a local configuration only
when intentionally configuring this feature. Keep local credentials and
settings out of version control.
