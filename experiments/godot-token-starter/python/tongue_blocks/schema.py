"""Block grammar and pluggable tokenizers.

A structure is a sequence of blocks. Each block is six integer fields
[TYPE, X, Y, Z, ROT, MAT] on an integer grid; (X, Y, Z) is the block's
minimum corner cell. Each field fits in one byte, so a block is 6 bytes.

Default tokenizer (SacredTongueBlockTokenizer): field i of every block is
written in tongue TONGUE_ORDER[i] (ko, av, ru, ca, um, dr), using the SS1
byte codec. Because the tongue is fixed by position, a stream decodes
exactly even though a few token strings exist in two tongues. The
field -> tongue assignment is a choice made for this starter, not part of
SCBE; change FIELD_TONGUES to reassign.

Any object with the BlockTokenizer interface can replace it; the policy and
trainer only use ids, vocab_size and legal_mask().
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple

from . import tongues as T

FIELDS = ("type", "x", "y", "z", "rot", "mat")
N_FIELDS = len(FIELDS)
FIELD_TONGUES: Tuple[str, ...] = tuple(T.TONGUE_ORDER)  # type->ko, x->av, ... mat->dr

# Block types: name -> (size_x, size_y, size_z) before rotation.
BLOCK_TYPES: Dict[int, Tuple[str, Tuple[int, int, int]]] = {
    0: ("cube", (1, 1, 1)),
    1: ("beam", (3, 1, 1)),    # long axis x at rot 0/2, z at rot 1/3
    2: ("slab", (2, 1, 2)),
    3: ("pillar", (1, 2, 1)),
}
# Relative densities (mass per unit cell). Values are illustrative.
MATERIALS: Dict[int, Tuple[str, float]] = {
    0: ("wood", 0.6),
    1: ("stone", 2.4),
    2: ("iron", 7.8),
}
N_ROT = 4


@dataclass(frozen=True)
class Grid:
    gx: int = 6
    gy: int = 8
    gz: int = 6

    def field_limits(self) -> Tuple[int, ...]:
        """Exclusive upper bound for each field, in FIELDS order."""
        return (len(BLOCK_TYPES), self.gx, self.gy, self.gz, N_ROT, len(MATERIALS))


@dataclass(frozen=True)
class Block:
    type: int
    x: int
    y: int
    z: int
    rot: int = 0
    mat: int = 0

    def as_bytes(self) -> bytes:
        return bytes((self.type, self.x, self.y, self.z, self.rot, self.mat))

    @staticmethod
    def from_fields(f: Sequence[int]) -> "Block":
        return Block(*(int(v) for v in f))

    def size(self) -> Tuple[int, int, int]:
        sx, sy, sz = BLOCK_TYPES[self.type][1]
        if self.rot % 2 == 1:
            sx, sz = sz, sx
        return sx, sy, sz

    def box(self) -> Tuple[Tuple[int, int, int], Tuple[int, int, int]]:
        """Axis-aligned box [lo, hi) in grid units."""
        sx, sy, sz = self.size()
        return (self.x, self.y, self.z), (self.x + sx, self.y + sy, self.z + sz)

    def cells(self) -> List[Tuple[int, int, int]]:
        (x0, y0, z0), (x1, y1, z1) = self.box()
        return [(x, y, z) for x in range(x0, x1) for y in range(y0, y1) for z in range(z0, z1)]

    def mass(self) -> float:
        sx, sy, sz = self.size()
        return MATERIALS[self.mat][1] * sx * sy * sz

    def com(self) -> Tuple[float, float, float]:
        (x0, y0, z0), (x1, y1, z1) = self.box()
        return ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)

    def to_dict(self) -> Dict[str, int]:
        return {k: getattr(self, k) for k in FIELDS}


class BlockTokenizer:
    """Interface. ids are ints in [0, vocab_size). Slot = position % N_FIELDS."""

    grid: Grid
    vocab_size: int
    bos_id: int

    def encode_ids(self, blocks: Sequence[Block]) -> List[int]:
        raise NotImplementedError

    def decode_ids(self, ids: Sequence[int]) -> List[Block]:
        raise NotImplementedError

    def to_text(self, blocks: Sequence[Block]) -> str:
        raise NotImplementedError

    def from_text(self, text: str) -> List[Block]:
        raise NotImplementedError

    def legal_mask(self, slot: int) -> List[bool]:
        raise NotImplementedError


class _SlotByteTokenizer(BlockTokenizer):
    """Shared id layout: id = slot * 256 + byte, BOS = 6 * 256."""

    def __init__(self, grid: Grid = Grid()):
        self.grid = grid
        self.vocab_size = N_FIELDS * 256 + 1
        self.bos_id = N_FIELDS * 256
        lim = grid.field_limits()
        self._masks = [[False] * self.vocab_size for _ in range(N_FIELDS)]
        for s in range(N_FIELDS):
            for b in range(lim[s]):
                self._masks[s][s * 256 + b] = True

    def encode_ids(self, blocks):
        out = []
        for blk in blocks:
            for s, b in enumerate(blk.as_bytes()):
                out.append(s * 256 + b)
        return out

    def decode_ids(self, ids):
        if len(ids) % N_FIELDS:
            raise ValueError("id stream length must be a multiple of 6")
        blocks = []
        for i in range(0, len(ids), N_FIELDS):
            fields = []
            for s in range(N_FIELDS):
                tid = ids[i + s]
                if tid // 256 != s:
                    raise ValueError(f"id {tid} at slot {s} belongs to slot {tid // 256}")
                fields.append(tid % 256)
            blocks.append(Block.from_fields(fields))
        return blocks

    def legal_mask(self, slot):
        return self._masks[slot % N_FIELDS]


class SacredTongueBlockTokenizer(_SlotByteTokenizer):
    """Text form: each field byte written in its slot's Sacred Tongue."""

    def to_text(self, blocks):
        toks = []
        for blk in blocks:
            for s, b in enumerate(blk.as_bytes()):
                toks.append(T.byte_to_token(b, FIELD_TONGUES[s]))
        return " ".join(toks)

    def from_text(self, text):
        toks = text.split()
        if len(toks) % N_FIELDS:
            raise ValueError("token count must be a multiple of 6")
        ids = []
        for i, tok in enumerate(toks):
            s = i % N_FIELDS
            ids.append(s * 256 + T.token_to_byte(tok, FIELD_TONGUES[s]))
        return self.decode_ids(ids)


class PlainBlockTokenizer(_SlotByteTokenizer):
    """Text form like 't0 x2 y0 z3 r1 m2' (for debugging and comparison)."""

    _P = ("t", "x", "y", "z", "r", "m")

    def to_text(self, blocks):
        return " ".join(f"{self._P[s]}{b}" for blk in blocks for s, b in enumerate(blk.as_bytes()))

    def from_text(self, text):
        toks = text.split()
        ids = []
        for i, tok in enumerate(toks):
            s = i % N_FIELDS
            if not tok.startswith(self._P[s]):
                raise ValueError(f"expected field {FIELDS[s]} at position {i}, got {tok!r}")
            ids.append(s * 256 + int(tok[len(self._P[s]):]))
        return self.decode_ids(ids)
