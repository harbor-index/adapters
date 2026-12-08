"""An independent geometry classifier using invariant features and kNN messages."""

import torch
from torch import nn
from torch.nn import functional as F


def torsion(
    a: torch.Tensor, b: torch.Tensor, c: torch.Tensor, d: torch.Tensor
) -> torch.Tensor:
    axis = F.normalize(c - b, dim=-1)
    left, right = a - b, d - c
    left = left - (left * axis).sum(-1, keepdim=True) * axis
    right = right - (right * axis).sum(-1, keepdim=True) * axis
    angle = torch.atan2(
        (torch.cross(axis, left, dim=-1) * right).sum(-1), (left * right).sum(-1)
    )
    return torch.stack((angle.sin(), angle.cos()), dim=-1)


def geometry(xyz: torch.Tensor, mask: torch.Tensor, neighbors: int) -> tuple:
    n, ca, c, o = xyz.unbind(2)
    vectors = torch.stack((n - ca, c - ca, o - ca), dim=2)
    unit = F.normalize(vectors, dim=-1)
    pair_dots = torch.stack(
        (
            (unit[:, :, 0] * unit[:, :, 1]).sum(-1),
            (unit[:, :, 0] * unit[:, :, 2]).sum(-1),
            (unit[:, :, 1] * unit[:, :, 2]).sum(-1),
        ),
        dim=-1,
    )
    previous_c, previous_ca, next_n = c.roll(1, 1), ca.roll(1, 1), n.roll(-1, 1)
    previous = mask * mask.roll(1, 1)
    following = mask * mask.roll(-1, 1)
    previous[:, 0] = 0
    following[:, -1] = 0
    angles = torch.cat(
        (
            torsion(previous_c, n, ca, c) * previous[..., None],
            torsion(n, ca, c, next_n) * following[..., None],
            torsion(previous_ca, previous_c, n, ca) * previous[..., None],
        ),
        dim=-1,
    )
    backward, forward = ca.roll(1, 1) - ca, ca.roll(-1, 1) - ca
    lengths = torch.stack(
        (backward.norm(dim=-1) * previous, forward.norm(dim=-1) * following), dim=-1
    )
    bend = (F.normalize(backward, dim=-1) * F.normalize(forward, dim=-1)).sum(
        -1, keepdim=True
    )
    node = torch.cat((vectors.norm(dim=-1), pair_dots, angles, lengths, bend), dim=-1)
    distances = torch.cdist(ca, ca).masked_fill(
        ~(mask[:, :, None] * mask[:, None, :]).bool(), 1e6
    )
    distance, indices = distances.topk(min(neighbors, ca.shape[1]), largest=False)
    batch = torch.arange(ca.shape[0], device=ca.device)[:, None, None]
    direction = F.normalize(ca[batch, indices] - ca[:, :, None], dim=-1)
    projections = (direction[:, :, :, None, :] * unit[:, :, None, :, :]).sum(-1)
    centers = torch.linspace(0, 20, 16, device=ca.device)
    radial = torch.exp(-(((distance[..., None] - centers) / 1.5) ** 2))
    separation = indices - torch.arange(ca.shape[1], device=ca.device)[None, :, None]
    edge = torch.cat(
        (
            radial,
            projections,
            (separation / 32).clamp(-1, 1)[..., None],
            (torch.log1p(separation.abs()) / 5)[..., None],
        ),
        dim=-1,
    )
    valid = mask[:, :, None] * mask[batch, indices]
    return node, edge, indices, valid


class GeometryModel(nn.Module):
    def __init__(
        self,
        hidden_dim: int = 128,
        neighbors: int = 24,
        layers: int = 3,
        backbone_noise: float = 0.2,
    ) -> None:
        super().__init__()
        self.neighbors = neighbors
        self.backbone_noise = backbone_noise
        self.node = nn.Sequential(
            nn.Linear(15, hidden_dim), nn.SiLU(), nn.Linear(hidden_dim, hidden_dim)
        )
        self.messages = nn.ModuleList(
            [
                nn.Sequential(
                    nn.Linear(2 * hidden_dim + 21, hidden_dim),
                    nn.SiLU(),
                    nn.Linear(hidden_dim, hidden_dim),
                )
                for _ in range(layers)
            ]
        )
        self.norms = nn.ModuleList([nn.LayerNorm(hidden_dim) for _ in range(layers)])
        self.output = nn.Linear(hidden_dim, 20)

    def forward(self, xyz: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        if self.training and self.backbone_noise:
            xyz = xyz + torch.randn_like(xyz) * self.backbone_noise
        node, edge, indices, valid = geometry(xyz, mask, self.neighbors)
        hidden = self.node(node) * mask[..., None]
        batch = torch.arange(xyz.shape[0], device=xyz.device)[:, None, None]
        for message, norm in zip(self.messages, self.norms, strict=True):
            center = hidden[:, :, None, :].expand(-1, -1, indices.shape[2], -1)
            values = message(torch.cat((center, hidden[batch, indices], edge), dim=-1))
            aggregate = (values * valid[..., None]).sum(2) / valid.sum(
                2, keepdim=True
            ).clamp_min(1)
            hidden = norm(hidden + F.silu(aggregate)) * mask[..., None]
        return F.log_softmax(self.output(hidden), dim=-1)
