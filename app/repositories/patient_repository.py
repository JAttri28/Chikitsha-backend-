from uuid import UUID

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.models.patient import Patient
from app.models.patient_assignment import PatientAssignment
from app.models.user import User


def _assigned_patient_query(
    asha_worker_id: UUID,
    search: str | None = None,
) -> Select[tuple[Patient]]:
    query = (
        select(Patient)
        .join(
            PatientAssignment,
            PatientAssignment.patient_id == Patient.id,
        )
        .where(
            PatientAssignment.asha_worker_id == asha_worker_id,
            PatientAssignment.is_current.is_(True),
        )
        .options(joinedload(Patient.user))
    )

    if search:
        pattern = f"%{search.strip()}%"
        query = query.join(User, User.id == Patient.user_id).where(
            or_(
                User.full_name.ilike(pattern),
                User.phone.ilike(pattern),
                Patient.patient_code.ilike(pattern),
            )
        )

    return query


def list_assigned_patients(
    db: Session,
    asha_worker_id: UUID,
    *,
    search: str | None,
    offset: int,
    limit: int,
) -> tuple[list[Patient], int]:
    query = _assigned_patient_query(asha_worker_id, search)
    total_query = query.with_only_columns(func.count(Patient.id)).order_by(None)
    total = db.scalar(total_query) or 0
    patients = list(
        db.scalars(
            query.order_by(Patient.registration_date.desc(), Patient.id)
            .offset(offset)
            .limit(limit)
        ).unique()
    )
    return patients, total


def get_assigned_patient(
    db: Session,
    asha_worker_id: UUID,
    patient_id: UUID,
) -> Patient | None:
    query = _assigned_patient_query(asha_worker_id).where(
        Patient.id == patient_id
    )
    return db.scalars(query).unique().first()
