# SPDX-License-Identifier: Apache-2.0
"""From testing robot AI to improving it: a closed, plug-and-play training loop.

Test, find weaknesses, train on them, re-certify. See :mod:`niyam.improve.loop` and
``docs/improvement-loop.md``.
"""
from niyam.improve.curriculum import FailureFocusedCurriculum, failure_map
from niyam.improve.demos import RecordingPolicy, load_demonstrations, record_demonstrations
from niyam.improve.episodes import Episode, episodes_from, rollout, run_features
from niyam.improve.loop import CertificationResult, ImprovementLoop, LoopResult, SplitConfig
from niyam.improve.preferences import (
    BradleyTerryRewardModel,
    CLILabeler,
    FileLabeler,
    Preference,
    ScriptedLabeler,
    load_preferences,
    save_preferences,
    select_pairs,
)
from niyam.improve.rewards import CompositeReward, PreferenceReward, SafetyMarginReward
from niyam.improve.trainers import (
    CommandTrainer,
    ParameterizedPolicy,
    ParameterSearchTrainer,
    TrainingContext,
    TrainingData,
)

__all__ = [
    "BradleyTerryRewardModel",
    "CLILabeler",
    "CertificationResult",
    "CommandTrainer",
    "CompositeReward",
    "Episode",
    "FailureFocusedCurriculum",
    "FileLabeler",
    "ImprovementLoop",
    "LoopResult",
    "ParameterSearchTrainer",
    "ParameterizedPolicy",
    "Preference",
    "PreferenceReward",
    "RecordingPolicy",
    "SafetyMarginReward",
    "ScriptedLabeler",
    "SplitConfig",
    "TrainingContext",
    "TrainingData",
    "episodes_from",
    "failure_map",
    "load_demonstrations",
    "load_preferences",
    "record_demonstrations",
    "rollout",
    "run_features",
    "save_preferences",
    "select_pairs",
]
