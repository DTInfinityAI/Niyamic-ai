# SPDX-License-Identifier: Apache-2.0
"""Fine-tune Laya on your approvals, evaluate it, and gate its promotion.

The workflow (see ``docs/laya-finetuning.md``):

1. ``niyam ontology log`` records each human-approved resolution as phrase → leaf
   (:mod:`niyam.odd.approvals`); ``niyam ontology paraphrase`` adds synthetic variants.
2. ``niyam laya dataset`` turns the log into one example per tree level from the current
   ontology (:mod:`niyam.finetune.dataset`), split into train and held-out sets.
3. ``niyam laya items`` tokenizes the training rows into Laya's training-item format
   (:mod:`niyam.finetune.items`), and Laya's own fine-tuning script trains on them.
4. ``niyam laya eval`` scores the new checkpoint on held-out human approvals, per level, and
   promotes it only if accuracy and calibration beat the current one
   (:mod:`niyam.finetune.evaluate`).
5. ``niyam laya due`` says when enough new approvals have accumulated to retrain.
"""
from niyam.finetune.dataset import LevelExample, export_dataset, level_examples
from niyam.finetune.evaluate import compare_reports, evaluate_rows

__all__ = ["LevelExample", "compare_reports", "evaluate_rows", "export_dataset",
           "level_examples"]
