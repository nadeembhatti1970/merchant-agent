"""merchant-agent: autonomous cross-market e-commerce arbitrage.

The pipeline is intentionally staged:

    Market Scout -> Merchandiser -> Vendor -> Buyer

Every handoff is a pydantic model (see :mod:`merchant_agent.schemas`) so the
system can run as a library, a simulation, or a live deployment without
changing the agent contracts.
"""

from __future__ import annotations

__version__ = "0.1.0"

__all__ = ["__version__"]
