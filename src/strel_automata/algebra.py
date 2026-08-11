"""The value domain a transition relation is built in.

:py:class:`Algebra` abstracts over the diagram type so that one set of transition
rules serves both the Boolean and the weighted construction. Variables are named by
any hashable; :py:class:`pollywog.Context` maps them to diagram indices.

There is no negation. ``pollywog``'s polynomials have no complement --
:py:meth:`LatticePolynomial.dual` is :math:`f^d(x) = \\neg f(\\neg x)` -- so callers
push negation into the syntax and negate only grounded constants, via
:py:meth:`Algebra.ground`.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from typing import Protocol, final, runtime_checkable

from pollywog import (
    BooleanFunction,
    Context,
    Lattice,
    LatticePolynomial,
    LatticeView,
    Manager,
    Var,
)

__all__ = ["Algebra", "BooleanAlgebra", "LatticeAlgebra"]


@runtime_checkable
class Algebra[Q: Hashable, V](Protocol):
    """A bounded distributive lattice of diagrams over variables named by ``Q``.

    ``V`` is the diagram type: :py:class:`pollywog.BooleanFunction` or
    :py:class:`pollywog.LatticePolynomial`.
    """

    @property
    def context(self) -> Context[Q]:
        """The naming of variables, shared by every diagram this algebra builds."""
        ...

    @property
    def top(self) -> V:
        r"""The constant :math:`\top`."""
        ...

    @property
    def bottom(self) -> V:
        r"""The constant :math:`\bot`."""
        ...

    def ground(self, value: bool | float, *, negate: bool = False) -> V:
        """A lattice constant as a diagram.

        :param value: a ``bool`` means one of the lattice bounds; any other number is
            a lattice element directly.
        :param negate: return the De Morgan dual of the constant instead.
        """
        ...

    def var(self, name: Q) -> V:
        """The projection diagram for a variable, declaring it if it is new."""
        ...

    def meet(self, lhs: V, rhs: V) -> V:
        r"""The pointwise meet :math:`f \wedge g`."""
        ...

    def join(self, lhs: V, rhs: V) -> V:
        r"""The pointwise join :math:`f \vee g`."""
        ...

    def is_top(self, function: V) -> bool:
        r"""Whether this is the constant :math:`\top`."""
        ...

    def is_bottom(self, function: V) -> bool:
        r"""Whether this is the constant :math:`\bot`."""
        ...

    def support(self, function: V) -> set[Q]:
        """The variables a diagram depends on, named."""
        ...

    def compose(self, function: V, assignment: Mapping[Q, V]) -> V:
        """Substitute a diagram for each named variable, simultaneously."""
        ...

    def finalize(self, function: V, accepting: Mapping[Q, bool]) -> bool | float:
        r"""Ground every remaining variable, accepting to :math:`\top` and the rest to
        :math:`\bot`, and return the resulting constant.

        :raises AssertionError: if ``accepting`` does not cover the support.
        """
        ...


@final
class BooleanAlgebra[Q: Hashable]:
    """:py:class:`Algebra` over :py:class:`pollywog.BooleanFunction`."""

    def __init__(self, context: Context[Q] | None = None) -> None:
        self._context: Context[Q] = context if context is not None else Context()

    @property
    def context(self) -> Context[Q]:
        return self._context

    @property
    def manager(self) -> Manager:
        """The underlying manager, for reordering and statistics."""
        return self._context.manager

    @property
    def top(self) -> BooleanFunction:
        return self._context.true

    @property
    def bottom(self) -> BooleanFunction:
        return self._context.false

    def ground(self, value: bool | float, *, negate: bool = False) -> BooleanFunction:
        held = bool(value)
        return self.top if held is not negate else self.bottom

    def var(self, name: Q) -> BooleanFunction:
        return self._context.var(name)

    def meet(self, lhs: BooleanFunction, rhs: BooleanFunction) -> BooleanFunction:
        return lhs & rhs

    def join(self, lhs: BooleanFunction, rhs: BooleanFunction) -> BooleanFunction:
        return lhs | rhs

    def is_top(self, function: BooleanFunction) -> bool:
        return function.is_one()

    def is_bottom(self, function: BooleanFunction) -> bool:
        return function.is_zero()

    def support(self, function: BooleanFunction) -> set[Q]:
        return self._context.support(function)

    def compose(
        self, function: BooleanFunction, assignment: Mapping[Q, BooleanFunction]
    ) -> BooleanFunction:
        if not assignment:
            return function
        return self._context.let(function, dict(assignment))

    def finalize(self, function: BooleanFunction, accepting: Mapping[Q, bool]) -> bool:
        # A Boolean assignment dispatches to `restrict` rather than `compose`.
        closed = (
            function if not accepting else self._context.let(function, dict(accepting))
        )
        return closed.is_one()


@final
class LatticeAlgebra[Q: Hashable]:
    """:py:class:`Algebra` over :py:class:`pollywog.LatticePolynomial`.

    :param lattice: the lattice to work in, e.g.
        :py:class:`pollywog.MaxMinExtendedReal` or
        :py:class:`pollywog.MaxMinUnitInterval`.
    :param context: a context to share. Sharing one with a :py:class:`BooleanAlgebra`
        gives both the same variables in the same order.
    """

    def __init__(self, lattice: Lattice, context: Context[Q] | None = None) -> None:
        self._context: Context[Q] = context if context is not None else Context()
        self._lattice: Lattice = lattice
        self._view: LatticeView[Q] = self._context.over(lattice)

    @property
    def context(self) -> Context[Q]:
        return self._context

    @property
    def lattice(self) -> Lattice:
        """The lattice this algebra is bound to."""
        return self._lattice

    @property
    def manager(self) -> Manager:
        """The underlying manager, for reordering and statistics."""
        return self._context.manager

    @property
    def top(self) -> LatticePolynomial:
        return self._view.top

    @property
    def bottom(self) -> LatticePolynomial:
        return self._view.bottom

    def ground(self, value: bool | float, *, negate: bool = False) -> LatticePolynomial:
        # `bool` subclasses `int`, so it has to be tested for first: `True` is the
        # lattice's top, not the lattice element 1.0.
        if isinstance(value, bool):
            constant = self._lattice.top() if value else self._lattice.bottom()
        else:
            constant = float(value)
        if negate:
            constant = self._lattice.dual(constant)
        return self._view.terminal(constant)

    def var(self, name: Q) -> LatticePolynomial:
        return self._view.var(name)

    def meet(self, lhs: LatticePolynomial, rhs: LatticePolynomial) -> LatticePolynomial:
        return lhs.meet(rhs)

    def join(self, lhs: LatticePolynomial, rhs: LatticePolynomial) -> LatticePolynomial:
        return lhs.join(rhs)

    def is_top(self, function: LatticePolynomial) -> bool:
        return function.leaf_value() == self._lattice.top()

    def is_bottom(self, function: LatticePolynomial) -> bool:
        return function.leaf_value() == self._lattice.bottom()

    def support(self, function: LatticePolynomial) -> set[Q]:
        return self._context.support(function)

    def compose(
        self,
        function: LatticePolynomial,
        assignment: Mapping[Q, LatticePolynomial],
    ) -> LatticePolynomial:
        # `Context.let` is `BooleanFunction`-only, so translate names here.
        if not assignment:
            return function
        return function.let(
            {Var(self._context.index_of(name)): v for name, v in assignment.items()}
        )

    def finalize(
        self, function: LatticePolynomial, accepting: Mapping[Q, bool]
    ) -> float:
        # Non-accepting states ground to bottom rather than staying free. Leaving them
        # free is a validity check, which is right for the Boolean case and silently
        # wrong here.
        if accepting:
            top, bottom = self._lattice.top(), self._lattice.bottom()
            function = function.let(
                {
                    Var(self._context.index_of(name)): (top if is_final else bottom)
                    for name, is_final in accepting.items()
                }
            )
        value = function.leaf_value()
        if value is None:
            raise AssertionError("finalize: `accepting` did not cover the support")
        return value
