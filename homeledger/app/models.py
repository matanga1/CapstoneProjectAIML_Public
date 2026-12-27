import enum
from datetime import datetime

from sqlalchemy import JSON, Boolean, Column, DateTime, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.db import Base


class ConfidenceLevel(str, enum.Enum):
    verified = "verified"
    reported = "reported"


class FlagSeverity(str, enum.Enum):
    info = "info"
    warning = "warning"
    urgent = "urgent"


class FlagStatus(str, enum.Enum):
    open = "open"
    resolved = "resolved"


class FlagType(str, enum.Enum):
    gap = "gap"
    savings = "savings"
    risk = "risk"
    other = "other"


class TaskStatus(str, enum.Enum):
    pending = "pending"
    scheduled = "scheduled"
    completed = "completed"
    skipped = "skipped"


class Home(Base):
    __tablename__ = "homes"

    id = Column(Integer, primary_key=True)
    address = Column(String(255), nullable=False)
    zip_code = Column(String(10), nullable=False)
    owner_name = Column(String(120), nullable=False)
    email = Column(String(255), nullable=True)
    current_tick = Column(Integer, nullable=False, default=0)
    # "seed" | "sample" | "user" (see app/home_kinds.py). Plain String, same
    # auto-migration reasoning as the other soft enums. Existing rows are
    # backfilled at startup by db._backfill_home_kind().
    kind = Column(String(10), nullable=True, default="user")
    # When the owner last opened the dashboard (written at most once an
    # hour). NULL means "never since this column existed", so activity falls
    # back to created_at. The daily tick uses it to skip abandoned homes.
    last_seen_at = Column(DateTime, nullable=True)
    estimated_value = Column(Float, nullable=True)
    last_valuation_note = Column(Text, nullable=True)
    # Plain String, same auto-migration-on-Postgres reasoning as
    # LedgerFlag.flag_type -- "both" | "gap_only" | "savings_only". None
    # means "use the deployment's COVERAGE_MODE_DEFAULT", so flipping that
    # one setting moves every home that hasn't been explicitly pinned.
    coverage_mode = Column(String(20), nullable=True, default="both")
    # County FIPS code (5-digit state+county), the native key for the FEMA
    # National Risk Index and NOAA Storm Events lookups -- zip_code isn't
    # enough for those APIs. Usually unset; resolved on the fly from
    # zip_code via app.data.zip_fips_crosswalk when a tool needs it, rather
    # than backfilled eagerly. Plain String, same auto-migration reasoning
    # as coverage_mode/flag_type.
    county_fips = Column(String(5), nullable=True)
    # Rate-limit + concurrency guard for /tick (see main.py's run_tick): an
    # atomic "only update if enough time has passed" UPDATE against this
    # column both throttles how often a home can trigger real, billed
    # Claude API calls, and -- as a side effect of being atomic -- doubles
    # as a mutex against two concurrent /tick requests for the same home
    # (e.g. a double-click, or two browser tabs) racing each other.
    last_tick_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    equipment = relationship("Equipment", back_populates="home", cascade="all, delete-orphan")
    maintenance_tasks = relationship("MaintenanceTask", back_populates="home", cascade="all, delete-orphan")
    flags = relationship("LedgerFlag", back_populates="home", cascade="all, delete-orphan")
    agent_log_entries = relationship("AgentLogEntry", back_populates="home", cascade="all, delete-orphan")
    engagement_profile = relationship(
        "EngagementProfile", back_populates="home", uselist=False, cascade="all, delete-orphan"
    )
    insurance_policy = relationship(
        "InsurancePolicy", back_populates="home", uselist=False, cascade="all, delete-orphan"
    )


class Equipment(Base):
    __tablename__ = "equipment"

    id = Column(Integer, primary_key=True)
    home_id = Column(Integer, ForeignKey("homes.id"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    category = Column(String(60), nullable=False)
    manufacturer = Column(String(120), nullable=True)
    model = Column(String(120), nullable=True)
    install_date = Column(DateTime, nullable=True)
    expected_lifespan_years = Column(Integer, nullable=True)
    confidence = Column(Enum(ConfidenceLevel), nullable=False, default=ConfidenceLevel.reported)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    home = relationship("Home", back_populates="equipment")
    repair_records = relationship("RepairRecord", back_populates="equipment", cascade="all, delete-orphan")
    flags = relationship("LedgerFlag", back_populates="equipment")
    maintenance_tasks = relationship("MaintenanceTask", back_populates="equipment")


class RepairRecord(Base):
    __tablename__ = "repair_records"

    id = Column(Integer, primary_key=True)
    equipment_id = Column(Integer, ForeignKey("equipment.id"), nullable=False, index=True)
    date = Column(DateTime, nullable=False)
    description = Column(Text, nullable=False)
    cost = Column(Float, nullable=True)
    contractor = Column(String(120), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    equipment = relationship("Equipment", back_populates="repair_records")


class MaintenanceTask(Base):
    __tablename__ = "maintenance_tasks"

    id = Column(Integer, primary_key=True)
    home_id = Column(Integer, ForeignKey("homes.id"), nullable=False, index=True)
    equipment_id = Column(Integer, ForeignKey("equipment.id"), nullable=True, index=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    trigger_reason = Column(String(200), nullable=True)
    due_date = Column(DateTime, nullable=True)
    status = Column(Enum(TaskStatus), nullable=False, default=TaskStatus.pending)
    created_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)

    home = relationship("Home", back_populates="maintenance_tasks")
    equipment = relationship("Equipment", back_populates="maintenance_tasks")


class LedgerFlag(Base):
    __tablename__ = "ledger_flags"

    id = Column(Integer, primary_key=True)
    home_id = Column(Integer, ForeignKey("homes.id"), nullable=False, index=True)
    equipment_id = Column(Integer, ForeignKey("equipment.id"), nullable=True, index=True)
    severity = Column(Enum(FlagSeverity), nullable=False, default=FlagSeverity.info)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    source_agent = Column(String(60), nullable=False)
    status = Column(Enum(FlagStatus), nullable=False, default=FlagStatus.open)
    # Plain String, not Enum(FlagType), unlike severity/status above -- this
    # column is added to an already-live table via db._add_missing_columns()
    # (ALTER TABLE ADD COLUMN), and a SQLAlchemy Enum compiles to a native
    # CREATE TYPE on Postgres that the ALTER-TABLE fast path doesn't create.
    # Same soft-enum pattern as EngagementProfile.preferred_channel:
    # validated at the tool-schema level, not enforced by the DB.
    flag_type = Column(String(20), nullable=True, default=FlagType.other.value)
    tick_raised = Column(Integer, nullable=True)
    escalated = Column(Boolean, nullable=False, default=False)
    # Plain Integer (not a DateTime/interval) because this whole system's
    # clock is the tick counter, not the wall clock -- "snoozed 3 ticks"
    # means "don't resurface until home.current_tick >= this value",
    # mirroring tick_raised/current_tick elsewhere. Auto-migrates fine via
    # db._add_missing_columns() since it's a plain column, not an Enum.
    snoozed_until_tick = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    resolved_at = Column(DateTime, nullable=True)

    home = relationship("Home", back_populates="flags")
    equipment = relationship("Equipment", back_populates="flags")


class AgentLogEntry(Base):
    __tablename__ = "agent_log_entries"

    id = Column(Integer, primary_key=True)
    # By far the highest-volume table (every tick writes several rows per
    # agent -- perceive/plan/tool_call/tool_result) and every dashboard/
    # agent-perception query filters by home_id, several also by
    # entry_type -- index both so this doesn't become a full-table scan as
    # the log grows across many homes and ticks.
    home_id = Column(Integer, ForeignKey("homes.id"), nullable=False, index=True)
    agent_name = Column(String(60), nullable=False)
    tick = Column(Integer, nullable=False, default=0)
    entry_type = Column(String(40), nullable=False, index=True)
    content = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    home = relationship("Home", back_populates="agent_log_entries")


class EngagementProfile(Base):
    __tablename__ = "engagement_profiles"

    id = Column(Integer, primary_key=True)
    home_id = Column(Integer, ForeignKey("homes.id"), nullable=False, unique=True)
    preferred_channel = Column(String(40), nullable=False, default="email")
    tolerance_urgent_per_week = Column(Integer, nullable=False, default=1)
    notes = Column(JSON, nullable=True)
    last_updated_tick = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    home = relationship("Home", back_populates="engagement_profile")


class OnboardingSession(Base):
    """Backs the interactive onboarding chat. Unlike the autonomous agents
    (which run perceive->plan->act->observe to completion in one call), the
    onboarding agent pauses after each plain-text reply to wait for the next
    thing the homeowner types -- so its conversation has to be persisted
    across HTTP requests instead of living only in memory for one call."""

    __tablename__ = "onboarding_sessions"

    id = Column(Integer, primary_key=True)
    token = Column(String(64), nullable=False, unique=True)
    email = Column(String(255), nullable=True)
    conversation = Column(JSON, nullable=False, default=list)
    home_id = Column(Integer, ForeignKey("homes.id"), nullable=True)
    status = Column(String(20), nullable=False, default="in_progress")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    home = relationship("Home")


class InsurancePolicy(Base):
    """The home's actual homeowner's insurance policy. In a real deployment
    this would come from the licensing insurer's own system, not be typed
    in by hand -- see mock_tools.get_policy_details, which onboarding's
    link_policy tool stands in for that lookup."""

    __tablename__ = "insurance_policies"

    id = Column(Integer, primary_key=True)
    home_id = Column(Integer, ForeignKey("homes.id"), nullable=False, unique=True)
    carrier = Column(String(120), nullable=False)
    policy_number = Column(String(60), nullable=False)
    dwelling_coverage = Column(Float, nullable=False)
    personal_property_coverage = Column(Float, nullable=True)
    liability_coverage = Column(Float, nullable=True)
    deductible = Column(Float, nullable=False)
    riders = Column(JSON, nullable=False, default=list)
    premium_annual = Column(Float, nullable=True)
    effective_date = Column(DateTime, nullable=True)
    renewal_date = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    home = relationship("Home", back_populates="insurance_policy")


class Mandate(Base):
    """What the homeowner has authorized agents to propose spending, per
    home. In the mock this is a plain row of limits; in a real agentic-
    commerce deployment the equivalent is a signed, verifiable credential
    (see docs/agentic-commerce.md). There is deliberately no auto-approve
    field: no agent tool can complete a purchase, so a limit here only
    ever bounds what can be proposed and what the owner's approval can
    execute."""

    __tablename__ = "mandates"

    id = Column(Integer, primary_key=True)
    home_id = Column(Integer, ForeignKey("homes.id"), nullable=False, unique=True)
    per_purchase_limit_usd = Column(Float, nullable=False, default=150.0)
    monthly_limit_usd = Column(Float, nullable=False, default=300.0)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class PurchaseIntent(Base):
    """A DIY part purchase an agent proposed and the owner has yet to
    approve, or has approved, declined or had fail. Price, merchant and
    part are copied from the server-side catalog at proposal time (never
    from model output) and re-checked at approval."""

    __tablename__ = "purchase_intents"

    id = Column(Integer, primary_key=True)
    home_id = Column(Integer, ForeignKey("homes.id"), nullable=False, index=True)
    equipment_id = Column(Integer, ForeignKey("equipment.id"), nullable=False, index=True)
    flag_id = Column(Integer, ForeignKey("ledger_flags.id"), nullable=True)
    # Plain String, not an Enum: "proposed" | "purchased" | "declined" |
    # "failed". Same soft-enum reasoning as LedgerFlag.flag_type.
    status = Column(String(20), nullable=False, default="proposed")
    offer_id = Column(String(120), nullable=False)
    part_number = Column(String(60), nullable=False)
    part_name = Column(String(200), nullable=False)
    merchant_name = Column(String(120), nullable=False)
    price_usd = Column(Float, nullable=False)
    shipping_usd = Column(Float, nullable=False, default=0.0)
    total_usd = Column(Float, nullable=False)
    compatibility = Column(JSON, nullable=True)
    diy_assessment = Column(JSON, nullable=True)
    problem = Column(Text, nullable=True)
    # The agent's own explanation. Model-written text: shown to the owner
    # escaped, and never fed back into a decision.
    rationale = Column(Text, nullable=True)
    checkout_session = Column(JSON, nullable=True)
    order = Column(JSON, nullable=True)
    failure_reason = Column(String(300), nullable=True)
    tick_proposed = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    decided_at = Column(DateTime, nullable=True)
