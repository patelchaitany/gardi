"""CKKS helpers shared by every party. Only Metro ever holds a context with a secret key."""
from __future__ import annotations

import time

import tenseal as ts

POLY_DEGREE = 8192
COEFF_BITS = [60, 40, 40, 60]
SCALE = 2**40


def keygen() -> ts.Context:
    """Metro: full context (secret key + relin + Galois keys)."""
    ctx = ts.context(ts.SCHEME_TYPE.CKKS, POLY_DEGREE, coeff_mod_bit_sizes=COEFF_BITS)
    ctx.global_scale = SCALE
    ctx.generate_galois_keys()
    ctx.generate_relin_keys()
    return ctx


def public_context_bytes(ctx: ts.Context) -> bytes:
    """For riders and the vendor: public key only, no secret, no eval keys (small)."""
    return ctx.serialize(save_public_key=True, save_secret_key=False,
                         save_galois_keys=False, save_relin_keys=False)


def eval_context_bytes(ctx: ts.Context) -> bytes:
    """For the aggregator: public + relin + Galois keys, never the secret key (~35 MB)."""
    return ctx.serialize(save_public_key=True, save_secret_key=False,
                         save_galois_keys=True, save_relin_keys=True)


def load_context(data: bytes) -> ts.Context:
    return ts.context_from(data)


def encrypt(ctx: ts.Context, values) -> ts.CKKSVector:
    return ts.ckks_vector(ctx, list(values))


def vector_from(ctx: ts.Context, data: bytes) -> ts.CKKSVector:
    return ts.ckks_vector_from(ctx, data)


class Timer:
    def __init__(self):
        self.t = time.perf_counter()

    def ms(self) -> float:
        return round((time.perf_counter() - self.t) * 1000, 1)
