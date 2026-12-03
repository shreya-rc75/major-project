"""Model architectures. Must match ml/cervinet.py build_model() (the checkpoint stores the arch name)."""

from torch import nn
from torchvision import models


def build_model(arch: str, num_classes: int) -> nn.Module:
    if arch == "efficientnet_b0":
        m = models.efficientnet_b0(weights=None)
        m.classifier[1] = nn.Linear(m.classifier[1].in_features, num_classes)
    elif arch == "resnet50":
        m = models.resnet50(weights=None)
        m.fc = nn.Linear(m.fc.in_features, num_classes)
    elif arch == "resnet18":
        m = models.resnet18(weights=None)
        m.fc = nn.Linear(m.fc.in_features, num_classes)
    elif arch == "mobilenet_v3_small":
        m = models.mobilenet_v3_small(weights=None)
        m.classifier[3] = nn.Linear(m.classifier[3].in_features, num_classes)
    else:
        raise ValueError(f"Unknown arch '{arch}' in checkpoint")
    return m


def gradcam_layer(model: nn.Module, arch: str) -> nn.Module:
    """Last convolutional block, used as the Grad-CAM target."""
    return model.layer4 if arch in ("resnet50", "resnet18") else model.features[-1]
