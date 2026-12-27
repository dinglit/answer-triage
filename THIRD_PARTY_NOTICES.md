# Third-party notices

AnswerTriage is an independent application that uses UQLM as a dependency. It
does not vendor or relicense UQLM source code.

- **UQLM** — Copyright CVS Health and/or one of its affiliates. Apache License
  2.0. Repository: <https://github.com/cvs-health/uqlm>. The application calls
  `uqlm.BlackBoxUQ` for uncertainty scoring and displays confidence scores
  produced by it. The triage policy, review workflow, SQLite persistence,
  deterministic pilot grader, and web interface are original to this
  repository.
- **Qwen2.5 Ollama model** — used in the bundled pilot artifact to generate
  responses; the model weights are not distributed in this repository.
  See <https://github.com/QwenLM/Qwen2.5> for model information and licensing.
- **Synthetic Qinghe handbook dataset** — original to this repository and
  released under the repository's MIT license. “青禾继续教育学院” and all of
  its rules are fictional.

Other Python dependencies retain their own licenses; see their package
metadata. Run `python -m pip check` or `pip list --format=freeze` for the exact
versions used in a local environment.
