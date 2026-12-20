# SPDX-License-Identifier: Apache-2.0
"""Fine-tune Laya on your approvals, evaluate it, and gate its promotion.

The workflow (see ``docs/laya-finetuning.md``):

1. ``niyamic-ai ontology log`` records each human-approved resolution as phrase → leaf
   (:mod:`niyamic_ai.odd.approvals`); ``niyamic-ai ontology paraphrase`` adds synthetic variants.
2. ``niyamic-ai laya dataset`` turns the log into one example per tree level from the current
   ontology (:mod:`niyamic_ai.finetune.dataset`), split into train and held-out sets.
3. ``niyamic-ai laya items`` tokenizes the training rows into Laya's training-item format
   (:mod:`niyamic_ai.finetune.items`), and Laya's own fine-tuning script trains on them.
4. ``niyamic-ai laya eval`` scores the new checkpoint on held-out human approvals, per level, and
   promotes it only if accuracy and calibration beat the current one
   (:mod:`niyamic_ai.finetune.evaluate`).
5. ``niyamic-ai laya due`` says when enough new approvals have accumulated to retrain.
"""
from niyamic_ai.finetune.dataset import LevelExample, export_dataset, level_examples
from niyamic_ai.finetune.evaluate import compare_reports, evaluate_rows

__all__ = ["LevelExample", "compare_reports", "evaluate_rows", "export_dataset",
           "level_examples"]
