# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""100% read-only floating Guide Overlay & Sandbox for Petit Planet (Flowers, Recipes, Crops & Trees)."""

from .controller import GuideOverlayController, main
from .crop_tree_engine import CropTreeGuideEngine
from .flower_engine import FlowerBreedingEngine
from .recipe_engine import RecipeLookupEngine
from .repository import GuideRepository, get_default_repository
from .scanner import FlowerGridVisionScanner, TooltipOcrScanner

__all__ = [
    "CropTreeGuideEngine",
    "FlowerBreedingEngine",
    "FlowerGridVisionScanner",
    "GuideOverlayController",
    "GuideRepository",
    "RecipeLookupEngine",
    "TooltipOcrScanner",
    "get_default_repository",
    "main",
]
