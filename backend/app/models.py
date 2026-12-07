"""Imports every model module so Base.metadata holds the whole schema (Alembic and schema tests)."""

from app.assistant import models as assistant_models
from app.audit import models as audit_models
from app.auth import models as auth_models
from app.conversation import models as conversation_models
from app.core.db import Base
from app.customer import models as customer_models
from app.eval import models as eval_models
from app.events import models as events_models
from app.evidence import models as evidence_models
from app.ml import models as ml_models
from app.regwatch import models as regwatch_models
from app.review import models as review_models
from app.rules import models as rules_models
from app.tenancy import models as tenancy_models
from app.ui import models as ui_models

MODULES = (
    tenancy_models, auth_models, events_models, regwatch_models, rules_models, review_models,
    ml_models, assistant_models, audit_models, eval_models, ui_models, evidence_models, customer_models,
    conversation_models,
)  # fmt: skip
metadata = Base.metadata

__all__ = ["MODULES", "Base", "metadata"]
