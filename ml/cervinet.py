"""Shared model + preprocessing definitions for training and evaluation.

The backend (backend/app/ai/arch.py) rebuilds the same architectures from the
checkpoint's metadata, so a checkpoint saved here loads there without this file.
"""

from __future__ import annotations

import random

import numpy as np
import torch
from torch import nn
from torchvision import models, transforms

IMAGENET_MEAN = [0.485, 0.456, 0.406]
IMAGENET_STD = [0.229, 0.224, 0.225]


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False


def build_model(arch: str, num_classes: int, pretrained: bool = False) -> nn.Module:
    if arch == "efficientnet_b0":
        m = models.efficientnet_b0(weights="IMAGENET1K_V1" if pretrained else None)
        m.classifier[1] = nn.Linear(m.classifier[1].in_features, num_classes)
    elif arch == "resnet50":
        m = models.resnet50(weights="IMAGENET1K_V2" if pretrained else None)
        m.fc = nn.Linear(m.fc.in_features, num_classes)
    elif arch == "resnet18":
        m = models.resnet18(weights="IMAGENET1K_V1" if pretrained else None)
        m.fc = nn.Linear(m.fc.in_features, num_classes)
    elif arch == "mobilenet_v3_small":
        m = models.mobilenet_v3_small(weights="IMAGENET1K_V1" if pretrained else None)
        m.classifier[3] = nn.Linear(m.classifier[3].in_features, num_classes)
    else:
        raise ValueError(f"Unknown arch '{arch}'")
    return m


def eval_transform(size: int):
    return transforms.Compose([
        transforms.Resize((size, size)),
        transforms.ToTensor(),
        transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
    ])


def train_transform(size: int, aug: dict):
    t = [transforms.Resize((size, size))]
    if aug.get("hflip"):
        t.append(transforms.RandomHorizontalFlip())
    if aug.get("vflip"):
        t.append(transforms.RandomVerticalFlip())
    if aug.get("rotation_deg"):
        t.append(transforms.RandomRotation(aug["rotation_deg"], fill=255))
    if aug.get("color_jitter"):
        t.append(transforms.ColorJitter(*aug["color_jitter"]))
    if aug.get("blur_prob"):
        t.append(transforms.RandomApply([transforms.GaussianBlur(5, sigma=(0.1, 1.5))], p=aug["blur_prob"]))
    t += [transforms.ToTensor(), transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD)]
    return transforms.Compose(t)
