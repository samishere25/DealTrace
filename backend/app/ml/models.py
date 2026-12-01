"""Model registry and pricing outlier scores (spec 7.2)."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import ARRAY, Boolean, ForeignKey, Integer, Numeric, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import TZ, UUIDPK, Base, Hash64, Json, Money


class MlModel(Base):
    __tablename__ = "ml_models"

    id: Mapped[UUIDPK]
    name: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer)
    product_type: Mapped[str | None] = mapped_column(Text)
    data_label: Mapped[str] = mapped_column(Text)
    feature_list: Mapped[list[str]] = mapped_column(ARRAY(Text))
    params: Mapped[Json] = mapped_column(server_default=text("'{}'"))
    metrics: Mapped[Json] = mapped_column(server_default=text("'{}'"))
    artifact_key: Mapped[str] = mapped_column(Text)
    artifact_sha256: Mapped[Hash64]
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    trained_at: Mapped[TZ]


class ProductPriceScore(Base):
    """Tenant table (RLS)."""

    __tablename__ = "product_price_scores"

    deal_id: Mapped[UUID] = mapped_column(ForeignKey("deals.id", ondelete="RESTRICT"), primary_key=True)
    product_id: Mapped[str] = mapped_column(Text, primary_key=True)
    model_id: Mapped[UUID] = mapped_column(ForeignKey("ml_models.id", ondelete="RESTRICT"), primary_key=True)
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    product_type: Mapped[str] = mapped_column(Text)
    price: Mapped[Money]
    outlier_score: Mapped[Decimal] = mapped_column(Numeric(8, 4))
    percentile: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    is_outlier: Mapped[bool] = mapped_column(Boolean)
    scored_at: Mapped[TZ]


__all__ = ["MlModel", "ProductPriceScore"]
