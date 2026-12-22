"""Orbitals and densities from a Gaussian basis set, without an external program.

``.molden`` and ``.fchk`` files hold the basis set and the orbital coefficients; this module turns
them into the same :class:`~orcanvas.io.cube.CubeData` that orca_plot's cube files are read into.

A contracted function is  Σ_p c_p N_p · P(x, y, z) · exp(−α_p r²)  with P a Cartesian monomial or a
real solid harmonic. On a grid along x, y, z every primitive times monomial is a product
X(x)·Y(y)·Z(z), so an orbital on the grid is one matrix product per x slab: a 100-atom orbital on
80³ points takes well under a second.

Lengths inside this module are in Bohr; :class:`CubeData` gets Angstrom.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from math import comb, factorial, pi, sqrt

import numpy as np

from orcanvas.core.molecule import Molecule
from orcanvas.core.units import BOHR_TO_ANGSTROM

#: highest angular momentum handled (i functions)
MAX_L = 6
#: space around the outermost atoms (Bohr), as orca_plot leaves it
GRID_MARGIN = 7.0
#: |α r²| beyond which exp() is zero for our purpose
_EXP_CUT = 60.0


class BasisError(ValueError):
    """The basis set or the coefficients in a file cannot be used."""


# ---------------------------------------------------------------------- angular parts
Monomial = tuple[int, int, int]


def _double_factorial(n: int) -> int:
    out = 1
    while n > 1:
        out *= n
        n -= 2
    return out


@lru_cache(maxsize=None)
def solid_harmonic(l: int, m: int) -> dict[Monomial, float]:
    """Real solid harmonic r^l·Y_lm as {(i, j, k): coefficient of x^i y^j z^k}, ∫|Y|²dΩ = 1.

    ``m > 0`` is the cosine (x-like), ``m < 0`` the sine (y-like) function, without the
    Condon–Shortley sign: (1, 1) ∝ x, (1, −1) ∝ y, (1, 0) ∝ z."""
    am = abs(m)
    # (x + iy)^m, real part for m >= 0, imaginary part for m < 0
    xy: dict[tuple[int, int], float] = {}
    for q in range(am + 1):
        re_im = q % 2                                   # i^q is real for even q
        if (re_im == 0) == (m >= 0):
            sign = (-1) ** (q // 2)
            xy[(am - q, q)] = xy.get((am - q, q), 0.0) + sign * comb(am, q)
    out: dict[Monomial, float] = {}
    for k in range((l - am) // 2 + 1):
        c = (-1) ** k * 2.0 ** (-l) * comb(l, k) * comb(2 * l - 2 * k, l) \
            * factorial(l - 2 * k) / factorial(l - 2 * k - am)
        zpow = l - 2 * k - am
        for a in range(k + 1):                          # r^2k = Σ k!/(a! b! c!) x^2a y^2b z^2c
            for b in range(k - a + 1):
                cc = k - a - b
                mult = factorial(k) // (factorial(a) * factorial(b) * factorial(cc))
                for (i, j), v in xy.items():
                    key = (i + 2 * a, j + 2 * b, zpow + 2 * cc)
                    out[key] = out.get(key, 0.0) + c * mult * v
    norm = sqrt((2 * l + 1) / (4 * pi) * (2 if am else 1) * factorial(l - am) / factorial(l + am))
    return {k_: norm * v for k_, v in out.items() if abs(v) > 1e-14}


def cartesian_function(powers: Monomial) -> dict[Monomial, float]:
    """x^i y^j z^k scaled so that it is normalised with the same radial factor as the solid harmonics."""
    i, j, k = powers
    l = i + j + k
    ang = 4 * pi * _double_factorial(2 * i - 1) * _double_factorial(2 * j - 1) * _double_factorial(2 * k - 1) \
        / _double_factorial(2 * l + 1)
    return {powers: 1.0 / sqrt(ang)}


def radial_norm(l: int, exponents: np.ndarray) -> np.ndarray:
    """N with ∫ N² r^(2l) exp(−2αr²) r² dr = 1."""
    a = np.asarray(exponents, dtype=np.float64)
    # Γ(l + 3/2) = (2l+1)!! sqrt(pi) / 2^(l+1)
    gamma = _double_factorial(2 * l + 1) * sqrt(pi) / 2 ** (l + 1)
    return np.sqrt(2.0 * (2.0 * a) ** (l + 1.5) / gamma)


# ---------------------------------------------------------------------- basis set
@dataclass
class Shell:
    """Contracted functions sharing centre, exponents and contraction coefficients.

    ``coefs`` refer to normalised primitives; ``functions`` lists the angular parts in the order the
    file uses (signs included)."""

    atom: int
    l: int
    exponents: np.ndarray
    coefs: np.ndarray
    functions: list[dict[Monomial, float]]

    def __post_init__(self) -> None:
        self.exponents = np.asarray(self.exponents, dtype=np.float64)
        self.coefs = np.asarray(self.coefs, dtype=np.float64)
        if self.l > MAX_L:
            raise BasisError(f"angular momentum l = {self.l} is not supported (at most {MAX_L})")
        if self.exponents.shape != self.coefs.shape or not self.exponents.size or np.any(self.exponents <= 0):
            raise BasisError("bad exponents or contraction coefficients")

    @property
    def size(self) -> int:
        return len(self.functions)

    def self_overlap(self) -> float:
        """⟨χ|χ⟩ of the contracted radial part (1 when the file's coefficients are normalised)."""
        a, c = self.exponents, self.coefs * radial_norm(self.l, self.exponents)
        s = 1.0 / radial_norm(self.l, (a[:, None] + a[None, :]) / 2.0) ** 2
        return float(c @ s @ c)


@dataclass
class Wavefunction:
    """Geometry, basis set and orbital coefficients (rows: orbitals, columns: basis functions)."""

    molecule: Molecule
    shells: list[Shell]
    coef_alpha: np.ndarray
    occ_alpha: np.ndarray
    coef_beta: np.ndarray | None = None
    occ_beta: np.ndarray | None = None
    source: str = ""
    _terms: tuple | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        n = self.nbasis
        for c in (self.coef_alpha, self.coef_beta):
            if c is not None and (c.ndim != 2 or c.shape[1] != n):
                raise BasisError(f"{c.shape[-1]} coefficients per orbital, but {n} basis functions")

    @property
    def nbasis(self) -> int:
        return sum(s.size for s in self.shells)

    @property
    def centers(self) -> np.ndarray:
        return self.molecule.coords / BOHR_TO_ANGSTROM

    def coefficients(self, spin: str = "alpha") -> np.ndarray:
        if spin == "beta" and self.coef_beta is not None:
            return self.coef_beta
        return self.coef_alpha

    # ------------------------------------------------------------------ primitives
    def _flat(self):
        """Every primitive × monomial: (atom, exponent, powers, matrix basis function × term).

        The matrix is kept as (row, column, value) triplets."""
        if self._terms is not None:
            return self._terms
        atoms, exps, powers, rows, cols, vals = [], [], [], [], [], []
        base, t = 0, 0
        for s in self.shells:
            c = s.coefs * radial_norm(s.l, s.exponents)
            monos = sorted({m for f in s.functions for m in f})
            index = {m: k for k, m in enumerate(monos)}
            for p in range(len(c)):
                for m in monos:
                    atoms.append(s.atom)
                    exps.append(s.exponents[p])
                    powers.append(m)
                for q, f in enumerate(s.functions):
                    for m, v in f.items():
                        rows.append(base + q)
                        cols.append(t + p * len(monos) + index[m])
                        vals.append(v * c[p])
            base += s.size
            t += len(c) * len(monos)
        self._terms = (np.array(atoms), np.array(exps), np.array(powers).reshape(-1, 3),
                       np.array(rows), np.array(cols), np.array(vals))
        return self._terms

    def _term_weights(self, coef: np.ndarray) -> np.ndarray:
        """Coefficients of the orbitals ``coef`` (n, nbasis) in the primitive terms: (n, terms)."""
        *_, rows, cols, vals = self._flat()
        out = np.zeros((coef.shape[0], int(cols.max()) + 1))
        np.add.at(out.T, cols, coef[:, rows].T * vals[:, None])
        return out

    # ------------------------------------------------------------------ on a grid
    def default_grid(self, points: int = 80) -> tuple[np.ndarray, np.ndarray, tuple[int, int, int]]:
        """(origin, step, shape) in Bohr of a box around the molecule with ``points`` per axis."""
        c = self.centers
        lo, hi = c.min(axis=0) - GRID_MARGIN, c.max(axis=0) + GRID_MARGIN
        return lo, (hi - lo) / (points - 1), (points,) * 3

    def _axis_factors(self, origin, step, shape) -> list[np.ndarray]:
        atoms, exps, powers, *_ = self._flat()
        out = []
        for ax in range(3):
            d = origin[ax] + step[ax] * np.arange(shape[ax])[:, None] - self.centers[atoms, ax][None, :]
            e = exps[None, :] * d * d
            f = np.exp(-np.minimum(e, 700.0))
            f[e > _EXP_CUT] = 0.0
            out.append(f * d ** powers[None, :, ax])
        return out

    def orbitals_on_grid(self, coef: np.ndarray, origin, step, shape, *, cancel=None, visit=None) -> np.ndarray | None:
        """Values of the orbitals ``coef`` (n, nbasis): array (n, nx, ny, nz).

        With ``visit(ix, values)`` each x slab (n, ny, nz) is handed over instead of being stored."""
        w = self._term_weights(np.atleast_2d(coef))
        fx, fy, fz = self._axis_factors(origin, step, shape)
        out = None if visit is not None else np.empty((w.shape[0], *shape))
        for ix in range(shape[0]):
            if cancel is not None and cancel():
                raise InterruptedError("cancelled")
            near = np.nonzero(fx[ix])[0]
            slab = np.empty((w.shape[0], shape[1], shape[2]))
            zt = fz[:, near].T
            for n in range(w.shape[0]):
                slab[n] = (fy[:, near] * (w[n, near] * fx[ix, near])) @ zt
            if visit is not None:
                visit(ix, slab)
            else:
                out[:, ix] = slab
        return out

    # ------------------------------------------------------------------ cubes
    def _cube(self, values: np.ndarray, origin, step, title: str, comment: str, ids: list[int]):
        from orcanvas.io.cube import CubeData

        return CubeData(origin=np.asarray(origin) * BOHR_TO_ANGSTROM, axes=np.diag(step) * BOHR_TO_ANGSTROM,
                        volumes=[values], molecule=self.molecule, title=title, comment=comment, orbital_ids=ids)

    def orbital_cube(self, index: int, spin: str = "alpha", *, points: int = 80, cancel=None):
        coef = self.coefficients(spin)
        if not 0 <= index < coef.shape[0]:
            raise BasisError(f"orbital {index} is not in the file")
        grid = self.default_grid(points)
        v = self.orbitals_on_grid(coef[index], *grid, cancel=cancel)[0]
        return self._cube(v, grid[0], grid[1], f"{self.source} orbital {index} {spin}", "Orcanvas", [])

    def density_cube(self, kind: str = "eldens", *, points: int = 80, cancel=None):
        """Electron density (``eldens``) or spin density α − β (``spindens``) from the occupied orbitals."""
        origin, step, shape = self.default_grid(points)
        sets = [(self.coef_alpha, self.occ_alpha, 1.0)]
        if self.coef_beta is not None and self.occ_beta is not None:
            sets.append((self.coef_beta, self.occ_beta, -1.0 if kind == "spindens" else 1.0))
        elif kind == "spindens":
            raise BasisError("no separate alpha and beta orbitals in the file")
        total = np.zeros(shape)
        for coef, occ, sign in sets:
            used = np.nonzero(np.abs(occ) > 1e-8)[0]
            if not used.size:
                continue

            def add(ix, slab, o=occ[used] * sign):
                total[ix] += np.einsum("n,nyz,nyz->yz", o, slab, slab)

            self.orbitals_on_grid(coef[used], origin, step, shape, cancel=cancel, visit=add)
        title = f"{self.source} {'spin' if kind == 'spindens' else 'electron'} density"
        return self._cube(total, origin, step, title, "Orcanvas", [])

    # ------------------------------------------------------------------ checks
    def overlap_matrix(self) -> np.ndarray:
        """⟨χ_a|χ_b⟩ of all basis functions (analytic; meant for checks, memory ~ terms²)."""
        atoms, exps, powers, rows, cols, vals = self._flat()
        n = len(exps)
        a, b = exps[:, None], exps[None, :]
        p = a + b
        s = np.ones((n, n))
        for ax in range(3):
            xa, xb = self.centers[atoms, ax][:, None], self.centers[atoms, ax][None, :]
            c = (a * xa + b * xb) / p
            s *= _overlap_1d(powers[:, ax], powers[:, ax], c - xa, c - xb, p) * np.exp(-a * b / p * (xa - xb) ** 2)
        t = np.zeros((self.nbasis, n))
        np.add.at(t, (rows, cols), vals)
        return t @ s @ t.T

    def norm_error(self, max_terms: int = 2500) -> float | None:
        """Largest deviation of an occupied orbital's norm from 1 (None: too big to check).

        A wrong assumption about the file's conventions (order, sign, normalisation) shows up here."""
        if len(self._flat()[1]) > max_terms:
            return None
        s = self.overlap_matrix()
        worst = 0.0
        for coef, occ in ((self.coef_alpha, self.occ_alpha), (self.coef_beta, self.occ_beta)):
            if coef is None or occ is None:
                continue
            c = coef[np.abs(occ) > 1e-8]
            if len(c):
                worst = max(worst, float(np.abs(np.einsum("ni,ij,nj->n", c, s, c) - 1.0).max()))
        return worst


def _overlap_1d(la: np.ndarray, lb: np.ndarray, pa: np.ndarray, pb: np.ndarray, p: np.ndarray) -> np.ndarray:
    """∫ (x−A)^la (x−B)^lb exp(−p(x−P)²) dx for all pairs (rows a, columns b)."""
    na, nb = int(la.max()), int(lb.max())
    # moments ∫ t^k exp(−p t²) dt, zero for odd k
    mom = [np.sqrt(pi / p)]
    for k in range(2, na + nb + 1, 2):
        mom.append(mom[-1] * (k - 1) / (2.0 * p))
    out = np.zeros_like(p)
    pa = np.broadcast_to(pa, p.shape)
    pb = np.broadcast_to(pb, p.shape)
    for i in range(na + 1):
        ra = np.nonzero(la == i)[0]
        for j in range(nb + 1):
            rb = np.nonzero(lb == j)[0]
            if not len(ra) or not len(rb):
                continue
            ix = np.ix_(ra, rb)
            xa, xb = pa[ix], pb[ix]
            acc = np.zeros_like(xa)
            for q in range(i + 1):
                for r in range(j + 1):
                    if (q + r) % 2 == 0:
                        acc += comb(i, q) * comb(j, r) * xa ** (i - q) * xb ** (j - r) * mom[(q + r) // 2][ix]
            out[ix] = acc
    return out
